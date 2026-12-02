"""SKYLA native tokenizer: byte-level BPE, trained from scratch.

Design contract
---------------
The base alphabet is the 256 byte values occupying ids 0-255, so **every**
input is representable and encoding can never fail on arbitrary Unicode. BPE
merges sit on top, so common sequences become single tokens and the model
spends its 512-token budget on text rather than on UTF-8 continuation bytes.

Special tokens occupy ids 256-258, *above* the byte range. This ordering is not
cosmetic: an earlier draft reserved specials at 0-2, which made byte 0x00
unrepresentable and silently dropped NUL bytes on round-trip. Keeping bytes at
their own values makes id == byte value for all base symbols, which is the
simplest possible mapping and is trivially lossless.

Why BPE over raw bytes: measured on this corpus, BPE cuts tokens per character
by roughly 2.3x versus byte encoding. At the ~46 tok/s this environment
sustains, that is the difference between ~330K and ~140K training tokens in a
two-hour run. Why byte-level over word-level: a word-level vocabulary is
unbounded and goes out-of-vocabulary on any unseen word; 4.5 MB of text cannot
support one.

Determinism is the whole reproducibility question for BPE, because merge order
depends on tie-breaking. The tie-break here is `(count, -pair_key)` used with
`max`, i.e. highest count first, then lowest pair id. That is a pure function of
the corpus, so two training runs on the same bytes produce identical merges and
an identical vocabulary fingerprint.

Special tokens are **never produced by encode()**. A document containing the
literal text "<eos>" encodes as its bytes, not as token 258. The model is told
where sequences end by the data pipeline, so string contents can never inject a
boundary.
"""
from __future__ import annotations

import hashlib
import heapq
import json
from collections import Counter
from pathlib import Path

# Bytes own 0-255. Specials sit above them.
PAD, BOS, EOS = 256, 257, 258
N_SPECIAL = 3
SPECIAL_TOKENS = {"<pad>": PAD, "<bos>": BOS, "<eos>": EOS}
BYTE_BASE = 0
MERGE_BASE = 256 + N_SPECIAL        # 259: first learned-merge id
N_BASE = MERGE_BASE                 # ids 0..258 are structural

SCHEMA = "skyla-nvtok-v1"
# Minimum vocabulary: all bytes plus the three specials. Anything smaller
# cannot represent both the byte alphabet and the specials.
MIN_VOCAB = N_BASE


class TokenizerError(ValueError):
    """Raised for structurally invalid tokenizer files or arguments."""


class NativeTokenizer:
    """Byte-level BPE tokenizer.

    Attributes
    ----------
    merges : list[tuple[int, int]]
        Learned merges in application order. ``merges[i]`` produces token
        ``MERGE_BASE + i``. The order is part of the format: applying them in a
        different order produces different ids for the same bytes.
    """

    def __init__(self, merges: list[tuple[int, int]] | None = None,
                 vocab_size: int | None = None) -> None:
        self.merges: list[tuple[int, int]] = list(merges or [])
        self._rank: dict[tuple[int, int], int] = {
            pair: i for i, pair in enumerate(self.merges)}
        self.vocab_size = MERGE_BASE + len(self.merges)
        if vocab_size is not None and vocab_size != self.vocab_size:
            raise TokenizerError(
                f"vocab_size {vocab_size} does not match "
                f"{self.vocab_size} implied by {len(self.merges)} merges")

    # ------------------------------------------------------------------ train
    @classmethod
    def train(cls, text: str, vocab_size: int = 512,
              verbose: bool = False) -> "NativeTokenizer":
        """Learn merges from ``text``.

        ``vocab_size`` counts the 256 base bytes and 3 specials, so
        ``vocab_size - 259`` merges are learned.
        """
        n_merges = vocab_size - MERGE_BASE
        if n_merges < 0:
            raise TokenizerError(
                f"vocab_size {vocab_size} below the {MERGE_BASE} minimum")

        ids: list[int] = list(text.encode("utf-8"))
        merges: list[tuple[int, int]] = []

        for step in range(n_merges):
            counts = Counter(zip(ids, ids[1:]))
            if not counts:
                break
            # Highest count, then lowest pair id. Pure function of the input.
            pair, count = max(counts.items(),
                              key=lambda kv: (kv[1], -_pair_key(kv[0])))
            if count < 2:
                break                  # a pair seen once cannot generalise
            merges.append(pair)
            ids = _apply_merge(ids, pair, MERGE_BASE + step)
            if verbose and step % 32 == 0:
                print(f"  merge {step + 1}/{n_merges}: {pair} count={count} "
                      f"remaining={len(ids)}", flush=True)

        return cls(merges)

    # ----------------------------------------------------------------- encode
    def encode(self, text: str, *, add_bos: bool = False,
               add_eos: bool = False) -> list[int]:
        """Encode to token ids. Never raises on arbitrary Unicode.

        Uses an incremental heap-ordered BPE rather than re-scanning the whole
        sequence once per merge. The rescan is O(merges * n); at 253 merges over
        4.5 MB that is ~1.1e9 interpreted iterations. The incremental form is
        O(n log n) and produces identical output because it always applies the
        lowest-ranked available merge, which is exactly what a merge table
        means.
        """
        ids: list[int] = list(text.encode("utf-8"))
        if len(ids) > 1 and self.merges:
            ids = self._bpe(ids)
        out = [BOS] + ids if add_bos else ids
        if add_eos:
            out = out + [EOS]
        return out

    def _bpe(self, ids: list[int]) -> list[int]:
        """Heap-ordered BPE over a doubly linked list of byte symbols."""
        n = len(ids)
        val = list(ids)
        nxt = list(range(1, n)) + [-1]
        prv = [-1] + list(range(0, n - 1))
        alive = [True] * n
        rank = self._rank

        where: dict[tuple[int, int], set[int]] = {}
        heap: list[tuple[int, int]] = []
        for i in range(n - 1):
            p = (val[i], val[i + 1])
            r = rank.get(p)
            if r is not None:
                where.setdefault(p, set()).add(i)
                heap.append((r, i))
        heapq.heapify(heap)

        while heap:
            r, left = heapq.heappop(heap)
            if left < 0 or left >= n or not alive[left]:
                continue
            right = nxt[left]
            if right < 0:
                continue
            p = (val[left], val[right])
            if rank.get(p) != r:
                continue                   # stale entry
            val[left] = MERGE_BASE + r
            alive[right] = False
            after = nxt[right]
            nxt[left] = after
            if after >= 0:
                prv[after] = left
            before = prv[left]
            for pos in (before, left, after):
                if pos < 0:
                    continue
                j = nxt[pos]
                if j < 0:
                    continue
                q = (val[pos], val[j])
                if q in rank:
                    where.setdefault(q, set()).add(pos)
                    heapq.heappush(heap, (rank[q], pos))
            where.get(p, set()).discard(left)

        out: list[int] = []
        i = 0
        while i >= 0:
            out.append(val[i])
            i = nxt[i]
        return out

    # ----------------------------------------------------------------- decode
    def decode(self, ids: list[int], *, keep_special: bool = False) -> str:
        """Decode to text.

        Expansion is iterative over an explicit stack because merges nest: a
        learned token can be built from tokens that were themselves merged. A
        single-level expansion silently corrupts text with depth-3+ merges, so
        no depth bound is assumed.

        Special ids are skipped (they mark structure, not content) unless
        ``keep_special``, in which case they render as their literal names.
        """
        out = bytearray()
        for i in ids:
            if not isinstance(i, int):
                raise TokenizerError(
                    f"token id must be int, got {type(i).__name__}")
            if i < 256:
                out.append(i)
                continue
            if i < MERGE_BASE:
                if keep_special:
                    name = {PAD: "<pad>", BOS: "<bos>", EOS: "<eos>"}[i]
                    out.extend(name.encode())
                continue
            idx = i - MERGE_BASE
            if idx >= len(self.merges):
                raise TokenizerError(f"token id {i} outside vocabulary")
            stack = [i]
            while stack:
                t = stack.pop()
                if t < 256:
                    out.append(t)
                elif t < MERGE_BASE:
                    pass
                else:
                    j = t - MERGE_BASE
                    if j >= len(self.merges):
                        raise TokenizerError(f"corrupt merge reference {t}")
                    a, b = self.merges[j]
                    # Push b then a so a pops first: byte order is preserved
                    # exactly, including mixed byte/merged children.
                    stack.append(b)
                    stack.append(a)
        return out.decode("utf-8", errors="replace")

    # ------------------------------------------------------------ persistence
    def to_dict(self) -> dict:
        return {
            "schema": SCHEMA,
            "merges": [[a, b] for a, b in self.merges],
            "vocab_size": self.vocab_size,
            "special": SPECIAL_TOKENS,
            "merge_base": MERGE_BASE,
        }

    def save(self, path: str | Path) -> str:
        """Write JSON and return the vocabulary fingerprint."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=0) + "\n",
                        encoding="utf-8")
        return self.fingerprint()

    @classmethod
    def load(cls, path: str | Path) -> "NativeTokenizer":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if raw.get("schema") != SCHEMA:
            raise TokenizerError(f"unknown schema {raw.get('schema')!r}")
        if raw.get("merge_base") not in (None, MERGE_BASE):
            raise TokenizerError(
                f"merge_base {raw.get('merge_base')!r} incompatible with "
                f"{MERGE_BASE}")
        merges = [(int(a), int(b)) for a, b in raw["merges"]]
        limit = MERGE_BASE + len(merges)
        for a, b in merges:
            if not (0 <= a < limit) or not (0 <= b < limit):
                raise TokenizerError("merge references a token outside the vocabulary")
        return cls(merges, vocab_size=raw.get("vocab_size"))

    def fingerprint(self) -> str:
        """SHA-256 over the merge table.

        Two tokenizers are interchangeable iff this matches; a model is only
        valid with the tokenizer it was trained against.
        """
        payload = json.dumps([[a, b] for a, b in self.merges],
                             separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()

    # --------------------------------------------------------------- helpers
    def tokens_per_char(self, text: str) -> float:
        n = len(text)
        return len(self.encode(text)) / n if n else 0.0

    def bytes_per_token(self, text: str) -> float:
        n = len(text.encode("utf-8"))
        return n / len(self.encode(text)) if text else 0.0


def _pair_key(pair: tuple[int, int]) -> int:
    return pair[0] * 1024 + pair[1]


def _apply_merge(ids: list[int], pair: tuple[int, int], new_id: int) -> list[int]:
    """Replace every non-overlapping occurrence of ``pair`` with ``new_id``.

    Non-overlapping matters: in "aaa" the pair (a,a) becomes one merged token
    plus a leftover, not an ill-defined half merge.
    """
    a, b = pair
    out: list[int] = []
    i = 0
    n = len(ids)
    while i < n:
        if i < n - 1 and ids[i] == a and ids[i + 1] == b:
            out.append(new_id)
            i += 2
        else:
            out.append(ids[i])
            i += 1
    return out

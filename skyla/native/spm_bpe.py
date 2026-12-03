"""M16: SKYLA multilingual BPE (spm-v1).

The reference tokenizer (nvtok-v1) is byte-level BPE with **no pre-tokenisation**.
Measured consequence: 224 of its 253 merges are ASCII, so a Chinese character
costs ~2 tokens and 62.7% of Chinese characters are split across token
boundaries (76.7% of Japanese). That is a vocabulary-allocation failure, not a
code defect, and it is the thing M16 exists to test.

`MultilingualBPE` changes exactly two things:

1. **Pre-tokenisation.** Text is split into runs of identical Unicode class
   (ASCII alnum, other letters, digits, whitespace, punctuation, symbols) plus a
   single leading space. Merges are learned from those chunks, as SentencePiece
   does. A merge can therefore never straddle a word boundary into an unrelated
   character class, so the merge budget goes to real subwords instead of to
   `'the'`-shaped noise from adjacent punctuation.

2. **Vocabulary budget chosen from data, not guessed.** `suggest_vocab_size`
   profiles the training split and reports the byte/token curve at several
   candidate sizes, so the choice is recorded rather than assumed.

Everything else is deliberately the same as the reference: raw UTF-8 bytes as the
base alphabet (every input representable, ids 0-255 == byte values), specials
above the byte range, the same merge-table serialisation idea, and a
fingerprint over the merge table.

What this does *not* do
-----------------------
No Unicode normalisation, no lowercasing, no NFC/NFD conversion. The reference
preserves bytes exactly and so does this; adding normalisation would silently
alter source text and break the corpus fingerprints. Round-trip is therefore
byte-exact by construction: decode concatenates the bytes each token stands for.

Trained on the train split only. `train()` takes text, not a split name, so it
cannot reach validation or test material on its own; the caller passing only
train text is enforced by `tools/m16_train_tokenizers.py` and asserted by a test.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

SCHEMA = "skyla-m16-spm-v1"

# Ids 0-255 are the raw byte values, exactly as in the reference tokenizer.
N_SPECIAL = 3
PAD, BOS, EOS = 256, 257, 258
SPECIAL_TOKENS = {"<pad>": PAD, "<bos>": BOS, "<eos>": EOS}
MERGE_BASE = 256 + N_SPECIAL
MIN_VOCAB = MERGE_BASE

# A leading space is attached to the following chunk, so " the" can be one token.
# This matters: without it, every word boundary costs a merge to re-learn.
_SPLIT = re.compile(
    r" ?[\u00c0-\u024f\u0370-\u03ff\u0400-\u04ff\u0590-\u05ff\u0600-\u06ff"
    r"\u0900-\u097f\u0980-\u09ff\u0a00-\u0a7f\u0a80-\u0aff\u0b00-\u0b7f"
    r"\u0b80-\u0bff\u0c00-\u0c7f\u0c80-\u0cff\u0d00-\u0d7f\u0e00-\u0e7f"
    r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\ufb50-\ufdff"
    r"\ufe70-\ufeff]+"
    r"| ?[0-9]+"
    r"| ?[A-Za-z]+"
    r"| ?[^\S\r\n]+"
    r"| ?[\r\n]+"
    r"| ?[^\w\s]+"
    r"| ?\w+"
    r"| ?\s+")


class MultilingualBPE:
    """Byte-aware BPE with class pre-tokenisation."""

    def __init__(self, merges: list[tuple[int, int]] | None = None,
                 vocab_size: int | None = None) -> None:
        self.merges: list[tuple[int, int]] = list(merges or [])
        self._rank = {p: i for i, p in enumerate(self.merges)}
        self.vocab_size = MERGE_BASE + len(self.merges)
        if vocab_size is not None and vocab_size != self.vocab_size:
            raise ValueError(
                f"vocab_size {vocab_size} != {self.vocab_size} implied by merges")

    # ------------------------------------------------------------------ pieces
    @staticmethod
    def pretokenise(text: str) -> list[str]:
        """Split into pre-tokenisation chunks. Lossless: ''.join(result) == text."""
        out = _SPLIT.findall(text)
        if "".join(out) != text:            # defensive: never lose a character
            raise ValueError("pre-tokenisation is not lossless")
        return out

    # ------------------------------------------------------------------- train
    @classmethod
    def train_quota(cls, text: str, vocab_size: int = 1024,
                    nonascii_share: float = 0.5,
                    verbose: bool = False) -> "MultilingualBPE":
        """BPE with an explicit per-class merge quota.

        Why not count-damping: a first attempt scored pairs by ``count**alpha``,
        which is a monotonic transform of ``count`` and therefore selects the
        identical pair at every step -- it produced a byte-identical merge table
        (same fingerprint) for alpha 1.0, 0.5 and 0.3. That is recorded here
        because "we reweighted by frequency" is a plausible-sounding idea that
        does nothing.

        What actually reallocates the budget is a quota. Merge steps alternate
        deterministically between two eligible sets: pairs with at least one
        non-ASCII byte, and pairs that are pure ASCII. ``nonascii_share`` sets the
        fraction of steps that may only choose from the non-ASCII set. Because
        the schedule is a fixed function of the step index, training stays
        deterministic and reproducible.
        """
        n_merges = vocab_size - MERGE_BASE
        if n_merges < 0:
            raise ValueError(f"vocab_size {vocab_size} below minimum {MERGE_BASE}")
        if not 0.0 <= nonascii_share <= 1.0:
            raise ValueError("nonascii_share must be in [0, 1]")
        words: Counter = Counter()
        for ch in cls.pretokenise(text):
            words[tuple(ch.encode("utf-8"))] += 1
        merges: list[tuple[int, int]] = []
        period = 100
        nonascii_slots = int(round(nonascii_share * period))
        for step in range(n_merges):
            want_nonascii = (step % period) < nonascii_slots
            counts_n: Counter = Counter()
            counts_a: Counter = Counter()
            for w, freq in words.items():
                for a, b in zip(w, w[1:]):
                    if a >= 0x80 or b >= 0x80:
                        counts_n[(a, b)] += freq
                    else:
                        counts_a[(a, b)] += freq
            pool = counts_n if want_nonascii else counts_a
            if not pool:
                pool = counts_a if want_nonascii else counts_n
            if not pool:
                break
            pair, _ = max(pool.items(),
                          key=lambda kv: (kv[1], -_pair_key(kv[0])))
            if pool[pair] < 2:
                break
            merges.append(pair)
            words = _merge_in_words(words, pair, MERGE_BASE + step)
            if verbose and step % 128 == 0:
                print(f"  merge {step+1}/{n_merges} {pair} "
                      f"count={pool[pair]} nonascii={want_nonascii}", flush=True)
        return cls(merges)

    @classmethod
    def train(cls, text: str, vocab_size: int = 1024,
              verbose: bool = False) -> "MultilingualBPE":
        """Learn merges from ``text``.

        Merges are counted per pre-tokenisation chunk, so a pair is only
        considered for merging inside a chunk and never across a class boundary.
        """
        n_merges = vocab_size - MERGE_BASE
        if n_merges < 0:
            raise ValueError(f"vocab_size {vocab_size} below minimum {MERGE_BASE}")

        chunks = cls.pretokenise(text)
        # Represent each chunk as a list of byte ids.
        words: Counter = Counter()
        for ch in chunks:
            words[tuple(ch.encode("utf-8"))] += 1

        merges: list[tuple[int, int]] = []
        for step in range(n_merges):
            counts: Counter = Counter()
            for w, freq in words.items():
                for a, b in zip(w, w[1:]):
                    counts[(a, b)] += freq
            if not counts:
                break
            pair, count = max(counts.items(),
                              key=lambda kv: (kv[1], -_pair_key(kv[0])))
            if count < 2:
                break
            new_id = MERGE_BASE + step
            merges.append(pair)
            words = _merge_in_words(words, pair, new_id)
            if verbose and step % 128 == 0:
                print(f"  merge {step+1}/{n_merges} {pair} count={count}",
                      flush=True)
        return cls(merges)

    # ------------------------------------------------------------------ encode
    def encode(self, text: str, *, add_bos: bool = False,
               add_eos: bool = False) -> list[int]:
        out: list[int] = []
        for ch in self.pretokenise(text):
            ids = list(ch.encode("utf-8"))
            out.extend(self._bpe(ids) if len(ids) > 1 else ids)
        if add_bos:
            out = [BOS] + out
        if add_eos:
            out = out + [EOS]
        return out

    def _bpe(self, ids: list[int]) -> list[int]:
        """Greedy lowest-rank merge over a linked list, as in the reference."""
        n = len(ids)
        val = list(ids)
        nxt = list(range(1, n)) + [-1]
        prv = [-1] + list(range(0, n - 1))
        alive = [True] * n
        rank = self._rank
        heap: list[tuple[int, int]] = []
        for i in range(n - 1):
            r = rank.get((val[i], val[i + 1]))
            if r is not None:
                heap.append((r, i))
        heapq.heapify(heap)
        while heap:
            r, left = heapq.heappop(heap)
            if left < 0 or left >= n or not alive[left]:
                continue
            right = nxt[left]
            if right < 0:
                continue
            if rank.get((val[left], val[right])) != r:
                continue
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
                rq = rank.get(q)
                if rq is not None:
                    heapq.heappush(heap, (rq, pos))
        out: list[int] = []
        i = 0
        while i >= 0:
            out.append(val[i])
            i = nxt[i]
        return out

    # ------------------------------------------------------------------ decode
    def decode(self, ids: list[int], *, keep_special: bool = False) -> str:
        out = bytearray()
        for i in ids:
            if i < 256:
                out.append(i)
            elif i < MERGE_BASE:
                if keep_special:
                    out.extend({PAD: "<pad>", BOS: "<bos>",
                                EOS: "<eos>"}[i].encode())
            else:
                out.extend(self._expand(i))
        return out.decode("utf-8", errors="replace")

    def _expand(self, token_id: int) -> bytes:
        out = bytearray()
        stack = [token_id]
        while stack:
            t = stack.pop()
            if t < 256:
                out.append(t)
            elif t < MERGE_BASE:
                continue
            else:
                idx = t - MERGE_BASE
                if idx >= len(self.merges):
                    raise ValueError(f"token {t} outside vocabulary")
                a, b = self.merges[idx]
                stack.append(b)
                stack.append(a)
        return bytes(out)

    # ------------------------------------------------------------- persistence
    def to_dict(self) -> dict:
        return {"schema": SCHEMA,
                "merges": [[a, b] for a, b in self.merges],
                "vocab_size": self.vocab_size,
                "special": SPECIAL_TOKENS,
                "merge_base": MERGE_BASE,
                "pretokeniser": "unicode-class-run-v1"}

    def save(self, path: str | Path) -> str:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), indent=0) + "\n", encoding="utf-8")
        return self.fingerprint()

    @classmethod
    def load(cls, path: str | Path) -> "MultilingualBPE":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if raw.get("schema") != SCHEMA:
            raise ValueError(f"unknown schema {raw.get('schema')!r}")
        if raw.get("merge_base") != MERGE_BASE:
            raise ValueError(f"merge_base {raw.get('merge_base')!r} incompatible")
        merges = [(int(a), int(b)) for a, b in raw["merges"]]
        limit = MERGE_BASE + len(merges)
        for a, b in merges:
            if not (0 <= a < limit) or not (0 <= b < limit):
                raise ValueError("merge references a token outside the vocabulary")
        return cls(merges, vocab_size=raw.get("vocab_size"))

    def fingerprint(self) -> str:
        payload = json.dumps([[a, b] for a, b in self.merges],
                             separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()


def _pair_key(pair: tuple[int, int]) -> int:
    return pair[0] * 100000 + pair[1]


def _merge_in_words(words: Counter, pair: tuple[int, int], new_id: int):
    out: Counter = Counter()
    a, b = pair
    for w, freq in words.items():
        if len(w) < 2:
            out[w] += freq
            continue
        merged: list[int] = []
        i = 0
        while i < len(w):
            if i < len(w) - 1 and w[i] == a and w[i + 1] == b:
                merged.append(new_id)
                i += 2
            else:
                merged.append(w[i])
                i += 1
        out[tuple(merged)] += freq
    return out


def suggest_vocab_size(train_text: str, candidates=(512, 1024, 1500, 2048)):
    """Report bytes/token for each candidate size, so the choice is recorded.

    This is a measurement over the training split only. It does not look at any
    evaluation data, and it does not select a size by evaluation loss.
    """
    rows = []
    for v in candidates:
        t = MultilingualBPE.train(train_text, vocab_size=v)
        ids = t.encode(train_text)
        n_b = len(train_text.encode("utf-8"))
        rows.append({"vocab_size": v, "merges": len(t.merges),
                     "tokens": len(ids),
                     "bytes_per_token": round(n_b / len(ids), 4)})
    return rows

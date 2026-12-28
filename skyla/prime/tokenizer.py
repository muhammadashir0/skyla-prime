"""SKYLA Prime tokenizer — byte-level BPE, trained from scratch.

Why byte-level BPE and not a borrowed vocabulary
------------------------------------------------
A tokenizer is not a neutral utility. A vocabulary trained on someone else's
corpus embeds their language mix, their whitespace conventions and their
token-frequency priors into every model trained on top of it. Requirement 5 is
that SKYLA owns its tokenizer, so this one is trained here, from a corpus that is
its own, and its merges are versioned as data.

Byte level matters for a second reason: the base vocabulary is the 256 byte
values, so *any* input is representable. There is no unknown token and no input
that can be silently mangled — a property that is easy to lose with a
word-piece vocabulary and hard to notice until production.

Determinism
-----------
Training is fully deterministic given (corpus, vocab_size, tie-break rule). Ties
in merge counts are broken by the lexicographically smaller pair, not by dict
order, so two machines produce byte-identical merges. Without that, "reproducible
training" (requirement 7) is not achievable: a different merge order produces a
different tokenization and therefore a different model.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

FORMAT_VERSION = 1


@dataclass
class Tokenizer:
    merges: list[tuple[int, int]] = field(default_factory=list)
    vocab_size: int = 256
    trained_on: str = ""
    version: str = ""

    # ---------------------------------------------------------------- vocab
    def _build(self) -> None:
        """Expand merges into the id->bytes table."""
        table: dict[int, bytes] = {i: bytes([i]) for i in range(256)}
        for idx, (a, b) in enumerate(self.merges):
            table[256 + idx] = table[a] + table[b]
        self._table = table
        # Reverse index for encoding: bytes -> id. Built once.
        self._rev = {v: k for k, v in table.items()}
        self._ranks = {pair: i for i, pair in enumerate(self.merges)}

    def __post_init__(self) -> None:
        self._build()

    @property
    def vocab(self) -> dict[int, bytes]:
        return self._table

    def __len__(self) -> int:
        return len(self._table)

    # --------------------------------------------------------------- encode
    def encode(self, text: str) -> list[int]:
        """Byte-level BPE encode using a rank-ordered heap.

        The obvious implementation -- scan for the best pair, merge it, rescan
        from the start -- is O(n) per merge and O(n*m) overall. On a 50k-char
        document with 128 merges that took 83 s, which made corpus
        tokenisation slower than model training. This version keeps a heap of
        candidate pairs and only revisits the neighbourhood of each merge, so
        cost is close to O(n log n). The output is identical: merges are still
        applied in strictly ascending rank order, which is what defines BPE.
        """
        import heapq

        ids = list(text.encode("utf-8"))
        n = len(ids)
        if n < 2:
            return ids

        # Doubly linked list over positions, so a merge is O(1) local surgery
        # and untouched positions are never rescanned.
        prev = [i - 1 for i in range(n)]
        nxt = [i + 1 for i in range(n)]
        nxt[n - 1] = -1
        alive = [True] * n

        def pair_rank(i: int, j: int):
            if i < 0 or j < 0:
                return None
            return self._ranks.get((ids[i], ids[j]))

        heap: list[tuple[int, int, int]] = []
        for i in range(n - 1):
            r = pair_rank(i, i + 1)
            if r is not None:
                heapq.heappush(heap, (r, i, i + 1))

        while heap:
            rank, i, j = heapq.heappop(heap)
            # Skip stale entries: either endpoint was consumed by an earlier
            # merge, or the pair no longer matches what was pushed.
            if not alive[i] or not alive[j] or nxt[i] != j:
                continue
            if pair_rank(i, j) != rank:
                continue
            ids[i] = 256 + rank
            alive[j] = False
            nxt[i] = nxt[j]
            if nxt[j] != -1:
                prev[nxt[j]] = i
            # Only the two new adjacencies can be merge candidates.
            p_i = prev[i]
            for a, b in ((p_i, i), (i, nxt[i])):
                r = pair_rank(a, b)
                if r is not None:
                    heapq.heappush(heap, (r, a, b))

        out = []
        k = 0
        while k != -1:
            out.append(ids[k])
            k = nxt[k]
        return out

    def encode_batch(self, texts: list[str]) -> list[list[int]]:
        return [self.encode(t) for t in texts]

    # --------------------------------------------------------------- decode
    def decode(self, ids: list[int]) -> str:
        raw = b"".join(self._table.get(i, b"") for i in ids)
        # A byte-level vocabulary can cut a multi-byte character across two
        # tokens. Strict decoding would raise; we decode with replacement so a
        # truncated sequence is visible as U+FFFD rather than an exception in the
        # middle of a generation loop.
        return raw.decode("utf-8", errors="replace")

    # ----------------------------------------------------------- persistence
    def to_dict(self) -> dict:
        return {
            "format_version": FORMAT_VERSION,
            "vocab_size": len(self._table),
            "trained_on": self.trained_on,
            "version": self.version,
            "merges": [[a, b] for a, b in self.merges],
        }

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.write_text(json.dumps(self.to_dict(), indent=1, sort_keys=True) + "\n",
                     encoding="utf-8")

    @classmethod
    def from_dict(cls, d: dict) -> "Tokenizer":
        if d.get("format_version") != FORMAT_VERSION:
            raise ValueError(f"unsupported tokenizer format {d.get('format_version')!r}")
        merges = [(int(a), int(b)) for a, b in d["merges"]]
        return cls(merges=merges, trained_on=d.get("trained_on", ""),
                   version=d.get("version", ""))

    @classmethod
    def load(cls, path: str | Path) -> "Tokenizer":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def fingerprint(self) -> str:
        """Content hash of the vocabulary and merge order."""
        import hashlib
        payload = json.dumps(self.to_dict(), sort_keys=True,
                             separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()


def _pair_counts(corpus: list[list[int]]) -> Counter:
    c: Counter = Counter()
    for seq in corpus:
        for a, b in zip(seq, seq[1:]):
            c[(a, b)] += 1
    return c


def train_bpe(text: str, vocab_size: int = 512) -> Tokenizer:
    """Train byte-level BPE. Deterministic for a given input and vocab size."""
    if vocab_size < 256:
        raise ValueError("vocab_size must be at least 256 (the byte alphabet)")
    n_merges = vocab_size - 256
    corpus = [list(text.encode("utf-8"))]
    merges: list[tuple[int, int]] = []

    for _ in range(n_merges):
        counts = _pair_counts(corpus)
        if not counts:
            break
        # Deterministic tie-break: highest count, then lexicographically smallest
        # pair. Sorting by count alone would let dict insertion order decide,
        # which differs between runs once hashing is randomised.
        best = min(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        if counts[best] < 2:
            break
        merges.append(best)
        new_id = 256 + len(merges) - 1
        rebuilt: list[list[int]] = []
        for seq in corpus:
            out: list[int] = []
            i = 0
            while i < len(seq):
                if i + 1 < len(seq) and seq[i] == best[0] and seq[i + 1] == best[1]:
                    out.append(new_id)
                    i += 2
                else:
                    out.append(seq[i])
                    i += 1
            rebuilt.append(out)
        corpus = rebuilt

    return Tokenizer(merges=merges, version="1", trained_on=str(len(text)))

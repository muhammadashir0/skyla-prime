"""Document-aware batching and deterministic shuffling.

`skyla/prime/train.py` builds training windows from a flat list of token ids.
That is correct only if the id stream is one document. When a corpus is
concatenated, a window that straddles a boundary contains the tail of one
document and the head of another, and the model is trained to predict the second
document's opening token from the first document's closing token. There is no
such relationship in the data.

This module supplies windows that never cross a document boundary, ordered by a
seeded permutation that is reproducible from the seed alone.

Determinism
-----------
`random.Random(seed)` is reproducible within a Python version but its algorithm
is not a compatibility promise, and a training run whose data order depends on a
CPython implementation detail is not reproducible. The permutation here is a
sort by BLAKE2b(seed, index), which is stable across versions, platforms and
processes.

Coverage
--------
Windows are drawn from documents in a fixed order, and each document contributes
as many whole windows as it can hold. The fraction of tokens actually seen is
reported, because a shuffled-window sampler that silently visits 60% of the
corpus is the kind of thing that makes two runs disagree for reasons nobody can
find.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .ids import sha256_json, short_id


def _key(seed: int, doc_id: str, start: int) -> str:
    """Stable ordering key.

    Not `hash()`: Python's string hash is salted per process by default, so an
    order derived from it changes between runs and a training run would visit
    the corpus in a different order each time. BLAKE2b over the parts is stable
    across processes, versions and platforms.
    """
    return hashlib.blake2b(f"{seed}\x00{doc_id}\x00{start}".encode(),
                           digest_size=8).hexdigest()


@dataclass
class Window:
    """One training window and where it came from."""

    doc_id: str
    start: int
    ids: list[int]

    def __len__(self) -> int:
        return len(self.ids)


class DocumentAwareBatcher:
    """Turn per-document token streams into batches of contiguous windows.

    Parameters
    ----------
    documents
        ``(doc_id, token_ids)`` pairs. Documents shorter than ``block_size + 1``
        are skipped and counted, not padded: padding a short document teaches
        the model to predict pad tokens.
    block_size
        Context length. Each window is ``block_size + 1`` ids so that inputs and
        targets are the same window shifted by one.
    seed
        Permutation seed. Identical seeds produce identical orderings.
    """

    def __init__(self, documents: list[tuple[str, list[int]]], *,
                 block_size: int, seed: int = 1337) -> None:
        if block_size < 1:
            raise ValueError("block_size must be positive")
        self.block_size = block_size
        self.seed = seed
        self.skipped_short: list[str] = []
        self._windows: list[Window] = []

        for doc_id, ids in documents:
            if len(ids) < block_size + 1:
                self.skipped_short.append(doc_id)
                continue
            n_full = (len(ids) - 1) // block_size
            for k in range(n_full):
                start = k * block_size
                self._windows.append(
                    Window(doc_id=doc_id, start=start,
                           ids=ids[start:start + block_size + 1]))

        # Deterministic permutation. Sorting by a keyed hash is O(n log n) with
        # no RNG state and no dependence on the iteration order of anything.
        self._windows.sort(key=lambda w: (_key(seed, w.doc_id, w.start),
                                          w.doc_id, w.start))

    # -- statistics ---------------------------------------------------------

    @property
    def n_windows(self) -> int:
        return len(self._windows)

    def tokens_covered(self) -> int:
        return sum(len(w) - 1 for w in self._windows)

    def tokens_available(self, documents: list[tuple[str, list[int]]]) -> int:
        return sum(len(ids) for _, ids in documents)

    def coverage(self, documents: list[tuple[str, list[int]]]) -> float:
        total = self.tokens_available(documents)
        return round(self.tokens_covered() / total, 4) if total else 0.0

    def documents_represented(self) -> list[str]:
        return sorted({w.doc_id for w in self._windows})

    def fingerprint(self) -> str:
        """Identity of the exact sequence this batcher will produce."""
        return sha256_json({
            "seed": self.seed,
            "block_size": self.block_size,
            "order": [[w.doc_id, w.start] for w in self._windows],
        })

    def batch_id(self) -> str:
        return "batch-" + short_id(self.fingerprint())

    # -- iteration ----------------------------------------------------------

    def batches(self, batch_size: int, *, steps: int | None = None,
                epoch: int = 0):
        """Yield lists of windows, `batch_size` at a time.

        A run longer than one epoch reshuffles per epoch by mixing the epoch
        into the seed, so a second pass is not a replay of the first. The first
        epoch of every run is identical, which is what makes a short run
        comparable across machines.
        """
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if steps is not None and steps < 1:
            return

        produced = 0
        ep = epoch
        while steps is None or produced < steps:
            order = self._windows
            if ep:
                order = sorted(order, key=lambda w: (
                    _key(self.seed + ep * 7919, w.doc_id, w.start),
                    w.doc_id, w.start))
            for i in range(0, len(order), batch_size):
                if steps is not None and produced >= steps:
                    return
                yield order[i:i + batch_size]
                produced += 1
            if not order:
                return
            ep += 1

    def update_count(self, batch_size: int, steps: int) -> int:
        """Exact number of optimizer updates a run of `steps` performs.

        One update per batch, no accumulation and no skipped final step. This
        exists because Milestone 4's cosine schedule ended at lr == 0 and the
        last step applied a zero update: 60 configured steps performed 59 real
        updates. Stating the number and asserting it afterwards is cheaper than
        discovering the discrepancy a milestone later.
        """
        return max(0, steps)

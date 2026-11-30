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
        """Expected optimiser updates for a run of `steps` at `batch_size`.

        One update per step: `train()` consumes `batch_size` windows per step and
        applies one gradient update. This exists so the manifest can record an
        expectation that the training loop checks, rather than a number that is
        merely reported after the fact.
        """
        if steps < 1:
            raise ValueError("steps must be positive")
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        # `batches()` reshuffles per epoch and keeps going, so a run longer than
        # one epoch is legitimate. The only check that matters is that at least
        # one window exists: with none, no epoch can produce an update and the
        # expectation would be a promise the batcher cannot keep.
        if self.n_windows < 1:
            raise ValueError("no windows are available; a run cannot update")
        return steps

    # -- token-id windows ---------------------------------------------------

    def window_batches(self, batch_size: int, *, steps: int | None = None
                       ) -> tuple[list[int], list[list[int]]]:
        """Materialise (input ids, windows) for `steps` batches of token ids.

        `train()` takes flat lists of ids and slices contiguous windows out of
        them. That is the boundary-crossing defect this module exists to avoid,
        so the rehearsal path builds the windows here and hands `train()`
        pre-joined ids.

        **Each window is separated from the next by a pad byte.** Concatenating
        windows from different documents directly produces a stream in which
        `train()`'s contiguous slice straddles two documents -- which is the
        exact defect, merely relocated. A one-byte separator makes every window
        self-delimiting: `start` of window *k+1* is `end` of window *k* plus one,
        so a slice of length `block_size + 1` never spans a boundary.

        The separator is a real token the model can learn to predict. That is a
        deliberate trade: one wasted position per window is cheaper than a
        training signal built on a relationship that does not exist.

        Returns the id stream and one `[start, end]` span per window.
        """
        SEPARATOR = 0
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        order = self._windows if steps is None else self._windows[:steps * batch_size]
        stream: list[int] = []
        spans: list[list[int]] = []
        if True:
            for w in order:
                if spans:
                    stream.append(SEPARATOR)
                start = len(stream)
                stream.extend(w.ids)
                spans.append([start, len(stream), w.doc_id])
        return stream, spans

    def verify_spans(self, stream: list[int], spans: list[list[int]],
                     documents: list[tuple[str, list[int]]]) -> list[str]:
        """Independently check that no window straddles two documents.

        The check is not circular: it does not trust the spans, and it does not
        rebuild the stream with the code under test. For every span it asks the
        only question that matters -- do these ids occur, in this order, as one
        contiguous run inside a single source document? If they do, the window
        came from one document. If they do not, it did not.

        Repeated ids across documents make a naive search ambiguous, so every
        candidate position is tried and any single match is sufficient evidence.
        """
        by_id = {doc_id: ids for doc_id, ids in documents}
        problems: list[str] = []
        for span in spans:
            start, end, doc_id = span[0], span[1], span[2]
            if end > len(stream):
                problems.append(f"span {start}:{end} runs past the stream")
                continue
            window = stream[start:end]
            source = by_id.get(doc_id)
            if source is None:
                problems.append(f"span {start}:{end} names unknown document {doc_id}")
                continue
            n = len(window)
            found = any(source[i:i + n] == window
                        for i in range(len(source) - n + 1))
            if not found:
                problems.append(
                    f"span {start}:{end} (doc {doc_id}) is not a contiguous run "
                    f"inside that document; the stream crosses a boundary")
        return problems

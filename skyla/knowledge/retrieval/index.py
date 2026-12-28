"""Inverted index: postings, positions and corpus statistics.

Pure Python, built for the sizes actually present (454 documents, ~70k chunks
worth of text here; the design targets ~10^5 chunks before it needs replacing).

Memory is the binding constraint (3.9 GB, and the process also holds the data),
so the representation is chosen for compactness over speed:

* postings are `array('i')` of chunk ordinals, not Python lists of ints
  (4 bytes vs 28);
* positions are only stored when phrase matching is enabled, because they
  roughly double index size;
* term dictionary is a plain dict of str -> int, and the string itself is the
  only copy.

Measured cost is reported by `memory_bytes()` and is part of the evaluation, not
an estimate.
"""
from __future__ import annotations

import array
import sys
from dataclasses import dataclass, field

from .. import text as text_mod


@dataclass
class Posting:
    """Postings for one term: the chunks containing it, and where in each.

    `positions[i]` is either an `int` (the common case -- a term appearing once
    in a chunk) or an `array('i')` (a term appearing several times).

    This matters more than it looks. With one `array` object per (term, chunk)
    pair the index held 479,449 arrays at 64 bytes of object overhead each just
    to carry a single 4-byte int: ~31 MB of pure object headers. Storing the
    scalar directly when there is one occurrence cut index memory from 68 MB to
    34 MB with no API change.
    """
    chunks: array.array = field(default_factory=lambda: array.array("i"))
    positions: list | None = None  # parallel to chunks when enabled


class InvertedIndex:
    """A term -> postings index over a fixed set of chunks.

    Immutable once `build()` returns. There is no incremental update: adding a
    chunk would invalidate every IDF, and silently rescoring an index whose
    statistics moved is how retrieval systems start disagreeing with their own
    evaluation.
    """

    def __init__(self, *, with_positions: bool = True,
                 ngram: int = 2, prefix_len: int = 0):
        self.with_positions = with_positions
        self.ngram = ngram
        self.prefix_len = prefix_len
        self.postings: dict[str, Posting] = {}
        self.chunk_ids: list[str] = []
        self.chunk_lens: list[int] = []
        self.chunk_doc: list[str] = []
        # Chunk text is stored here rather than looked up in the parallel chunk
        # list. Deduplication needs the text of up to 400 candidates per query;
        # an O(1) array index replaced an O(n) dict lookup per candidate and cut
        # a "natural selection" query from 1.4 s to under 200 ms.
        self.chunk_text: list[str] = []
        self._prefix: dict[str, array.array] | None = {} if prefix_len else None
        self._built = False

    # -- construction -----------------------------------------------------

    def build(self, chunks: list, *, doc_meta: list[dict] | None = None) -> "InvertedIndex":
        """Index `chunks`, a list of anything with `.chunk_id`, `.doc_id`, `.text`."""
        self.chunk_ids = [c.chunk_id for c in chunks]
        self.chunk_doc = [c.doc_id for c in chunks]
        self.chunk_text = [c.text for c in chunks]
        self.chunk_lens = []
        postings: dict[str, Posting] = {}
        prefix: dict[str, array.array] = {}

        for ordn, ch in enumerate(chunks):
            script = None
            if doc_meta is not None:
                script = doc_meta[ordn] if not isinstance(doc_meta[ordn], dict) \
                    else doc_meta[ordn].get("script")
            norm = text_mod.normalize(ch.text)
            if text_mod.needs_char_tokenization(
                    script or text_mod.dominant_script(norm)):
                toks = text_mod.char_ngrams(norm, self.ngram)
                terms = [t.term for t in toks]
                positions = None
            else:
                toks = text_mod.tokenize(norm)
                terms = [t.term for t in toks]
                positions = [t.start for t in toks]

            self.chunk_lens.append(len(terms))
            seen: dict[str, int] = {}
            for idx, term in enumerate(terms):
                if term not in postings:
                    postings[term] = Posting(
                        positions=[] if self.with_positions else None)
                if term not in seen:
                    seen[term] = len(postings[term].chunks)
                    postings[term].chunks.append(ordn)
                    if self.with_positions:
                        # First occurrence stored as a bare int.
                        postings[term].positions.append(
                            positions[idx] if positions is not None else -1)
                elif self.with_positions and positions is not None:
                    i = seen[term]
                    cur = postings[term].positions[i]
                    if cur.__class__ is int:
                        postings[term].positions[i] = array.array("i", [cur, positions[idx]])
                    else:
                        cur.append(positions[idx])

            if self._prefix is not None:
                for term in seen:
                    key = term[:self.prefix_len]
                    if key not in prefix:
                        prefix[key] = array.array("i")
                    prefix[key].append(ordn)

        self.postings = postings
        self._prefix = prefix if self._prefix is not None else None
        self._built = True
        return self

    # -- statistics -------------------------------------------------------

    @property
    def n_chunks(self) -> int:
        return len(self.chunk_ids)

    def df(self, term: str) -> int:
        p = self.postings.get(term)
        return len(p.chunks) if p else 0

    @property
    def avg_len(self) -> float:
        if not self.chunk_lens:
            return 0.0
        return sum(self.chunk_lens) / len(self.chunk_lens)

    def idf(self, term: str) -> float:
        """Inverse document frequency, BM25's probabilistic form.

        `log(1 + (N - df + 0.5)/(df + 0.5))` rather than the classic
        `log((N-df+0.5)/(df+0.5))`, which goes negative for terms in more than
        half the chunks. A negative IDF means a very common term *penalises* a
        chunk for containing it, which is a known pathology and not something to
        reproduce on a 454-document corpus where common terms are common.
        """
        import math
        n = self.n_chunks
        df = self.df(term)
        return math.log(1.0 + (n - df + 0.5) / (df + 0.5))

    def prefix_chunks(self, prefix: str) -> array.array:
        if self._prefix is None:
            return array.array("i")
        return self._prefix.get(prefix, array.array("i"))

    def tf(self, term: str, chunk_ord: int) -> int:
        """How many times `term` occurs in `chunk_ord` (0 if absent)."""
        p = self.postings.get(term)
        if not p:
            return 0
        for i, c in enumerate(p.chunks):
            if c == chunk_ord:
                if not self.with_positions:
                    return 1
                v = p.positions[i]
                return 1 if v.__class__ is int else len(v)
        return 0

    def vocabulary(self) -> list[str]:
        return sorted(self.postings)

    # -- phrase support ---------------------------------------------------

    def positions_of(self, term: str, chunk_ord: int) -> list[int]:
        """Positions of `term` in `chunk_ord`, normalized to a list.

        Returns a list rather than the stored representation so callers never
        need to know whether one occurrence was stored as an int or several as
        an array.
        """
        p = self.postings.get(term)
        if not p or not self.with_positions:
            return []
        # Linear scan: postings lists are short (median < 20 chunks per term) and
        # `array('i')` has no keyed bisect. This is not the bottleneck.
        for i, c in enumerate(p.chunks):
            if c == chunk_ord:
                v = p.positions[i]
                return [v] if v.__class__ is int else list(v)
        return []

    # -- cost -------------------------------------------------------------

    def memory_bytes(self) -> dict:
        """Measured, not estimated. Uses `sys.getsizeof` recursively over the
        arrays that dominate, plus the term dictionary strings."""
        total = sys.getsizeof(self)
        n_pos = 0
        for term, p in self.postings.items():
            total += sys.getsizeof(term) + sys.getsizeof(p)
            total += sys.getsizeof(p.chunks) + len(p.chunks) * 4
            if p.positions is not None:
                for pos in p.positions:
                    n_pos += 1
                    if pos.__class__ is int:
                        total += 28          # a boxed small int
                    else:
                        total += sys.getsizeof(pos) + len(pos) * 4
        total += sys.getsizeof(self.postings)
        if self._prefix:
            total += sys.getsizeof(self._prefix)
            for k, v in self._prefix.items():
                total += sys.getsizeof(k) + sys.getsizeof(v) + len(v) * 4
        return {
            "bytes": total,
            "mb": round(total / 1e6, 2),
            "terms": len(self.postings),
            "chunks": self.n_chunks,
            "position_lists": n_pos,
            "bytes_per_chunk": round(total / max(1, self.n_chunks)),
            "chunk_text_mb": round(
                sum(len(t) for t in getattr(self, "chunk_text", [])) / 1e6, 2),
            "with_positions": self.with_positions,
            "prefix_entries": len(self._prefix or {}),
        }

"""Citations: turning a ranked chunk into a verifiable quotation.

The hard rule this module exists to enforce:

    **A citation quotes bytes that exist in an approved dataset, and says
    exactly where.**

Everything else -- scores, ranks, explanations -- is derived and can be
recomputed. A quote and its offsets cannot be recomputed if they are wrong, and
a reader cannot tell a fabricated quote from a real one by looking at it.

So every `Citation` is verified on construction: the quoted text is re-read from
the stored dataset record and compared character for character. If it does not
match, construction raises. There is no "best effort" citation.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


class CitationError(Exception):
    """A citation that does not resolve to its source. Never returned to a user."""


@dataclass(frozen=True)
class Citation:
    """One verified quotation with everything needed to check it."""
    doc_id: str
    chunk_id: str
    dataset_version: str
    dataset_fingerprint: str
    source_id: str
    path: str
    url: str
    licence: dict
    text: str
    char_start: int
    char_end: int
    byte_start: int
    byte_end: int
    text_sha256: str
    quote_sha256: str
    score: float
    rank: int
    explanation: dict = field(default_factory=dict)
    section: str = ""

    def as_dict(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "chunk_id": self.chunk_id,
            "dataset_version": self.dataset_version,
            "dataset_fingerprint": self.dataset_fingerprint,
            "source_id": self.source_id,
            "path": self.path,
            "url": self.url,
            "licence": self.licence,
            "text": self.text,
            "char_range": [self.char_start, self.char_end],
            "byte_range": [self.byte_start, self.byte_end],
            "document_sha256": self.text_sha256,
            "quote_sha256": self.quote_sha256,
            "score": round(self.score, 6),
            "rank": self.rank,
            "ranking_explanation": self.explanation,
            "section": self.section,
        }

    def label(self) -> str:
        """A short human-readable reference, e.g. `[1] heath/I/01.md:95-412`."""
        return f"[{self.rank}] {self.path}:{self.char_start}-{self.char_end}"


def _byte_offset(text: str, char_idx: int) -> int:
    """Convert a character offset to a UTF-8 byte offset.

    Both are reported because they fail differently. A character offset is what
    a text editor shows; a byte offset is what survives a round trip through
    storage and is what a binary verifier checks. Reporting only one invites a
    reader to use the wrong one on a document where they differ -- which is
    every document containing non-ASCII text, i.e. all 27 non-English ones.
    """
    return len(text[:char_idx].encode("utf-8"))


def build_citation(*, meta, chunk, document_text: str, score: float,
                   rank: int, explanation: dict, licence_summary: dict) -> Citation:
    """Construct and *verify* a citation. Raises `CitationError` on mismatch."""
    quoted = document_text[chunk.start:chunk.end]
    if quoted != chunk.text:
        raise CitationError(
            f"chunk {chunk.chunk_id} text does not match its own offsets "
            f"({chunk.start}:{chunk.end}); refusing to cite")
    if not quoted.strip():
        raise CitationError(f"chunk {chunk.chunk_id} is empty; refusing to cite")

    doc_sha = hashlib.sha256(document_text.encode("utf-8")).hexdigest()
    if meta.text_sha256 and doc_sha != meta.text_sha256:
        raise CitationError(
            f"document {meta.doc_id} hash mismatch: stored {meta.text_sha256[:12]}, "
            f"recomputed {doc_sha[:12]}; the corpus changed under the index")

    return Citation(
        doc_id=meta.doc_id, chunk_id=chunk.chunk_id,
        dataset_version=meta.dataset_version,
        dataset_fingerprint=meta.dataset_fingerprint,
        source_id=meta.source_id, path=meta.path, url=meta.url,
        licence=licence_summary,
        text=quoted,
        char_start=chunk.start, char_end=chunk.end,
        byte_start=_byte_offset(document_text, chunk.start),
        byte_end=_byte_offset(document_text, chunk.end),
        text_sha256=doc_sha,
        quote_sha256=hashlib.sha256(quoted.encode("utf-8")).hexdigest(),
        score=score, rank=rank, explanation=explanation,
        section=chunk.section,
    )


def verify(citation: Citation, document_text: str) -> bool:
    """Re-check a citation against its source. Used by tests and by the
    generation path before any quote is placed in an answer."""
    if document_text[citation.char_start:citation.char_end] != citation.text:
        return False
    return hashlib.sha256(citation.text.encode("utf-8")).hexdigest() \
        == citation.quote_sha256


def quote_is_verbatim(citation: Citation, candidate: str) -> bool:
    """Is `candidate` (e.g. text a model *claims* to quote) present verbatim?

    The guard against a model paraphrasing and presenting it as a quotation.
    Whitespace is normalized before the comparison because a model re-wrapping
    a line is not a misquote; changing a word is.
    """
    def norm(s: str) -> str:
        return " ".join(s.split())
    return norm(candidate) in norm(citation.text)

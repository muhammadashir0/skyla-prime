"""Fixtures for PRIME KNOWLEDGE tests.

Two tiers, because the real corpus takes 8 s to index:

* `tiny` -- a handful of hand-built documents, built in milliseconds. Used for
  behaviour tests (tokenization, citations, abstention, validation) where the
  corpus content is irrelevant.
* `real` -- the four approved v7 datasets. Session-scoped so the 8 s index build
  happens once. Used for the tests that assert things about *actual* data:
  citation accuracy against stored bytes, absence of protected documents,
  language coverage.

A behaviour test that silently depended on real corpus content would break when
the corpus changed, and a provenance test that ran on a toy corpus would prove
nothing about the real one. Keeping them separate makes the distinction visible.
"""
from __future__ import annotations

import pytest


class FakeChunk:
    def __init__(self, doc_id, chunk_id, text, start=0, end=None, section="",
                 ordn=0):
        self.doc_id = doc_id
        self.chunk_id = chunk_id
        self.text = text
        self.start = start
        self.end = end if end is not None else start + len(text)
        self.section = section
        self.ord = int(chunk_id.rsplit("#c", 1)[-1]) if "#c" in chunk_id else 0
        self.global_ord = ordn

    @property
    def n_words(self):
        from skyla.knowledge import text as T
        return T.word_count(self.text)

    @property
    def n_terms(self):
        from skyla.knowledge import text as T
        return len(T.terms(self.text))


@pytest.fixture(scope="session")
def real():
    """The real indexed corpus. Skipped if the datasets are absent."""
    from skyla.knowledge import corpus as C
    from skyla.data import registry as reg
    import pathlib
    path = pathlib.Path("datasets/skyla-mathematics-v7/"
                        "skyla-mathematics-v7-c8b4ff0b5f5d")
    if not path.exists():
        pytest.skip("v7 datasets not present in this checkout")
    return C.load()


@pytest.fixture(scope="session")
def bench():
    from skyla.knowledge.eval import benchmark as B
    return B.load()

"""PRIME KNOWLEDGE — SKYLA's local retrieval and grounding engine.

Independent of `skyla.knowledge.store` (the pre-existing SQLite FTS5 store used
by the API's research workflow). That module is untouched and still serves its
callers; this package is the retrieval engine built in Milestone 8 and lives
beside it rather than replacing it, because replacing it would break
`skyla/api/app.py` and three security tests for no benefit.

Quick start::

    from skyla.knowledge import corpus, engine
    ic = corpus.load()                       # four approved v7 datasets
    result = engine.ask(ic, "why do triangles have equal base angles")

Module map:

    text.py        normalization, tokenization, script detection
    parse.py       Markdown/Python/YAML -> structural spans with exact offsets
    chunk.py       spans -> citable chunks
    metadata.py    trust gate: licence, quarantine, verification
    corpus.py      dataset registry -> in-memory index (no second registry)
    search.py      query -> ranked chunks (filters, dedupe)
    context.py     bounded context assembly, derived summaries kept separate
    engine.py      the single entry point (ask / search / explain)

    retrieval/     index, scoring functions, query language
    evidence/      citations, conflict detection, abstention
    generation/    SKYLA model interface + answer validation
    eval/          protected retrieval benchmark
"""
from __future__ import annotations

__all__ = ["corpus", "search", "context", "engine", "text", "chunk",
           "metadata", "parse"]

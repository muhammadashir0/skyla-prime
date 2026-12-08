"""Shared fixtures: small synthetic datasets with known structure."""
from __future__ import annotations

import pytest

from skyla.data import dedupe, registry, sources


def make_records(n: int = 20, *, source_ids: list[str] | None = None,
                 text=None):
    """Distinct documents from a set of sources, with deterministic text."""
    src_ids = source_ids or [sources.internal_sources().all()[0].source_id]
    out = []
    for i in range(n):
        body = (text(i) if text else
                f"Document {i} discusses component {i % 7} in section {i}.\n"
                f"Its distinctive sentence number is {i * 31 + 7}.\n" * 4)
        out.append(registry.Record(
            doc_id=f"doc-{i:03d}", source_id=src_ids[i % len(src_ids)],
            path=f"area{i % 4}/file{i:03d}.md", text=body, licence_id="MIT"))
    return out


@pytest.fixture
def src_registry():
    return sources.internal_sources()


@pytest.fixture
def records(src_registry):
    return make_records(20, source_ids=[s.source_id for s in src_registry.all()])


@pytest.fixture
def docs(records):
    return [dedupe.Doc(r.doc_id, r.text, r.source_id, r.path) for r in records]


@pytest.fixture
def source_groups(src_registry):
    return {s.source_id: s.group_identity() for s in src_registry.all()}

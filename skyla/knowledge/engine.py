"""The single entry point for PRIME KNOWLEDGE.

`ask()` is what a caller should use. Everything below it is separable so that
retrieval can be used without generation, citations can be used without context
assembly, and the evaluation can drive the pieces it needs.

The point of a single façade is that every path through it performs the same
checks in the same order:

    load -> admit -> retrieve -> verify citation -> assemble context
         -> validate answer or abstain

A caller that reaches past `ask()` into the internals is responsible for those
checks itself, and the modules say so where it applies.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .context import AssembledContext, assemble_context
from .corpus import IndexedCorpus, load
from .evidence.assemble import EvidenceSet, assemble
from .generation.answer import GroundedAnswer, answer as _answer, capability
from .search import SearchOutcome, search as _search


@dataclass
class Response:
    """Everything `ask()` knows, including what it could not do."""
    question: str
    grounded: GroundedAnswer
    context: AssembledContext | None
    evidence: EvidenceSet
    mode: str
    mode_status: str
    notes: list[str] = field(default_factory=list)

    @property
    def abstained(self) -> bool:
        return self.evidence.abstained

    @property
    def citations(self):
        return self.evidence.citations

    def as_dict(self) -> dict:
        return {
            "question": self.question,
            "mode": self.mode,
            "mode_status": self.mode_status,
            "abstained": self.abstained,
            "notes": self.notes,
            "answer": self.grounded.as_dict(),
        }

    def render(self) -> str:
        """Plain-text rendering for a human or a log."""
        out: list[str] = []
        if self.evidence.abstained:
            out.append(f"ABSTAINED ({self.evidence.reason})")
            detail = self.evidence.detail.get("explanation")
            if detail:
                out.append(detail)
            return "\n".join(out)
        if self.grounded.answer:
            out.append(self.grounded.answer)
        out.append("")
        out.append(f"SOURCES ({len(self.citations)})")
        for c in self.citations:
            out.append(f"  {c.label()}  {c.licence['name']}  score={c.score:.2f}")
        if self.evidence.conflicts:
            out.append("")
            out.append(f"UNRESOLVED DISAGREEMENTS ({len(self.evidence.conflicts)})")
            for c in self.evidence.conflicts:
                out.append(f"  {c['a']['path']} vs {c['b']['path']} "
                           f"({', '.join(c['signals'])})")
        return "\n".join(out)


def ask(ic: IndexedCorpus, question: str, *, mode: str = "evidence_context",
        limit: int = 5, char_budget: int = 4000, model=None,
        checkpoint_path: str | None = None, min_coverage: float = 0.34) -> Response:
    """Answer `question` from `ic`, in the requested mode.

    Never raises for an unanswerable question: it abstains. That is a deliberate
    contract, because a caller that has to catch an exception to learn "no
    evidence" will eventually not bother.
    """
    ev = assemble(ic, question, limit=limit, min_coverage=min_coverage)
    ctx = assemble_context(ev, char_budget=char_budget) if ev.citations else None
    grounded = _answer(ev, mode=mode, context=ctx, model=model,
                       checkpoint_path=checkpoint_path)
    notes = list(grounded.notes)
    if ev.abstained:
        notes.append(f"abstained: {ev.reason}")
    return Response(
        question=question, grounded=grounded, context=ctx, evidence=ev,
        mode=grounded.mode, mode_status=grounded.mode_status, notes=notes,
    )


def search(ic: IndexedCorpus, query: str, *, limit: int = 10,
           scorer: str = "bm25") -> SearchOutcome:
    """Retrieval without citation assembly. For exploration and evaluation."""
    return _search(ic, query, limit=limit, scorer=scorer)


def explain(ic: IndexedCorpus, query: str, *, limit: int = 5) -> dict:
    """Everything the engine knows about why a query returned what it did.

    Exists so that a surprising result can be diagnosed without reading the
    scoring code: candidate count, per-term scores, filters applied, duplicates
    suppressed, and the trust status of every document involved.
    """
    ev = assemble(ic, query, limit=limit)
    out = {
        "query": query,
        "abstained": ev.abstained,
        "reason": ev.reason,
        "detail": ev.detail,
        "coverage": ev.coverage,
        "results": [],
        "rejected": ev.rejected,
    }
    for c in ev.citations:
        meta = ic.docs.get(c.doc_id)
        out["results"].append({
            "rank": c.rank,
            "chunk_id": c.chunk_id,
            "doc_id": c.doc_id,
            "path": c.path,
            "score": round(c.score, 4),
            "term_scores": c.explanation.get("term_scores", {}),
            "char_range": [c.char_start, c.char_end],
            "byte_range": [c.byte_start, c.byte_end],
            "trust": meta.trust if meta else "",
            "licence": c.licence["licence_id"],
            "domain": meta.domain if meta else "",
            "language": meta.language if meta else "",
        })
    return out


__all__ = ["ask", "search", "explain", "Response",
           "load", "IndexedCorpus", "EvidenceSet", "AssembledContext",
           "capability"]

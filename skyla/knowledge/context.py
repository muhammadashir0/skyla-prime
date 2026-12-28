"""Bounded context assembly.

Turns an `EvidenceSet` into a prompt-ready block that fits a token budget, while
keeping original text separate from anything generated.

The two rules that shape the design:

1. **Never exceed the budget.** Not "usually fits", not "fits for the test
   corpus". A context builder that overshoots truncates the model's own prompt
   in a way no caller can see. `assemble_context` therefore measures the exact
   serialized string, including every delimiter and label, and stops before the
   limit -- it does not estimate from word counts.

2. **Summaries are never mixed into evidence.** A generated summary goes in its
   own field with `derived: true` and links back to the citation ids it came
   from. If a summary and a quote are adjacent in the same text block, nothing
   downstream can tell which is which, and a fabricated summary becomes
   indistinguishable from a verified quotation.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import text as text_mod
from .evidence.assemble import EvidenceSet
from .evidence.citation import Citation

# Budget is expressed in *tokens of the SKYLA tokenizer* when one is supplied,
# and in characters otherwise. Characters are a poor proxy -- English averages
# ~4 chars/token, Thai and CJK ~1-2 -- so the caller is expected to pass a real
# tokenizer for the model being fed.
DEFAULT_CHAR_BUDGET = 8000


@dataclass
class ContextBlock:
    """One piece of assembled context, either quoted or derived."""
    citation_rank: int
    chunk_id: str
    text: str
    derived: bool = False
    supports: list[int] = field(default_factory=list)   # for derived blocks only

    def render(self) -> str:
        if self.derived:
            return (f"[DERIVED SUMMARY — not a source quotation] "
                    f"{self.text}")
        return f"[{self.citation_rank}] {self.text}"


@dataclass
class AssembledContext:
    blocks: list[ContextBlock]
    text: str
    n_citations: int
    n_dropped: int
    chars: int
    tokens: int | None
    truncated: bool
    budget: int
    diversity: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "text": self.text,
            "blocks": [{"citation_rank": b.citation_rank,
                        "chunk_id": b.chunk_id,
                        "derived": b.derived,
                        "supports": b.supports,
                        "chars": len(b.text)} for b in self.blocks],
            "n_citations": self.n_citations,
            "n_dropped": self.n_dropped,
            "chars": self.chars,
            "tokens": self.tokens,
            "truncated": self.truncated,
            "budget": self.budget,
            "diversity": self.diversity,
        }


def _count_tokens(text: str, tokenizer=None) -> int | None:
    if tokenizer is None:
        return None
    return len(tokenizer.encode(text))


def _marginal_terms(cit: Citation, covered: set[str]) -> int:
    """How many terms this citation adds that no earlier citation had."""
    return len(set(text_mod.terms(cit.text)) - covered)


def assemble_context(ev: EvidenceSet, *, char_budget: int = DEFAULT_CHAR_BUDGET,
                     token_budget: int | None = None,
                     tokenizer=None,
                     max_citations: int = 8,
                     per_citation_chars: int = 1200,
                     prefer_diversity: bool = True) -> AssembledContext:
    """Build a bounded context from verified evidence.

    Selection order when `prefer_diversity`:
      1. the single best-scoring citation,
      2. then repeatedly the citation adding the most *new* terms per character,
    which stops four chapters of one textbook from filling the budget. Ties
    break on rank so the result is deterministic.

    When `prefer_diversity` is False the order is plain rank order, which is
    what a reader comparing the two modes in the evaluation is looking at.

    Each citation is truncated to `per_citation_chars` at a *word* boundary with
    an explicit marker, so a quote is either whole or visibly cut. A silent
    mid-word truncation is the kind of thing a reader cannot detect and a
    citation verifier would still pass, which is why it is marked in the text.
    """
    # An abstention must produce NO context, not merely a citation-less answer.
    #
    # The first version of this function only checked `ev.citations`, so an
    # abstention that had retrieved passages (KEY_TERM_UNKNOWN on a partial
    # match, LOW_COVERAGE) still built a prompt containing them. A caller that
    # assembled context and ignored `ev.abstained` would then feed the model
    # exactly the passages the engine had just decided were not an answer, and
    # nothing downstream would show that a decision had been made.
    #
    # Abstaining at this layer makes the decision impossible to skip.
    if ev.abstained or not ev.citations:
        return AssembledContext([], "", 0, 0, 0, 0 if tokenizer else None,
                                False, char_budget,
                                {"unique_documents": 0, "unique_sources": 0,
                                 "abstained": ev.abstained,
                                 "reason": ev.reason})

    cands = list(ev.citations)[:max_citations]

    def clamp(c: Citation) -> str:
        if len(c.text) <= per_citation_chars:
            return c.text
        cut = c.text[:per_citation_chars]
        # Cut at a word boundary, not mid-token.
        sp = cut.rfind(" ")
        if sp > per_citation_chars * 0.6:
            cut = cut[:sp]
        return cut + " […truncated; full text at the cited range]"

    if prefer_diversity:
        chosen = [cands[0]]
        covered = set(text_mod.terms(cands[0].text))
        pool = cands[1:]
        while pool:
            best = None
            best_score = -1.0
            for c in pool:
                new = _marginal_terms(c, covered)
                score = new / max(1, len(clamp(c)))
                if score > best_score:
                    best_score, best = score, c
            if best is None or best_score <= 0:
                break
            chosen.append(best)
            covered |= set(text_mod.terms(best.text))
            pool.remove(best)
        order = chosen + [c for c in pool if c not in chosen]
    else:
        order = cands

    blocks: list[ContextBlock] = []
    used = 0
    dropped = 0
    for c in order:
        body = clamp(c)
        rendered = f"[{c.rank}] {body}"
        sep = "\n\n" if blocks else ""
        cost = len(sep) + len(rendered)
        if token_budget is not None and tokenizer is not None:
            probe = "\n\n".join([b.render() for b in blocks] + [rendered])
            if _count_tokens(probe, tokenizer) > token_budget:
                dropped += 1
                continue
        elif used + cost > char_budget:
            dropped += 1
            continue
        blocks.append(ContextBlock(citation_rank=c.rank, chunk_id=c.chunk_id,
                                   text=body))
        used += cost

    text = "\n\n".join(b.render() for b in blocks)
    tokens = _count_tokens(text, tokenizer) if tokenizer else None
    docs = {b.chunk_id.split("#", 1)[0] for b in blocks}
    sources = {c.source_id for c in ev.citations if c.rank in
               {b.citation_rank for b in blocks}}
    return AssembledContext(
        blocks=blocks, text=text, n_citations=len(blocks), n_dropped=dropped,
        chars=len(text), tokens=tokens, truncated=dropped > 0,
        budget=token_budget if token_budget is not None else char_budget,
        diversity={"unique_documents": len(docs),
                   "unique_sources": len(sources),
                   "citations_available": len(ev.citations)},
    )


def add_summary(ctx: AssembledContext, summary: str,
                supports: list[int]) -> AssembledContext:
    """Attach a derived summary without ever mixing it into evidence.

    `supports` lists citation ranks. A summary that supports nothing is rejected
    -- an unattributable summary is exactly the "generated text presented as
    knowledge" failure this design is built to prevent.
    """
    if not supports:
        raise ValueError("a summary must cite at least one citation rank")
    known = {b.citation_rank for b in ctx.blocks}
    missing = [s for s in supports if s not in known]
    if missing:
        raise ValueError(f"summary cites ranks not in context: {missing}")
    block = ContextBlock(citation_rank=-1, chunk_id="",
                         text=summary, derived=True, supports=sorted(supports))
    ctx.blocks.append(block)
    ctx.text = "\n\n".join(b.render() for b in ctx.blocks)
    ctx.chars = len(ctx.text)
    return ctx

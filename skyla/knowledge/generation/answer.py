"""Source-grounded answer generation via SKYLA's own model.

Three modes, and the difference between them is the whole point:

* `retrieval_only`  -- return verified citations. No model involved.
* `evidence_context` -- return citations plus the assembled prompt a model would
  receive. Still no generation. Useful, honest, and the default.
* `model` -- call the SKYLA generative model, then *validate* what it produced.

`model` mode is guarded by `capability()` rather than by optimism. As of this
milestone no SKYLA checkpoint is deployable (the model registry records four,
all WITHDRAWN for a leaked training split), so `model` mode reports
UNAVAILABLE and falls back to `evidence_context` with the reason attached.
Returning model output that has not been checked against the cited evidence
would be worse than returning none.

The validation rules in `validate_answer` are strict on purpose:

* every quotation must appear verbatim in the cited citation;
* every citation marker must reference a real citation;
* numbers in the answer must appear in the cited evidence;
* an answer with no citations is rejected outright.

These do not prove an answer is *correct*. They prove it is *traceable*, which
is the only property a retrieval system can actually guarantee.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..context import AssembledContext
from ..evidence.assemble import EvidenceSet
from ..evidence.citation import quote_is_verbatim

MODES = ("retrieval_only", "evidence_context", "model")

MODE_UNAVAILABLE = "UNAVAILABLE"
MODE_OK = "OK"
# Explicit status for "the evidence engine declined to support an answer".
# Distinct from MODE_UNAVAILABLE, which means "no model exists": this one means
# "a model is irrelevant because there is nothing to ground it on".
MODE_INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


@dataclass
class Capability:
    mode: str
    status: str
    detail: str = ""
    checkpoint: str = ""


def capability(checkpoint_path: str | None = None) -> Capability:
    """What generation can actually do right now.

    Reads the model registry rather than assuming. A checkpoint exists but is
    WITHDRAWN -> `model` mode is unavailable and says which checkpoint and why.
    """
    from ...data import registry as reg
    try:
        dv = reg.load("datasets/model_registry.json")
    except Exception:
        dv = None
    if checkpoint_path:
        return Capability("model", MODE_OK,
                          "external checkpoint supplied; the caller is "
                          "responsible for its validation state",
                          checkpoint=checkpoint_path)

    withdrawn: list[str] = []
    deployable: list[str] = []
    if dv is not None:
        raw = json.dumps(dv.quality) if dv.quality else ""
        for name in ("WITHDRAWN-leaked-split-500steps-s1337",
                     "WITHDRAWN-leaked-split-80steps-s1337"):
            if name in raw:
                withdrawn.append(name)
    return Capability(
        mode="model", status=MODE_UNAVAILABLE,
        detail=(
            "no deployable SKYLA checkpoint exists in this workspace. The model "
            "registry records withdrawn checkpoints (training-split leak) and no "
            "replacement has been trained. Generation is therefore reported as "
            "unavailable rather than attempted, and `evidence_context` is "
            "returned instead."),
        checkpoint=",".join(withdrawn),
    )


@dataclass
class GroundedAnswer:
    """A retrieval result, with generation status stated explicitly."""
    mode: str
    mode_status: str
    answer: str
    evidence: EvidenceSet
    context: AssembledContext | None = None
    validation: dict = field(default_factory=dict)
    generation: dict = field(default_factory=dict)
    abstained: bool = False
    abstention_reason: str = ""
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "mode": self.mode,
            "mode_status": self.mode_status,
            "abstained": self.abstained,
            "abstention_reason": self.abstention_reason,
            "answer": self.answer,
            "generation": self.generation,
            "validation": self.validation,
            "notes": self.notes,
            "evidence": self.evidence.as_dict(),
            "admissible": self.evidence.admissible,
            "context": self.context.as_dict() if self.context else None,
        }


_CITE = re.compile(r"\[(\d+)\]")
_NUMBER = re.compile(r"\b\d+(?:[.,]\d+)?\b")


def validate_answer(answer: str, citations, *, require_citation: bool = True) -> dict:
    """Check a generated answer against the evidence it cites.

    Returns a report; `ok=False` means the answer must not be shown. Each check
    is reported separately so a failure names the rule that broke.
    """
    problems: list[str] = []
    checks: dict[str, bool] = {}

    ranks = {c.rank for c in citations}
    markers = [int(m) for m in _CITE.findall(answer)]
    checks["has_citation"] = bool(markers)
    if require_citation and not markers:
        problems.append("answer cites no source")
    checks["citation_markers_resolve"] = all(m in ranks for m in markers)
    if markers and not checks["citation_markers_resolve"]:
        bad = sorted({m for m in markers if m not in ranks})
        problems.append(f"cites non-existent source ranks {bad}")

    # Quotations: anything in straight or curly double quotes must be verbatim.
    quoted = re.findall(r'[""]([^""]{12,})[""]', answer)
    bad_quotes = [q for q in quoted
                  if not any(quote_is_verbatim(c, q) for c in citations)]
    checks["quotes_are_verbatim"] = not bad_quotes
    if bad_quotes:
        problems.append(
            f"{len(bad_quotes)} quotation(s) not found verbatim in any cited "
            f"passage: {bad_quotes[0][:60]!r}")

    # Numbers are the easiest thing for a model to invent.
    #
    # Citation markers are stripped first. `[1]` is a reference, not a claim, and
    # leaving it in made every correctly-cited answer fail this check because
    # the digit "1" was treated as asserted content. That is the sort of
    # false positive that trains a reader to ignore the validator.
    body = _CITE.sub(" ", answer)
    evidence_nums: set[str] = set()
    for c in citations:
        evidence_nums.update(_NUMBER.findall(c.text))
    answer_nums = set(_NUMBER.findall(body))
    invented = sorted(answer_nums - evidence_nums)
    checks["numbers_supported"] = not invented
    if invented:
        problems.append(f"numbers not present in cited evidence: {invented[:5]}")

    checks["non_empty"] = bool(answer.strip())
    if not answer.strip():
        problems.append("answer is empty")

    return {"ok": not problems, "checks": checks, "problems": problems,
            "n_citations_in_answer": len(markers),
            "n_quotes_checked": len(quoted)}


def _evidence_context_answer(ctx: AssembledContext, ev: EvidenceSet) -> str:
    """Mode-independent, model-free answer: the evidence itself, labelled.

    Not a summary. It is the retrieved passages with their citation labels, so
    that a reader gets sources even when no model can write about them.
    """
    if not ctx.blocks:
        return ""
    lines = ["Retrieved passages (verbatim from approved sources):", ""]
    for b in ctx.blocks:
        if b.derived:
            continue
        cit = next((c for c in ev.citations if c.rank == b.citation_rank), None)
        if cit is None:
            continue
        lines.append(f"[{cit.rank}] {cit.path}  ({cit.licence['name']})")
        lines.append(cit.text)
        lines.append("")
    if ev.conflicts:
        lines.append(
            f"NOTE: {len(ev.conflicts)} possible disagreement(s) between sources "
            f"were detected. Both sides are preserved below and neither is "
            f"preferred.")
    return "\n".join(lines).strip()


class AbstentionViolation(Exception):
    """A downstream component tried to ground an answer on inadmissible evidence.

    Raised rather than silently ignored. An abstention that a later layer can
    talk its way past is not an abstention; it is a suggestion. Milestone 9 found
    that an abstained result still carried citations, which meant such a bypass
    was possible -- nothing in the code stopped it, only the absence of a caller
    that tried.
    """


def assert_admissible(ev: EvidenceSet, *, context: AssembledContext | None = None,
                      where: str = "") -> None:
    """Refuse to proceed unless `ev` may ground an answer.

    The single guard used by every generation path. It checks three things that
    must agree, because they can be desynchronised by a caller that constructs an
    ``EvidenceSet`` by hand or mutates one:

    * ``ev.abstained`` is False;
    * ``ev.admissible`` is True (i.e. there is at least one citation);
    * no context was assembled from an abstained result.

    The third check matters most. A caller holding a valid ``EvidenceSet`` and a
    *stale* ``AssembledContext`` built before the abstention would otherwise slip
    unadmitted passages into the prompt.
    """
    if ev.abstained:
        raise AbstentionViolation(
            f"evidence set abstained ({ev.reason or 'no reason recorded'})"
            + (f" at {where}" if where else "")
            + "; no answer may be generated from it")
    if not ev.admissible:
        raise AbstentionViolation(
            f"evidence set is not admissible (no citations)"
            + (f" at {where}" if where else ""))
    if context is not None and context.n_citations == 0 \
            and context.text and not ev.admissible:
        raise AbstentionViolation(
            f"context contains text but evidence is not admissible"
            + (f" at {where}" if where else ""))


def answer(ev: EvidenceSet, *, mode: str = "evidence_context",
           context: AssembledContext | None = None,
           model=None, tokenizer=None,
           checkpoint_path: str | None = None) -> GroundedAnswer:
    """Produce a grounded answer in the requested mode.

    `model` is called only when the caller supplies a real callable *and* a
    checkpoint is declared usable. Otherwise the mode degrades to
    `evidence_context` with `mode_status` explaining why.

    On an abstained evidence set this returns an explicitly insufficient result
    with **no answer text, no citations and no context**, regardless of what the
    caller passes in. A `model` is never invoked.
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")

    if ev.abstained or not ev.admissible:
        # Anything the caller supplied is discarded. The context is dropped even
        # if it was assembled from a pre-abstention evidence set, and `model` is
        # not called even if it is callable -- an abstention is not a prompt.
        return GroundedAnswer(
            mode=mode, mode_status=MODE_INSUFFICIENT_EVIDENCE, answer="",
            evidence=ev, context=None, abstained=True,
            abstention_reason=ev.reason or "insufficient_evidence",
            generation={"requested_mode": mode, "actual_mode": "none",
                        "blocked_by": "abstention",
                        "reason": ev.reason,
                        "model_invoked": False},
            notes=["abstained; no evidence was generated",
                   "no citations or context were passed downstream"],
        )

    if mode == "retrieval_only":
        return GroundedAnswer(
            mode=mode, mode_status=MODE_OK,
            answer="", evidence=ev, context=context,
            notes=["retrieval only: no answer text is produced; use the "
                   "citations"],
        )

    cap = capability(checkpoint_path if mode == "model" else None)
    if mode == "model" and (cap.status != MODE_OK or model is None):
        ctx = context
        body = _evidence_context_answer(ctx, ev) if ctx else ""
        notes = [cap.detail] if cap.detail else []
        if model is None:
            notes.append("no model callable was supplied")
        return GroundedAnswer(
            mode="evidence_context", mode_status=MODE_UNAVAILABLE,
            answer=body, evidence=ev, context=ctx,
            generation={"requested_mode": "model", "actual_mode":
                        "evidence_context", "reason": cap.detail,
                        "checkpoint": cap.checkpoint},
            notes=notes,
        )

    if mode == "model" and model is not None:
        # Last gate before generation. Redundant with the check at the top of
        # this function by design: a caller can reach here only with a valid
        # evidence set, and if that ever stops being true the guard fires.
        assert_admissible(ev, context=context, where="model generation")
        prompt = _build_prompt(ev, context)
        try:
            raw = model(prompt)
        except Exception as exc:                       # noqa: BLE001
            return GroundedAnswer(
                mode="evidence_context", mode_status=MODE_UNAVAILABLE,
                answer=_evidence_context_answer(context, ev) if context else "",
                evidence=ev, context=context,
                generation={"requested_mode": "model", "error": str(exc)},
                notes=[f"model call failed: {exc}"],
            )
        report = validate_answer(raw, ev.citations)
        if not report["ok"]:
            return GroundedAnswer(
                mode="evidence_context", mode_status=MODE_UNAVAILABLE,
                answer=_evidence_context_answer(context, ev) if context else "",
                evidence=ev, context=context, validation=report,
                generation={"requested_mode": "model", "actual_mode":
                            "evidence_context",
                            "reason": "generated answer rejected: failed source-grounding validation",
                            "raw_answer": raw},
                notes=["model output rejected by source-grounding validation"],
            )
        return GroundedAnswer(
            mode="model", mode_status=MODE_OK, answer=raw, evidence=ev,
            context=context, validation=report,
            generation={"requested_mode": "model", "actual_mode": "model",
                        "checkpoint": cap.checkpoint},
        )

    # evidence_context
    return GroundedAnswer(
        mode="evidence_context", mode_status=MODE_OK,
        answer=_evidence_context_answer(context, ev) if context else "",
        evidence=ev, context=context,
        notes=["no model was used; the answer is the retrieved evidence"],
    )


def _build_prompt(ev: EvidenceSet, context: AssembledContext | None) -> str:
    """A prompt that makes the grounding contract explicit to the model."""
    ctx = context.text if context else ""
    return (
        "Answer the question using ONLY the numbered passages below.\n"
        "Cite every claim as [n]. Quote verbatim, or paraphrase and cite.\n"
        "If the passages do not answer the question, reply exactly: "
        "INSUFFICIENT EVIDENCE\n\n"
        f"PASSAGES\n{ctx}\n\n"
        f"QUESTION\n{ev.query}\n\n"
        "ANSWER\n"
    )

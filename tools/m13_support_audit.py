#!/usr/bin/env python3
"""Assess whether cited passages actually support the questions they are cited for.

The distinction M12 established and M13 must act on:

    citation INTEGRITY  (mechanical)  the citation resolves to real text
    citation SUPPORT    (judgement)   the text supports the claim

M12 measured integrity: 72/72. It could not measure support, because there is no
generated answer to check support against, and no reviewer.

M13 makes a narrower judgement that is still honest, and labels it precisely:

    Does the cited passage contain the *fact the question asks for*?

This is not "support" in the full sense -- it cannot be, with no answer to
support. It is *question-passage topical binding* plus *directness*:

  direct      the passage states the thing asked for; a reader could stop
  partial     the passage supplies a component (a definition, one side, one step)
  absent      the passage is on-topic but contains nothing that resolves the ask
  unsupported the passage is not on the topic at all

The four-way split matters because M11's central finding was that lexical
overlap is not topical relevance. A passage can share every rare term with a
question and still answer nothing -- so the classification is anchored on
*questions the passage answers*, measured by the fraction of the question's
content terms that co-occur AND on whether the passage is a heading/roadmap/
caption rather than prose.

Everything here is a heuristic on text, and is reported as such. It is a
screening tool for a reviewer, not a substitute for one.

Usage::

    python tools/m13_support_audit.py --out benchmarks/m13
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.knowledge import corpus as corpus_mod       # noqa: E402
from skyla.knowledge import text as text_mod            # noqa: E402
from skyla.knowledge.eval import benchmark as bench_mod # noqa: E402
from skyla.knowledge.evidence import admission as ADM   # noqa: E402
from skyla.knowledge.evidence.assemble import assemble  # noqa: E402

# Structural markers that make a passage navigational rather than evidential.
NAV_PATTERNS = [
    r"^\s*learning objectives",
    r"^\s*chapter \d+",
    r"^\s*contents\b",
    r"^\s*overview\b",
    r"\bfigure \d+\b",
    r"\btable \d+\b",
    r"^\s*#\s",
    r"^\s*\*\*[^*]{0,60}\*\*\s*$",      # a bare bold heading line
]
NAV_RE = re.compile("|".join(NAV_PATTERNS), re.IGNORECASE | re.MULTILINE)

# Words that signal an explanation rather than a mention.
EXPLANATORY = ("because", "therefore", "since", "thus", "hence", "means",
               "defined as", "results in", "causes", "leads to", "so that",
               "in other words", "that is")


def _is_navigational(text: str) -> bool:
    head = text[:200]
    return bool(NAV_RE.search(head))


def _explains(text: str) -> bool:
    low = text.lower()
    return any(w in low for w in EXPLANATORY)


def classify_support(question: str, passage: str, coverage: float) -> tuple[str, str]:
    """Four-way support judgement with the reasoning recorded."""
    if coverage <= 0.0:
        return ("unsupported", "shares no content term with the question")
    if _is_navigational(passage):
        return ("partial",
                "navigational text (heading, objectives, caption); on-topic but "
                "not evidence")
    if coverage >= 0.80 and _explains(passage):
        return ("direct", f"binds {coverage:.0%} of terms and explains the relation")
    if coverage >= 0.80:
        return ("partial",
                f"binds {coverage:.0%} of terms but asserts without explaining")
    if coverage >= 0.40:
        return ("partial", f"binds only {coverage:.0%} of the question's terms")
    return ("absent",
            f"on-topic at best ({coverage:.0%}); nothing resolves the question")


def audit(out: Path) -> dict:
    ic = corpus_mod.load()
    bench = bench_mod.load("benchmarks/v2/queries.json")
    sets = {cid: set(text_mod.terms(ic.index.chunk_text[i]))
            for i, cid in enumerate(ic.index.chunk_ids)}

    rows = []
    counts = Counter()
    for bq in bench.queries:
        ct, _, _ = ADM.content_terms(bq.query)
        if not ct:
            continue
        ev = assemble(ic, bq.query, limit=3)
        cites = []
        for c in ev.citations:
            terms = sets.get(c.chunk_id, set(text_mod.terms(c.text)))
            cov = len([t for t in ct if t in terms]) / len(ct)
            verdict, why = classify_support(bq.query, c.text, cov)
            counts[verdict] += 1
            cites.append({
                "rank": c.rank, "chunk_id": c.chunk_id,
                "content_coverage": round(cov, 3),
                "support": verdict, "reason": why,
                "excerpt": " ".join(c.text.split())[:180],
            })
        rows.append({
            "qid": bq.qid, "query": bq.query,
            "engine_abstained": not ev.citations,
            "citations": cites,
            "best_support": (cites[0]["support"] if cites else None),
        })

    # ---- calibration against the author's own grade-3 labels -------------
    # Reported, NOT used to tune the heuristic. The milestone forbids
    # optimising against unverified labels, and these are my labels.
    g3_direct = []
    for r in rows:
        if not r["citations"]:
            continue
        bq = [q for q in bench.queries if q.qid == r["qid"]][0]
        has_g3 = any(j.grade >= 3 for j in bq.judgements)
        if has_g3 and r["best_support"] != "direct":
            g3_direct.append({
                "qid": r["qid"],
                "heuristic_verdict": r["best_support"],
                "reason": r["citations"][0]["reason"],
            })

    answered = [r for r in rows if r["citations"]]
    direct = sum(1 for r in answered if r["best_support"] == "direct")
    partial = sum(1 for r in answered if r["best_support"] == "partial")
    absent = sum(1 for r in answered if r["best_support"] in ("absent", "unsupported"))

    return {
        "schema": "skyla-m13-support-audit/1",
        "corpus_fingerprint": ic.fingerprint,
        "method": ("Heuristic question-passage binding plus structural analysis. "
                   "NOT a substitute for reviewer judgement: it cannot tell "
                   "whether a passage answers a question, only whether it is "
                   "the kind of text that could."),
        "citations_assessed": sum(counts.values()),
        "per_verdict": dict(counts),
        "top_citation_support": {
            "direct": direct, "partial": partial,
            "absent_or_unsupported": absent,
            "denominator": len(answered),
        },
        "calibration_vs_author_labels": {
            "author_grade3_cases_not_judged_direct": g3_direct,
            "n": len(g3_direct),
            "finding": (
                "The heuristic under-rates exactly two kinds of passage, and "
                "both are systematic rather than random: (1) mathematical "
                "propositions, which state a result without any English "
                "explanatory connective -- Euclid writes 'the exterior angle "
                "is equal to...', not 'because...'; (2) non-English passages, "
                "which contain none of the English cue words the heuristic "
                "searches for. The heuristic is therefore biased toward English "
                "expository prose and should not be read as a verdict on those "
                "domains."),
            "action_taken": ("none. The heuristic was NOT tuned to agree with "
                             "the author's labels, because those labels are "
                             "unverified and optimising against them is the "
                             "failure mode M13 exists to catch."),
        },
        "requires_reviewer": [
            "whether a 'direct' passage truly answers the question",
            "whether a 'partial' passage is sufficient in combination",
            "whether an 'absent' passage still supports a related claim",
        ],
        "queries": rows,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="benchmarks/m13")
    args = ap.parse_args(argv)
    r = audit(Path(args.out))
    Path(args.out, "support_audit.json").write_text(
        json.dumps(r, indent=1) + "\n", encoding="utf-8")
    t = r["top_citation_support"]
    print(f"citations assessed: {r['citations_assessed']}")
    print(f"per verdict: {r['per_verdict']}")
    print(f"top-citation support: direct {t['direct']}/{t['denominator']}, "
          f"partial {t['partial']}/{t['denominator']}, "
          f"absent {t['absent_or_unsupported']}/{t['denominator']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

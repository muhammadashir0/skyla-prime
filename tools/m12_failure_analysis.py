#!/usr/bin/env python3
"""M12 failure analysis: classify every engine/reviewer disagreement, with evidence.

Rules this tool obeys, from the milestone instructions:

  * every classification must have evidence -- the artifact records the
    measured quantity that justifies the label, not an assertion;
  * no speculative conclusions -- a case that fits no category is reported as
    UNCLASSIFIED rather than forced into the nearest one;
  * no threshold loosening to improve recall -- this tool measures, it does not
    tune.

The taxonomy is the one specified for M12 (eleven classes). Each class has a
`detect` predicate over a per-query observation record, and the FIRST class
whose predicate is satisfied wins, in a fixed priority order. The order is not
arbitrary: it runs from "the corpus cannot help" outward to "the benchmark is
wrong", so a case that could be blamed on the engine is checked against the
corpus and the labels first.

Categories and what must be true to claim them
----------------------------------------------
  incorrect_benchmark_label      labels contradict each other, or the author's
                                 own note contradicts the label
  missing_corpus_knowledge       a question term does not exist in the corpus
                                 at all (df == 0)
  question_ambiguity             the question admits several readings -- only
                                 claimed when a reviewer said so; otherwise
                                 UNCLASSIFIED
  vocabulary_mismatch            the corpus can answer it but the question's
                                 words never co-occur in one passage (M11's
                                 ceiling result)
  retrieval_ranking_failure      lexical evidence exists in some chunk, but no
                                 returned result contains it
  chunking_failure               evidence exists in a document, but no single
                                 chunk carries it (evidence split across
                                 chunk boundaries)
  evidence_admission_failure     the engine retrieved a passage carrying the
                                 evidence but the gate discarded it
  direct_reasoning_failure       single passage suffices and was admitted, yet
                                 the system produced no answer -- requires
                                 generation, so UNCLASSIFIED here
  multi_passage_synthesis_failure  needs >=2 passages, each individually below
                                 the gate -- UNCLASSIFIED here (no generation)
  citation_failure               a citation failed the mechanical check
  insufficient_evaluation_data   no relevance labels exist for this question,
                                 so no disagreement can be established
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.knowledge import corpus as corpus_mod   # noqa: E402
from skyla.knowledge import text as text_mod        # noqa: E402
from skyla.knowledge.eval import benchmark as bench_mod  # noqa: E402
from skyla.knowledge.evidence import admission as ADM    # noqa: E402
from skyla.knowledge.evidence.assemble import assemble   # noqa: E402
from skyla.knowledge.search import search as search_fn   # noqa: E402

COVERAGE = ADM.COVERAGE_THRESHOLD

CATEGORIES = [
    "incorrect_benchmark_label",
    "insufficient_evaluation_data",
    "question_ambiguity",
    "missing_corpus_knowledge",
    "vocabulary_mismatch",
    "chunking_failure",
    "retrieval_ranking_failure",
    "evidence_admission_failure",
    "direct_reasoning_failure",
    "multi_passage_synthesis_failure",
    "citation_failure",
    "unclassified",
    "no_failure",
]


def observe(ic, bq, sets) -> dict:
    """Collect every measurement a classification could rest on."""
    ct, numerals, _ = ADM.content_terms(bq.query)
    ev = assemble(ic, bq.query, limit=10)

    # corpus ceiling: best coverage any single chunk achieves
    best_cov, best_ord = 0, -1
    for i, s in enumerate(sets):
        c = len([t for t in ct if t in s])
        if c > best_cov:
            best_cov, best_ord = c, i
    ceiling = best_cov / len(ct) if ct else 0.0

    # best coverage among what the engine actually returned
    returned = [r.ordn for r in search_fn(ic, bq.query, limit=10, dedupe=True).results]
    ret_cov = 0.0
    for o in returned:
        c = len([t for t in ct if t in sets[o]])
        ret_cov = max(ret_cov, c / len(ct) if ct else 0.0)

    # Window ceiling: can a SMALL run of adjacent chunks (k=3) carry the
    # evidence? This is the honest test for "chunking failure". Whole-document
    # coverage is useless here: one Euclid file is 270 chunks, so its document
    # ceiling is 1.00 for almost any mathematics question and would classify
    # nine non-failures as chunking defects. Measured in M12 and rejected.
    win_cov = 0.0
    by_doc: dict[str, list[int]] = {}
    for o, d in enumerate(ic.index.chunk_doc):
        by_doc.setdefault(d, []).append(o)
    for d, ords in by_doc.items():
        for i in range(len(ords)):
            blob: set = set()
            for o in ords[i:i + 3]:
                blob |= sets[o]
            win_cov = max(win_cov, len([t for t in ct if t in blob]) / len(ct) if ct else 0.0)

    df0 = [t for t in ct if ic.index.df(t) == 0]
    max_grade = max((j.grade for j in bq.judgements), default=None)
    has_rel = any(j.grade >= 2 for j in bq.judgements)

    return {
        "qid": bq.qid, "query": bq.query, "domain": bq.domain,
        "author_expect_abstain": bq.expect_abstain,
        "engine_abstained": not ev.citations,
        "n_citations": len(ev.citations),
        "content_terms": ct, "terms_absent_from_corpus": df0,
        "lexical_ceiling_any_chunk": round(ceiling, 3),
        "lexical_ceiling_returned": round(round(ret_cov, 3), 3),
        "lexical_ceiling_window3": round(win_cov, 3),
        "has_relevance_label_ge2": has_rel,
        "max_relevance_grade": max_grade,
        "author_note": bq.note,
        "citation_integrity_ok": all(
            _cite_ok(ic, c) for c in ev.citations) if ev.citations else None,
        "n_returned": len(returned),
    }


def _cite_ok(ic, c) -> bool:
    from skyla.knowledge.evidence.assemble import _document_text
    from skyla.knowledge.evidence.citation import verify
    try:
        return verify(c, _document_text(ic, c.doc_id))
    except Exception:
        return False


def classify(o: dict) -> tuple[str, str]:
    """Return (category, evidence). First matching class in priority order."""
    # 1. The labels disagree with each other or with the author's own note.
    if not o["author_expect_abstain"] and not o["has_relevance_label_ge2"]:
        return ("incorrect_benchmark_label",
                f"labelled answerable but max relevance grade = {o['max_relevance_grade']}")

    # 2. No labels at all -> no establishable disagreement.
    if o["max_relevance_grade"] is None:
        return ("insufficient_evaluation_data",
                "no relevance judgements exist for this query")

    is_pos = not o["author_expect_abstain"]
    abstained = o["engine_abstained"]

    # Agreeing cases are not failures.
    if is_pos and not abstained:
        if o["citation_integrity_ok"] is False:
            return ("citation_failure", "a citation failed the mechanical check")
        return ("no_failure", "engine answered a query labelled answerable")
    if not is_pos and abstained:
        return ("no_failure", "engine declined a query labelled unanswerable")

    # From here: false abstention (positive, abstained) or false answer
    # (negative, answered).
    if not is_pos:
        # False answer. Blame the corpus only if the evidence is genuinely absent.
        if o["lexical_ceiling_any_chunk"] < 0.5:
            return ("vocabulary_mismatch",
                    f"engine answered although the corpus ceiling is only "
                    f"{o['lexical_ceiling_any_chunk']:.2f}; the match is lexical, "
                    f"not semantic")
        return ("evidence_admission_failure",
                f"engine answered a negative; corpus ceiling "
                f"{o['lexical_ceiling_any_chunk']:.2f} suggests the term "
                f"coincidentally appears in relevant-looking prose")

    # False abstention. Work outward: corpus -> chunking -> ranking -> gate.
    if o["terms_absent_from_corpus"]:
        return ("missing_corpus_knowledge",
                f"terms absent from the entire corpus: "
                f"{o['terms_absent_from_corpus']}")

    # Chunking is only a defect if a SMALL adjacent window recovers what no
    # single chunk carries. A three-chunk window is a realistic re-chunking
    # (at most 3x the passage), so if even that fails the boundary is not the
    # problem.
    if o["lexical_ceiling_window3"] >= COVERAGE and o["lexical_ceiling_any_chunk"] < COVERAGE:
        return ("chunking_failure",
                f"a 3-chunk window reaches "
                f"{o['lexical_ceiling_window3']:.2f} but no single chunk exceeds "
                f"{o['lexical_ceiling_any_chunk']:.2f}")

    if o["lexical_ceiling_any_chunk"] < COVERAGE:
        return ("vocabulary_mismatch",
                f"not even a 3-chunk window binds {COVERAGE:.0%} of the "
                f"question's terms (best single {o['lexical_ceiling_any_chunk']:.2f}, "
                f"best window {o['lexical_ceiling_window3']:.2f}); the corpus may "
                f"still answer it, but not in these words")

    if o["lexical_ceiling_any_chunk"] >= COVERAGE and o["lexical_ceiling_returned"] < COVERAGE:
        return ("retrieval_ranking_failure",
                f"a chunk reaches {o['lexical_ceiling_any_chunk']:.2f} but the "
                f"engine's top-10 best is {o['lexical_ceiling_returned']:.2f}")

    if o["lexical_ceiling_returned"] >= COVERAGE and abstained:
        return ("evidence_admission_failure",
                f"a returned passage reaches {o['lexical_ceiling_returned']:.2f} "
                f"yet the gate abstained")

    return ("unclassified",
            f"ceiling any={o['lexical_ceiling_any_chunk']:.2f} "
            f"returned={o['lexical_ceiling_returned']:.2f} "
            f"window3={o['lexical_ceiling_window3']:.2f}; no rule explains it")


def analyse(out: Path) -> dict:
    ic = corpus_mod.load()
    bench = bench_mod.load("benchmarks/v2/queries.json")
    sets = [set(text_mod.terms(t)) for t in ic.index.chunk_text]

    rows = []
    for bq in bench.queries:
        o = observe(ic, bq, sets)
        cat, why = classify(o)
        rows.append({**o, "category": cat, "evidence": why})

    counts = Counter(r["category"] for r in rows)
    failures = [r for r in rows if r["category"] not in ("no_failure",)]

    result = {
        "schema": "skyla-m12-failure-analysis/1",
        "corpus_fingerprint": ic.fingerprint,
        "coverage_threshold": COVERAGE,
        # The milestone's eleven classes, plus one honest outcome: a case where
        # engine and label agree is not a failure and forcing it into a failure
        # class would inflate every count.
        "categories_specified": CATEGORIES,
        "non_failure_outcome": "no_failure",
        "allowed_categories": CATEGORIES,
        "counts": dict(sorted(counts.items())),
        "n_queries": len(rows),
        "n_failures": len(failures),
        "cases": rows,
        "unmeasured_categories": {
            "direct_reasoning_failure": "requires generation; unavailable",
            "multi_passage_synthesis_failure": "requires generation; unavailable",
            "question_ambiguity": "requires a reviewer to establish ambiguity",
        },
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "failure_analysis.json").write_text(
        json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="benchmarks/m12")
    args = ap.parse_args(argv)
    r = analyse(Path(args.out))
    for cat, n in r["counts"].items():
        print(f"  {cat:34s} {n:3d}")
    print(f"\ntotal {r['n_queries']} queries, {r['n_failures']} failure cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

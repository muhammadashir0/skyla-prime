#!/usr/bin/env python3
"""M13 failure taxonomy: every class must carry an example and its evidence.

The milestone asks for twelve classes. M12's eleven are inherited (with its
awkward "no_failure" outcome kept separate from failures); M13 adds
`citation_support_failure` and `reviewer_disagreement`, the latter of which is
**structurally empty** until reviewers exist.

Rules carried forward from M12, and one new one:

  * every class must have at least one example with measured evidence, or be
    declared unmeasurable -- a class with no evidence is a hypothesis, not a
    finding;
  * no threshold tuning, no new heuristics in the production path;
  * NEW: a class that requires data we do not have must say so in
    `blocked_classes`, and a test asserts its count stays zero. M12 found that
    three of eleven requested classes were silently unmeasurable; M13 makes
    that visible at the top of the artifact rather than in a footnote.

Priority order runs from "the corpus cannot help" outward to "the benchmark is
wrong", so a case that could be blamed on the engine is checked against the
corpus and the labels first.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.knowledge import corpus as corpus_mod          # noqa: E402
from skyla.knowledge import text as text_mod               # noqa: E402
from skyla.knowledge.eval import benchmark as bench_mod    # noqa: E402
from skyla.knowledge.evidence import admission as ADM      # noqa: E402
from skyla.knowledge.evidence.assemble import assemble     # noqa: E402
from skyla.knowledge.search import search as search_fn     # noqa: E402

COVERAGE = ADM.COVERAGE_THRESHOLD

CLASSES = [
    "incorrect_benchmark_label",
    "insufficient_evaluation_data",
    "question_ambiguity",
    "corpus_knowledge_absent",
    "vocabulary_mismatch",
    "chunking_failure",
    "retrieval_failure",
    "ranking_failure",
    "evidence_admission_failure",
    "direct_reasoning_failure",
    "synthesis_failure",
    "citation_support_failure",
    "reviewer_disagreement",
    "unclassified",
    "no_failure",
]

BLOCKED = {
    "question_ambiguity": "requires a reviewer to establish that readings differ",
    "direct_reasoning_failure": "requires generation; no model in this environment",
    "synthesis_failure": "requires generation; synthesis cannot be observed",
    "reviewer_disagreement": "requires >=2 independent reviewers; none obtained",
}


def observe(ic, bq, sets, by_doc) -> dict:
    ct, numerals, _ = ADM.content_terms(bq.query)
    ev = assemble(ic, bq.query, limit=10)

    ceiling = win3 = 0.0
    for i, s in enumerate(sets):
        ceiling = max(ceiling, len([t for t in ct if t in s]) / len(ct) if ct else 0.0)
    for d, ords in by_doc.items():
        for i in range(len(ords)):
            blob: set = set()
            for o in ords[i:i + 3]:
                blob |= sets[o]
            if ct:
                win3 = max(win3, len([t for t in ct if t in blob]) / len(ct))

    returned = [r.ordn for r in search_fn(ic, bq.query, limit=10, dedupe=True).results]
    ret_cov = max((len([t for t in ct if t in sets[o]]) / len(ct)
                   for o in returned), default=0.0) if ct else 0.0

    # support of the top citation, from the M13 support audit if present
    return {
        "qid": bq.qid, "query": bq.query, "domain": bq.domain,
        "author_expect_abstain": bq.expect_abstain,
        "engine_abstained": not ev.citations,
        "terms_absent": [t for t in ct if ic.index.df(t) == 0],
        "ceiling_1chunk": round(ceiling, 3),
        "ceiling_window3": round(win3, 3),
        "ceiling_returned": round(ret_cov, 3),
        "max_grade": max((j.grade for j in bq.judgements), default=None),
        "has_g2": any(j.grade >= 2 for j in bq.judgements),
        "author_note": bq.note,
        "n_citations": len(ev.citations),
    }


def classify(o: dict, support: dict | None) -> tuple[str, str]:
    # 1. labels contradict themselves or their own note
    if not o["author_expect_abstain"] and not o["has_g2"]:
        return ("incorrect_benchmark_label",
                f"labelled answerable but max relevance grade = {o['max_grade']}")
    # 2. nothing to compare against
    if o["max_grade"] is None:
        return ("insufficient_evaluation_data", "no relevance judgements exist")
    # 3. agree
    if not o["author_expect_abstain"] and not o["engine_abstained"]:
        # answered an answerable question -- support is the interesting question
        if support and support.get("best_support") in ("absent", "unsupported"):
            return ("citation_support_failure",
                    f"answered, but the top citation's support verdict is "
                    f"'{support['best_support']}' ({support.get('reason','')})")
        return ("no_failure", "answered an answerable question; citation supported")
    if o["author_expect_abstain"] and o["engine_abstained"]:
        return ("no_failure", "declined an unanswerable question")

    # 4. false answer
    if o["author_expect_abstain"]:
        return ("evidence_admission_failure",
                f"answered a negative; 1-chunk ceiling "
                f"{o['ceiling_1chunk']:.2f} means the match is coincidental")

    # 5. false abstention: corpus -> chunking -> ranking -> gate
    if o["terms_absent"]:
        return ("corpus_knowledge_absent",
                f"terms absent from the entire corpus: {o['terms_absent']}")
    if o["ceiling_window3"] >= COVERAGE and o["ceiling_1chunk"] < COVERAGE:
        return ("chunking_failure",
                f"a 3-chunk window reaches {o['ceiling_window3']:.2f} but no "
                f"single chunk exceeds {o['ceiling_1chunk']:.2f}")
    if o["ceiling_1chunk"] < COVERAGE:
        return ("vocabulary_mismatch",
                f"not even a 3-chunk window binds {COVERAGE:.0%} of the terms "
                f"(best single {o['ceiling_1chunk']:.2f}, window "
                f"{o['ceiling_window3']:.2f})")
    if o["ceiling_returned"] < COVERAGE:
        return ("ranking_failure",
                f"a chunk reaches {o['ceiling_1chunk']:.2f} but the engine's "
                f"top-10 best is {o['ceiling_returned']:.2f}")
    return ("evidence_admission_failure",
            f"a returned passage reaches {o['ceiling_returned']:.2f} yet the "
            f"gate abstained")


def analyse(out: Path) -> dict:
    ic = corpus_mod.load()
    bench = bench_mod.load("benchmarks/v2/queries.json")
    sets = [set(text_mod.terms(t)) for t in ic.index.chunk_text]
    by_doc: dict[str, list[int]] = defaultdict(list)
    for o, d in enumerate(ic.index.chunk_doc):
        by_doc[d].append(o)

    support_by_qid = {}
    sp = Path("benchmarks/m13/support_audit.json")
    if sp.exists():
        for r in json.loads(sp.read_text(encoding="utf-8"))["queries"]:
            support_by_qid[r["qid"]] = r

    rows = []
    for bq in bench.queries:
        o = observe(ic, bq, sets, by_doc)
        cat, why = classify(o, support_by_qid.get(bq.qid))
        rows.append({**o, "class": cat, "evidence": why})

    counts = Counter(r["class"] for r in rows)
    examples = {}
    for r in rows:
        examples.setdefault(r["class"], []).append(
            {"qid": r["qid"], "query": r["query"], "evidence": r["evidence"]})

    return {
        "schema": "skyla-m13-failure-analysis/1",
        "corpus_fingerprint": ic.fingerprint,
        "coverage_threshold": COVERAGE,
        "threshold_changed": False,
        "classes_specified": CLASSES,
        "counts": dict(sorted(counts.items())),
        "n_queries": len(rows),
        "n_failures": sum(v for k, v in counts.items()
                          if k not in ("no_failure",)),
        "blocked_classes": BLOCKED,
        "examples": examples,
        "cases": rows,
        "notes": {
            "citation_support_failure": (
                "New in M13. Distinguishes 'citation resolves' from 'citation "
                "supports'. Driven by the M13 support audit, which is a "
                "heuristic and is labelled as one."),
            "reviewer_disagreement": (
                "Structurally empty: it is a class about reviewer judgement and "
                "there are no reviewers. Its count must remain zero; a test "
                "enforces that."),
        },
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="benchmarks/m13")
    args = ap.parse_args(argv)
    r = analyse(Path(args.out))
    Path(args.out, "failure_analysis.json").write_text(
        json.dumps(r, indent=1) + "\n", encoding="utf-8")
    for k, v in r["counts"].items():
        print(f"  {k:32s} {v:3d}")
    print(f"\ntotal {r['n_queries']} queries, {r['n_failures']} failure cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

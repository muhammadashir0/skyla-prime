#!/usr/bin/env python3
"""M12 frozen baseline evaluation.

Measures the shipped knowledge engine on the frozen v2 set, and keeps the six
properties of M12_METHODOLOGY.md strictly apart:

    A  retrieval relevance   -- machine, against author document-level labels
    B  evidence sufficiency  -- NOT MEASURABLE without a reviewer (proxy only)
    C  answer correctness    -- UNAVAILABLE: no generation in this environment
    D  evidence support      -- machine span/numeral proxy, labelled a proxy
    E  citation integrity    -- machine, exact
    F  answerability         -- NOT MEASURED; author labels reported, not trusted

Nothing here modifies the engine. It imports the production code and reads the
frozen corpus.

The evaluation deliberately does NOT emit a combined score. There is no
"accuracy" in the output, because a single number would average property E
(which any self-consistent index passes) with property F (which the system gets
wrong on 18 of 28 questions).

Usage::

    python tools/m12_baseline_eval.py --out benchmarks/m12
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.knowledge import corpus as corpus_mod      # noqa: E402
from skyla.knowledge.eval import benchmark as bench_mod   # noqa: E402
from skyla.knowledge.evidence.assemble import assemble    # noqa: E402
from skyla.knowledge.search import search as search_fn    # noqa: E402

K_VALUES = (1, 3, 5, 10)


# --------------------------------------------------------------------------
# statistics helpers
# --------------------------------------------------------------------------
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval. Normal approximation is invalid at these n."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)
    return (round((c - m) / d, 4), round((c + m) / d, 4))


def rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"numerator": k, "denominator": n,
            "rate": round(k / n, 4) if n else 0.0,
            "wilson95": [lo, hi]}


# --------------------------------------------------------------------------
# property E: citation integrity (exact)
# --------------------------------------------------------------------------
def verify_citations(ic, ev) -> dict:
    ok = bad = 0
    failures: list[dict] = []
    for c in ev.citations:
        problems = []
        # 1. chunk resolves
        try:
            ordn = ic.index.chunk_ids.index(c.chunk_id)
        except ValueError:
            ordn = None
            problems.append("chunk_id_not_in_index")
        chunk = ic.chunk_by_ord(ordn) if ordn is not None else None
        # 2. span is inside the chunk
        if chunk is not None and not (chunk.start <= c.char_start < c.char_end <= chunk.end):
            problems.append("span_outside_chunk")
        # 3. the cited span, re-read from the dataset, is exactly the cited
        #    text. text_sha256 is the WHOLE-DOCUMENT hash (the engine uses it to
        #    detect a corpus that changed under the index), so comparing it to a
        #    slice was my bug, not a citation failure. Verify both properly.
        from skyla.knowledge.evidence.assemble import _document_text
        from skyla.knowledge.evidence.citation import verify as verify_citation
        doc_text = _document_text(ic, c.doc_id)
        if hashlib.sha256(doc_text.encode("utf-8")).hexdigest() != c.text_sha256:
            problems.append("document_sha256_mismatch")
        if not verify_citation(c, doc_text):
            problems.append("citation_span_does_not_reproduce_text")
        # 4. the quote we render hashes to quote_sha256
        if hashlib.sha256(c.text.encode()).hexdigest() != c.quote_sha256:
            problems.append("quote_sha256_mismatch")
        # 5. the cited chunk belongs to the cited document
        if chunk is not None and ic.index.chunk_doc[ordn] != c.doc_id:
            problems.append("chunk_doc_mismatch")
        if problems:
            bad += 1
            failures.append({"doc_id": c.doc_id, "chunk_id": c.chunk_id,
                             "problems": problems})
        else:
            ok += 1
    return {"citations_checked": ok + bad, "integrity_ok": ok,
            "integrity_failed": bad, "failures": failures[:10]}


# --------------------------------------------------------------------------
# property D: support proxy
# --------------------------------------------------------------------------
def numeral_support(ic, bq, ev) -> str | None:
    """Does the top citation carry a numeral the question asks about?

    This is a PROXY and is named as one. It catches the specific failure where
    a question asks 'how many X' and the cited passage never mentions a
    quantity. It cannot establish that the answer is supported.
    """
    import re
    nums = re.findall(r"\b\d+(?:\.\d+)?\b", bq.query)
    if not nums or not ev.citations:
        return None
    top = ev.citations[0].text
    return "numeral_present" if any(n in top for n in nums) else "numeral_absent"


# --------------------------------------------------------------------------
# main evaluation
# --------------------------------------------------------------------------
def evaluate(out: Path, limit: int = 10) -> dict:
    ic = corpus_mod.load()
    bench = bench_mod.load("benchmarks/v2/queries.json")

    per_query: list[dict] = []
    latencies: list[float] = []
    all_citations_checked = all_ok = all_bad = 0
    citation_failures: list[dict] = []

    for bq in bench.queries:
        t0 = time.perf_counter()
        ev = assemble(ic, bq.query, limit=limit)
        latency = (time.perf_counter() - t0) * 1000
        latencies.append(latency)

        # --- A: retrieval relevance against author's DOCUMENT-level labels ---
        # Reported as doc-level because that is how the labels were written.
        ranked = search_fn(ic, bq.query, limit=limit, dedupe=True).results
        ranked_docs = [r.doc_id for r in ranked]
        graded_docs = {j.doc_id for j in bq.judgements if j.grade >= 2}
        metrics = {}
        if graded_docs:
            for k in K_VALUES:
                hit = any(d in graded_docs for d in ranked_docs[:k])
                metrics[f"recall@{k}"] = 1.0 if hit else 0.0
            rr = 0.0
            for i, d in enumerate(ranked_docs, 1):
                if d in graded_docs:
                    rr = 1.0 / i
                    break
            metrics["mrr"] = rr

        # --- E: citation integrity ---
        civ = verify_citations(ic, ev)
        all_citations_checked += civ["citations_checked"]
        all_ok += civ["integrity_ok"]
        all_bad += civ["integrity_failed"]
        citation_failures.extend(civ["failures"])

        per_query.append({
            "qid": bq.qid,
            "domain": bq.domain,
            "author_expect_abstain": bq.expect_abstain,
            "engine_abstained": not ev.citations,
            "n_citations": len(ev.citations),
            "has_relevance_labels": bool(graded_docs),
            "retrieval_metrics_doc_level": metrics,
            "citation_integrity": civ,
            "support_proxy": numeral_support(ic, bq, ev),
            "latency_ms": round(latency, 2),
        })

    # --- label consistency audit ---------------------------------------
    # A query labelled answerable should carry >=1 grade>=2 relevance label.
    # Two do not. This is recorded rather than silently repaired: the frozen
    # v2 set is a historical artifact and rewriting its labels mid-milestone
    # would make the M8/M9/M10 comparisons meaningless.
    inconsistency = []
    for bq in bench.queries:
        has_rel = any(j.grade >= 2 for j in bq.judgements)
        if not bq.expect_abstain and not has_rel:
            inconsistency.append({
                "qid": bq.qid, "query": bq.query,
                "max_grade": max((j.grade for j in bq.judgements), default=None),
                "author_note": bq.note,
                "assessment": (
                    "author note describes this as having no answerable "
                    "evidence, so the answerable label looks wrong"
                    if "no answerable evidence" in bq.note else
                    "no supporting grade>=2 label exists for an answerable "
                    "query; whether the corpus answers it is unresolved"),
            })

    graded = [q for q in per_query if q["has_relevance_labels"]]
    positives = [q for q in per_query if not q["author_expect_abstain"]]
    negatives = [q for q in per_query if q["author_expect_abstain"]]

    # --- A: aggregate, doc-level, with the correct denominator ------------
    retrieval = {}
    for k in K_VALUES:
        hits = sum(1 for q in graded
                   if q["retrieval_metrics_doc_level"].get(f"recall@{k}", 0) >= 1.0)
        retrieval[f"recall@{k}_doc_level"] = rate(hits, len(graded))
    retrieval["mrr_doc_level"] = round(
        statistics.fmean([q["retrieval_metrics_doc_level"].get("mrr", 0.0)
                          for q in graded]), 4) if graded else 0.0
    retrieval["n_queries_with_labels"] = len(graded)
    retrieval["denominator_note"] = (
        "Author labels are DOCUMENT-level; the engine returns chunks. A chunk "
        "from a labelled document counts as a hit. This is therefore an upper "
        "bound on passage-level recall and must not be reported as such.")

    # --- abstention behaviour (about the ENGINE, not the corpus) ----------
    fa = sum(1 for q in positives if not q["engine_abstained"])     # answered
    fb = sum(1 for q in positives if q["engine_abstained"])         # refused
    ta = sum(1 for q in negatives if q["engine_abstained"])         # refused
    fa_wrong = sum(1 for q in negatives if not q["engine_abstained"])

    # Sensitivity variant: if the two inconsistent queries are treated as
    # negatives, the denominators change. Report both, never one.
    inconsistent_ids = {x["qid"] for x in inconsistency}
    pos_v = [q for q in per_query
             if q["qid"] not in inconsistent_ids and not q["author_expect_abstain"]]
    neg_v = [q for q in per_query
             if q["qid"] in inconsistent_ids or q["author_expect_abstain"]]

    result = {
        "schema": "skyla-m12-baseline-eval/1",
        "corpus_fingerprint": ic.fingerprint,
        "documents": len(ic.docs),
        "chunks": len(ic.index.chunk_text),
        "benchmark": "benchmarks/v2/queries.json",
        "benchmark_digest": _digest("benchmarks/v2/queries.json"),
        "properties": {
            "A_retrieval_relevance": retrieval,
            "B_evidence_sufficiency": {
                "status": "NOT MEASURED",
                "reason": ("Requires a reviewer. Any machine proxy reduces to "
                           "lexical coverage, which M11 falsified as a measure "
                           "of answerability."),
            },
            "C_answer_correctness": {
                "status": "UNAVAILABLE",
                "reason": "No generation model in this environment; no answer exists to grade.",
            },
            "D_evidence_support": {
                "status": "NOT MEASURED",
                "numeral_proxy": _proxy_summary(per_query),
                "reason": (
                    "No machine measure of support is available. The only "
                    "candidate proxy -- does the top citation mention a numeral "
                    "the question asks about -- applies to 0 of 41 queries "
                    "(the single numeral-bearing question, v2-n07, abstains, so "
                    "no citation exists to check). It is reported "
                    "as empty rather than dropped, so the gap stays visible. "
                    "Support requires a reviewer."),
            },
            "E_citation_integrity": {
                "citations_checked": all_citations_checked,
                "ok": all_ok,
                "failed": all_bad,
                "rate": rate(all_ok, all_citations_checked),
                "failures_sample": citation_failures[:5],
                "note": ("Exact and mechanical. Passing this is a necessary "
                         "condition for a usable citation and says nothing "
                         "about whether the passage supports a claim."),
            },
            "F_answerability": {
                "status": "NOT MEASURED INDEPENDENTLY",
                "author_labels_used_but_not_trusted": True,
                "note": ("Author-assigned expect_abstain labels are used to "
                         "compute abstention behaviour and are NOT an "
                         "independent answerability measurement."),
            },
        },
        "abstention_behaviour": {
            "positives_answered": rate(fa, len(positives)),
            "positives_refused_FALSE_ABSTENTION": rate(fb, len(positives)),
            "negatives_refused_TRUE_ABSTENTION": rate(ta, len(negatives)),
            "negatives_answered_FALSE_ANSWER": rate(fa_wrong, len(negatives)),
            "n_positives": len(positives),
            "n_negatives": len(negatives),
        },
        "label_consistency_audit": {
            "inconsistent_answerable_queries": inconsistency,
            "n_inconsistent": len(inconsistency),
            "note": ("Frozen labels preserved unchanged. Both variants of the "
                     "abstention statistics are reported below."),
        },
        "abstention_sensitivity_variant": {
            "description": ("Treats the two inconsistent queries as "
                            "unanswerable. Denominator changes, so this is "
                            "reported separately and not substituted."),
            "positives_refused_FALSE_ABSTENTION": rate(
                sum(1 for q in pos_v if q["engine_abstained"]), len(pos_v)),
            "negatives_refused_TRUE_ABSTENTION": rate(
                sum(1 for q in neg_v if q["engine_abstained"]), len(neg_v)),
            "negatives_answered_FALSE_ANSWER": rate(
                sum(1 for q in neg_v if not q["engine_abstained"]), len(neg_v)),
            "n_positives": len(pos_v), "n_negatives": len(neg_v),
        },
        "performance": {
            "latency_ms_median": round(statistics.median(latencies), 2),
            "latency_ms_p95": round(sorted(latencies)[int(0.95 * len(latencies)) - 1], 2),
            "latency_ms_max": round(max(latencies), 2),
        },
        "per_query": per_query,
        "limitations": [
            "Relevance labels are document-level, author-written, and cover 28 of 41 queries.",
            "No answer correctness is measured; generation is unavailable.",
            "Evidence sufficiency is not measured; it requires a reviewer.",
            "13 negatives is a small denominator: one leak is 7.7 percentage points.",
            "Benchmark authorship is not independent of engine authorship.",
        ],
    }

    # Decision digest: hashes everything EXCEPT timing. Latency is a
    # wall-clock measurement and varies between runs; every decision, count and
    # metric is deterministic. Two runs must produce the same decision digest
    # even though the full file differs in its latency fields.
    decisions = {
        "properties": {k: {kk: vv for kk, vv in v.items() if "latency" not in kk}
                       for k, v in result["properties"].items()},
        "abstention_behaviour": result["abstention_behaviour"],
        "abstention_sensitivity_variant": result["abstention_sensitivity_variant"],
        "label_consistency_audit": result["label_consistency_audit"],
        "per_query": [{k: v for k, v in q.items() if k != "latency_ms"}
                      for q in result["per_query"]],
        "corpus_fingerprint": result["corpus_fingerprint"],
        "benchmark_digest": result["benchmark_digest"],
    }
    result["decision_digest"] = hashlib.sha256(
        json.dumps(decisions, sort_keys=True).encode()).hexdigest()

    out.mkdir(parents=True, exist_ok=True)
    (out / "baseline_evaluation.json").write_text(
        json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def _proxy_summary(per_query) -> dict:
    vals = [q["support_proxy"] for q in per_query if q["support_proxy"]]
    present = sum(1 for v in vals if v == "numeral_present")
    return {"applicable_queries": len(vals), "numeral_present": present,
            "numeral_absent": len(vals) - present}


def _digest(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="benchmarks/m12")
    args = ap.parse_args(argv)
    r = evaluate(Path(args.out))
    p = r["properties"]
    a = p["A_retrieval_relevance"]
    print("A retrieval relevance (doc-level labels):")
    for k in K_VALUES:
        x = a[f"recall@{k}_doc_level"]
        print(f"   recall@{k:<2} = {x['numerator']}/{x['denominator']} "
              f"= {x['rate']:.3f}  CI{x['wilson95']}")
    print(f"   MRR = {a['mrr_doc_level']:.3f}")
    e = p["E_citation_integrity"]
    print(f"E citation integrity: {e['ok']}/{e['citations_checked']}")
    ab = r["abstention_behaviour"]
    print(f"false abstention: {ab['positives_refused_FALSE_ABSTENTION']['numerator']}"
          f"/{ab['n_positives']}   false answer: "
          f"{ab['negatives_answered_FALSE_ANSWER']['numerator']}/{ab['n_negatives']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

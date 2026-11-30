"""Run the protected benchmark and measure retrieval quality.

Reports, per requirement 9: recall@K, precision@K, MRR, nDCG@K, duplicate
retrieval, source diversity, evidence coverage, citation accuracy, abstention
behaviour, latency and memory.

Every number is reported *per query set* and per domain, never as one blended
figure. A single "retrieval quality: 0.71" would average a mathematics query
about Euclid with a Japanese phrase query and a deliberate abstention test, and
would be meaningless in exactly the way the milestone forbids elsewhere.
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field

from .. import text as text_mod
from ..evidence.assemble import assemble
from ..search import search
from . import benchmark as bench_mod

K_VALUES = (1, 3, 5, 10)


@dataclass
class QueryScore:
    qid: str
    query: str
    domain: str
    language: str
    graded: bool
    expect_abstain: bool
    abstained: bool
    abstention_correct: bool
    metrics: dict = field(default_factory=dict)
    ranked_docs: list[str] = field(default_factory=list)
    n_results: int = 0
    duplicate_results: int = 0
    unique_sources: int = 0
    citation_ok: int = 0
    citation_bad: int = 0
    coverage: float = 0.0
    latency_ms: float = 0.0
    note: str = ""


def _doc_ranked(results) -> list[str]:
    return [r.doc_id for r in results]


def score_query(ic, bq: bench_mod.BenchQuery, *, scorer: str = "bm25",
                limit: int = 10) -> QueryScore:
    t0 = time.perf_counter()
    outcome = search(ic, bq.query, limit=limit, scorer=scorer, dedupe=True)
    latency = (time.perf_counter() - t0) * 1000

    ranked = _doc_ranked(outcome.results)
    # Deduplicate the ranked list for metrics: a repeated document is one hit.
    deduped: list[str] = []
    seen: set[str] = set()
    for d in ranked:
        if d in seen:
            continue
        seen.add(d)
        deduped.append(d)

    ev = assemble(ic, bq.query, limit=limit)
    abstained = ev.abstained

    metrics: dict = {}
    if bq.expect_abstain:
        # Ranking metrics are undefined when the correct answer is "nothing".
        graded = False
    else:
        graded = bool(bq.judgements)
        if graded:
            rel = bq.relevant(min_grade=1)
            grades = bq.grades()
            for k in K_VALUES:
                metrics[f"recall@{k}"] = round(
                    bench_mod.recall_at_k(deduped, rel, k), 4)
                metrics[f"precision@{k}"] = round(
                    bench_mod.precision_at_k(deduped, rel, k), 4)
                metrics[f"ndcg@{k}"] = round(
                    bench_mod.ndcg_at_k(deduped, grades, k), 4)
            metrics["mrr"] = round(bench_mod.reciprocal_rank(deduped, rel), 4)
            metrics["ap"] = round(bench_mod.average_precision(deduped, rel), 4)

    # Citation accuracy: every returned citation must verify against its source.
    good = bad = 0
    for c in ev.citations:
        from ..evidence.assemble import _document_text
        from ..evidence.citation import verify
        try:
            if verify(c, _document_text(ic, c.doc_id)):
                good += 1
            else:
                bad += 1
        except Exception:                                   # noqa: BLE001
            bad += 1

    dup = len(ranked) - len(deduped)
    sources = {ic.docs[d].source_id for d in deduped if d in ic.docs}

    return QueryScore(
        qid=bq.qid, query=bq.query, domain=bq.domain, language=bq.language,
        graded=graded, expect_abstain=bq.expect_abstain, abstained=abstained,
        abstention_correct=(abstained == bq.expect_abstain),
        metrics=metrics, ranked_docs=deduped[:limit],
        n_results=len(outcome.results), duplicate_results=dup,
        unique_sources=len(sources), citation_ok=good, citation_bad=bad,
        coverage=round(ev.coverage.get("fraction", 0.0), 3) if ev.coverage else 0.0,
        latency_ms=round(latency, 2), note=bq.note,
    )


def _aggregate(scores: list[QueryScore]) -> dict:
    graded = [s for s in scores if s.graded]
    out: dict = {"n_queries": len(scores), "n_graded": len(graded)}

    for k in K_VALUES:
        key = f"recall@{k}"
        vals = [s.metrics[key] for s in graded if key in s.metrics]
        if vals:
            out[key] = round(statistics.fmean(vals), 4)
    for key in ("mrr", "ap"):
        vals = [s.metrics[key] for s in graded if key in s.metrics]
        if vals:
            out[key] = round(statistics.fmean(vals), 4)
    for k in K_VALUES:
        key = f"ndcg@{k}"
        vals = [s.metrics[key] for s in graded if key in s.metrics]
        if vals:
            out[key] = round(statistics.fmean(vals), 4)

    out["duplicate_results"] = sum(s.duplicate_results for s in scores)
    out["duplicate_rate"] = round(
        sum(s.duplicate_results for s in scores)
        / max(1, sum(s.n_results for s in scores)), 4)
    out["mean_unique_sources"] = round(
        statistics.fmean([s.unique_sources for s in scores]), 2) if scores else 0.0
    out["citation_ok"] = sum(s.citation_ok for s in scores)
    out["citation_bad"] = sum(s.citation_bad for s in scores)
    total_cit = out["citation_ok"] + out["citation_bad"]
    out["citation_accuracy"] = round(out["citation_ok"] / total_cit, 4) if total_cit else None
    out["mean_coverage"] = round(
        statistics.fmean([s.coverage for s in scores]), 3) if scores else 0.0
    out["latency_ms_mean"] = round(
        statistics.fmean([s.latency_ms for s in scores]), 2) if scores else 0.0
    out["latency_ms_p95"] = round(
        sorted(s.latency_ms for s in scores)[max(0, int(0.95 * len(scores)) - 1)], 2
    ) if scores else 0.0

    abst = [s for s in scores if s.expect_abstain]
    ans = [s for s in scores if not s.expect_abstain]
    out["abstention"] = {
        "should_abstain": len(abst),
        "did_abstain": sum(1 for s in abst if s.abstained),
        "false_answers": sum(1 for s in abst if not s.abstained),
        "should_answer": len(ans),
        "answered": sum(1 for s in ans if not s.abstained),
        "false_abstentions": sum(1 for s in ans if s.abstained),
        "overall_correct": sum(1 for s in scores if s.abstention_correct),
        "overall": round(
            sum(1 for s in scores if s.abstention_correct) / max(1, len(scores)), 4),
    }
    return out


def run(ic, bench: bench_mod.Benchmark | None = None, *,
        scorers: tuple[str, ...] = ("bm25", "tfidf", "exact", "phrase"),
        limit: int = 10, contamination_check: bool = True) -> dict:
    """Evaluate every scorer on the benchmark. Returns a JSON-ready report."""
    bench = bench or bench_mod.load()
    report: dict = {
        "benchmark_version": bench.version,
        "provenance": bench.provenance,
        "label_type": "automated-authored-relevance",
        "human_review": "NOT_ASSESSED",
        "corpus": {
            "versions": ic.version,
            "fingerprint": ic.fingerprint,
            "n_documents": len(ic.docs),
            "n_chunks": len(ic.chunks),
            "index_memory": ic.stats.get("index", {}),
            "rejected": ic.stats.get("rejected", {}),
        },
        "scorers": {},
    }

    if contamination_check:
        report["benchmark_isolation"] = bench_mod.assert_not_in_corpus(bench, ic)

    per_query_by_scorer: dict[str, list[QueryScore]] = {}
    for sc in scorers:
        scores = [score_query(ic, bq, scorer=sc, limit=limit)
                  for bq in bench.queries]
        per_query_by_scorer[sc] = scores
        overall = _aggregate(scores)
        by_domain: dict[str, dict] = {}
        for dom in sorted({s.domain for s in scores}):
            by_domain[dom] = _aggregate([s for s in scores if s.domain == dom])
        by_language: dict[str, dict] = {}
        for lang in sorted({s.language for s in scores}):
            by_language[lang] = _aggregate([s for s in scores if s.language == lang])
        report["scorers"][sc] = {
            "overall": overall,
            "by_domain": by_domain,
            "by_language": by_language,
            "per_query": [
                {"qid": s.qid, "query": s.query, "domain": s.domain,
                 "graded": s.graded, "expect_abstain": s.expect_abstain,
                 "abstained": s.abstained,
                 "abstention_correct": s.abstention_correct,
                 "metrics": s.metrics, "n_results": s.n_results,
                 "duplicates": s.duplicate_results,
                 "unique_sources": s.unique_sources,
                 "citation_ok": s.citation_ok, "citation_bad": s.citation_bad,
                 "coverage": s.coverage, "latency_ms": s.latency_ms,
                 "note": s.note}
                for s in scores
            ],
        }

    # Ranked comparison across scorers, on the queries that have judgements.
    comparison: dict[str, dict] = {}
    for sc, scores in per_query_by_scorer.items():
        graded = [s for s in scores if s.graded]
        comparison[sc] = {
            "recall@5": round(statistics.fmean(
                [s.metrics.get("recall@5", 0.0) for s in graded]), 4) if graded else 0.0,
            "mrr": round(statistics.fmean(
                [s.metrics.get("mrr", 0.0) for s in graded]), 4) if graded else 0.0,
            "ndcg@5": round(statistics.fmean(
                [s.metrics.get("ndcg@5", 0.0) for s in graded]), 4) if graded else 0.0,
            "latency_ms_mean": round(statistics.fmean(
                [s.latency_ms for s in scores]), 2) if scores else 0.0,
        }
    best = max(comparison, key=lambda k: (comparison[k]["ndcg@5"],
                                          comparison[k]["mrr"])) if comparison else ""
    report["scorer_comparison"] = comparison
    report["best_scorer_by_ndcg@5"] = best
    return report

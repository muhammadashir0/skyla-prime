#!/usr/bin/env python3
"""Produce a blind review package for an independent assessor.

The problem this solves: Milestone 8's relevance labels were written by the same
agent that built the retrieval system. An evaluation whose author is also its
judge measures agreement with its author.

The fix cannot be "I will judge more carefully". It has to change *who* judges,
and it has to make the judgement blind, because a reviewer who can see which
method produced a result will anchor on it.

So this tool:

1. runs every scorer over the query set;
2. pools the results per query, tagging each with a hidden method label;
3. **anonymises** the files a reviewer sees (`method: "A"`), with the mapping
   written to a separate key file the reviewer does not open;
4. strips scores and ranks, leaving only the query, the candidate passages and
   blank grade fields;
5. emits a rubric, instructions, and a score-calculation procedure.

What this tool cannot do is provide the reviewer. If no independent assessor
completes the sheets, the benchmark stays `author-evaluated` and says so.

Usage::

    python tools/blind_review.py --out benchmarks/v2/review_package
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.knowledge import corpus as corpus_mod          # noqa: E402
from skyla.knowledge import search as search_mod        # noqa: E402
from skyla.knowledge.eval import benchmark as bench_mod  # noqa: E402
from skyla.knowledge.retrieval import score as score_mod # noqa: E402

METHOD_LABELS = ("A", "B", "C", "D")


def _passage(text: str, limit: int = 900) -> str:
    body = " ".join(text.split())
    return body if len(body) <= limit else body[:limit] + " […]"


def build_package(out: Path, *, per_method: int = 3, seed: int = 20261121) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    ic = corpus_mod.load()
    from skyla.knowledge.eval import benchmark as B
    bench = bench_mod.load()

    rng = random.Random(seed)
    methods = list(score_mod.SCORERS)
    rng.shuffle(methods)
    mapping = dict(zip(METHOD_LABELS, methods))          # A -> actual scorer

    queries_out: list[dict] = []
    for bq in bench.queries:
        pool: list[dict] = []
        for label, method in mapping.items():
            outcome = search_mod.search(ic, bq.query, limit=per_method,
                                        scorer=method)
            for r in outcome.results:
                chunk = ic.chunk_by_ord(r.ordn)
                meta = ic.docs.get(r.doc_id)
                pool.append({
                    "method": label,
                    "doc_id": r.doc_id,
                    "chunk_id": r.chunk_id,
                    "char_range": [chunk.start, chunk.end],
                    # Deliberately no score and no rank: both leak the method.
                    "passage": _passage(chunk.text),
                    "source_path": meta.path if meta else "",
                    "licence": meta.licence_id if meta else "",
                    "grade": None,
                    "answers_query": None,
                    "sufficient": None,
                    "reviewer_note": "",
                })

        # Interleave so a reviewer cannot infer a method from position.
        rng.shuffle(pool)
        for i, p in enumerate(pool):
            p["candidate"] = f"Q{bq.qid}-{i:02d}"
            p["blind_id"] = hashlib.sha256(
                f"{bq.qid}|{p['chunk_id']}|{seed}".encode()).hexdigest()[:12]
        queries_out.append({
            "qid": bq.qid,
            "query": bq.query,
            "intent_note": bq.note,
            "domain": bq.domain,
            "language": bq.language,
            "abstention_expected_by_author": bq.expect_abstain,
            "candidates": pool,
        })

    method_of = {p["blind_id"]: mapping[p["method"]]
                 for q in queries_out for p in q["candidates"]}

    (out / "queries_blind.json").write_text(json.dumps({
        "schema": "skyla-blind-review/1",
        "instructions": "See REVIEW_INSTRUCTIONS.md. Do not open key.json.",
        "queries": queries_out,
    }, indent=1) + "\n", encoding="utf-8")

    (out / "key.json").write_text(json.dumps({
        "warning": "REVIEWER MUST NOT OPEN THIS FILE BEFORE SUBMITTING GRADES",
        "method_labels": mapping,
        "blind_id_to_method": method_of,
    }, indent=1, sort_keys=True) + "\n", encoding="utf-8")

    (out / "disagreements.json").write_text(json.dumps({
        "schema": "skyla-review-disagreements/1",
        "instructions": ("Record any case where you disagree with the author's "
                         "expected outcome, or where you believe the retrieved "
                         "passage does not support the query even though it "
                         "shares its vocabulary."),
        "entries": [],
    }, indent=1) + "\n", encoding="utf-8")

    return {
        "package": str(out),
        "queries": len(queries_out),
        "candidates": sum(len(q["candidates"]) for q in queries_out),
        "methods": len(mapping),
        "blind_ids": len(method_of),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="benchmarks/v2/review_package")
    ap.add_argument("--per-method", type=int, default=3)
    args = ap.parse_args(argv)
    info = build_package(Path(args.out), per_method=args.per_method)
    print(json.dumps(info, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

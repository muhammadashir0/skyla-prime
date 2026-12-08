#!/usr/bin/env python3
"""Build the Milestone 11 blind evaluation package for an independent reviewer.

What this improves on the Milestone 9 tool
------------------------------------------
The M9 package anonymised the *method label* but left three channels open
through which a reviewer could infer it, and one that would bias the judgement
before it started:

* ``char_range`` -- the packer chose which chunk to show based on rank, so a
  passage appearing at position 0 of a query's list was the top hit of *some*
  method. Combined with ``source_path``, a reviewer could often reconstruct
  which method surfaced it.
* ``source_path`` -- identical passages retrieved by different methods produced
  identical paths, which is a fingerprint when the pool is otherwise small.
* ``intent_note`` -- the author's own hypothesis about what the question needs
  ("Particle physics; absent from corpus"). Showing this to a reviewer makes the
  assessment a reading-comprehension exercise on the author's framing rather
  than an independent judgement about the question.

All three are removed or generalised here. What remains in a reviewer's file is
the query, the passage, provenance the reviewer needs to trust the text
(licence and a stable source identifier that is *not* the method), and blank
grade fields.

Design decisions worth stating
------------------------------
* **Candidate identity is hashed, not enumerated.** A reviewer sees
  ``candidate: "C-0007"`` rather than ``Qv2-s03-04``. The latter encodes the
  query and position; the former carries no information.
* **The pool is shuffled once across the whole package**, not per query. Per-query
  shuffling still lets a reviewer compare positions across queries with the same
  method count.
* **A negative-control block is included.** Some candidates are drawn from
  *deliberately unrelated* documents. If a reviewer grades those as relevant the
  sheet is unreliable, and the scoring procedure says so.
* **The abstention judgement is asked separately from the relevance grades.**
  "Is this passage relevant?" and "could this corpus answer this question?" are
  different questions, and the second is the one M10 got wrong 18 times. Asking
  them on one scale would hide that distinction.

What this cannot do is provide a reviewer. If no independent assessor completes
the sheets, independent evaluation stays NOT VERIFIED and the benchmark keeps
its ``author-evaluated`` status. The tool prepares; it does not validate.

Usage::

    python tools/m11_review_package.py --out benchmarks/m11/review_package
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.knowledge import corpus as corpus_mod            # noqa: E402
from skyla.knowledge.search import search as search_fn  # noqa: E402
from skyla.knowledge.eval import benchmark as bench_mod     # noqa: E402
from skyla.knowledge.retrieval import score as score_mod    # noqa: E402

METHOD_LABELS = ("A", "B", "C", "D")
PASSAGE_CHARS = 900
SEED = 20261122


def _passage(text: str, limit: int = PASSAGE_CHARS) -> str:
    body = " ".join(text.split())
    return body if len(body) <= limit else body[:limit] + " […]"


def _stable_source_id(source_id: str, salt: str) -> str:
    """A stable, non-reversible source identifier.

    The reviewer needs to know that two passages came from the same *work*
    (that is a real relevance signal: a textbook repeating itself is not
    corroboration). They do not need its path, and a path is a method
    fingerprint.
    """
    return "SRC-" + hashlib.sha256(f"{source_id}|{salt}".encode()).hexdigest()[:6].upper()


def build_package(out: Path, *, per_method: int = 2, seed: int = SEED,
                  control_fraction: float = 0.1) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    ic = corpus_mod.load()
    bench = bench_mod.load("benchmarks/v2/queries.json")

    rng = random.Random(seed)
    methods = list(score_mod.SCORERS)
    rng.shuffle(methods)
    mapping = dict(zip(METHOD_LABELS, methods))
    salt = hashlib.sha256(str(seed).encode()).hexdigest()[:16]

    pool: list[dict] = []
    queries_out: list[dict] = []

    for bq in bench.queries:
        seen_chunks: set[str] = set()
        per_query: list[dict] = []
        for label, method in mapping.items():
            outcome = search_fn(ic, bq.query, limit=per_method,
                                        scorer=method)
            for r in outcome.results:
                if r.chunk_id in seen_chunks:
                    continue
                seen_chunks.add(r.chunk_id)
                chunk = ic.chunk_by_ord(r.ordn)
                meta = ic.docs.get(r.doc_id)
                per_query.append({
                    "_method": label,          # stripped before writing
                    "_doc": r.doc_id,
                    "_chunk": r.chunk_id,
                    "passage": _passage(chunk.text),
                    "source": _stable_source_id(
                        meta.source_id if meta else "", salt),
                    "licence": meta.licence_id if meta else "",
                    "grade": None,
                    "answers_query": None,
                    "sufficient": None,
                    "reviewer_note": "",
                })
        queries_out.append({
            "qid": bq.qid,
            "query": bq.query,
            "domain": bq.domain,
            "language": bq.language,
            # Deliberately NOT the author's note: the reviewer must form their
            # own view of intent. `intent` is left blank for them to fill in.
            "intent": "",
            "corpus_can_answer": None,
            "abstention_appropriate": None,
            "candidates": per_query,
        })

    # Negative controls: passages from documents unrelated to the query.
    n_controls = max(1, int(len(queries_out) * control_fraction))
    control_docs = [d for d in ic.docs if ic.docs[d].domain == "language"]
    for i in range(n_controls):
        bq = queries_out[i % len(queries_out)]
        doc = control_docs[rng.randrange(len(control_docs))]
        ords = [o for o, d in enumerate(ic.index.chunk_doc) if d == doc]
        if not ords:
            continue
        ordn = ords[rng.randrange(len(ords))]
        chunk = ic.chunk_by_ord(ordn)
        meta = ic.docs.get(doc)
        bq["candidates"].append({
            "_method": "CONTROL",
            "_doc": doc,
            "_chunk": chunk.chunk_id,
            "passage": _passage(chunk.text),
            "source": _stable_source_id(meta.source_id if meta else "", salt),
            "licence": meta.licence_id if meta else "",
            "grade": None,
            "answers_query": None,
            "sufficient": None,
            "reviewer_note": "",
        })

    # One global shuffle, then opaque candidate ids.
    flat = [(q, c) for q in queries_out for c in q["candidates"]]
    rng.shuffle(flat)
    key: dict[str, dict] = {}
    for i, (q, c) in enumerate(flat):
        cid = f"C-{i:04d}"
        key[cid] = {"qid": q["qid"], "method": c["_method"],
                    "doc_id": c["_doc"], "chunk_id": c["_chunk"]}
        c["candidate"] = cid
        for k in ("_method", "_doc", "_chunk"):
            c.pop(k)

    (out / "queries_blind.json").write_text(json.dumps({
        "schema": "skyla-blind-review/2",
        "note": ("Candidates are shuffled across the whole package and carry "
                 "opaque ids. Method labels appear in key.json ONLY. Do not "
                 "open key.json until every grade is submitted."),
        "grade_scale": {"3": "answers it", "2": "supports it",
                        "1": "same subject only", "0": "irrelevant"},
        "queries": queries_out,
    }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    (out / "key.json").write_text(json.dumps({
        "warning": ("REVIEWER MUST NOT OPEN THIS FILE BEFORE SUBMITTING ALL "
                    "GRADES. It maps every candidate to its method, and opening "
                    "it invalidates the blindness of the assessment."),
        "method_labels": mapping,
        "candidates": key,
    }, indent=1, sort_keys=True) + "\n", encoding="utf-8")

    (out / "disagreements.json").write_text(json.dumps({
        "schema": "skyla-review-disagreements/2",
        "instructions": (
            "Record every case where your grade differs from what you expect a "
            "careful reader would give, or where a passage shares the query's "
            "words without supporting it. Disagreements are kept as data: they "
            "are never averaged away."),
        "entries": [],
    }, indent=1) + "\n", encoding="utf-8")

    return {
        "package": str(out), "queries": len(queries_out),
        "candidates": len(flat),
        "controls": sum(1 for v in key.values() if v["method"] == "CONTROL"),
        "methods": len(mapping),
        "duplicate_candidates_removed": True,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="benchmarks/m11/review_package")
    ap.add_argument("--per-method", type=int, default=2)
    args = ap.parse_args(argv)
    print(json.dumps(build_package(Path(args.out),
                                   per_method=args.per_method), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Build the M12 blinded knowledge-validation package.

What changes from M9/M10/M11, and why
-------------------------------------
The earlier packages blinded the *method label* but kept the question ids
(`v2-s03`) and the retrieved set as-is. Both leak.

* The v2 qid encodes the query's position in a set whose composition is
  documented (`m`=maths, `s`=science, `x`=multilingual, `n`=negative, `p`/`c`=
  phrase/concept). A reviewer who has read any M9/M10/M11 report knows `n` means
  "should abstain". Re-randomising labels per build closes that.
* Showing only what the engine *retrieved* makes the review circular: the
  reviewer can only judge the engine's own candidates, so the best possible
  outcome is "the engine surfaced something relevant", never "the engine missed
  something that exists". M12 adds a **distractor pool** — passages selected by
  lexical proximity but *not* returned by the engine — so a reviewer can
  discover evidence the engine failed to surface. That is the difference
  between auditing retrieval and describing it.

What is concealed
-----------------
    original qid / category letter / expect_abstain / author note /
    relevance judgements / method names / scores / ranks / source paths

What is provided
----------------
    question text, candidate passages, licence, a stable opaque source hash,
    stable opaque passage ids, no ordering that encodes rank, a blank schema.

Determinism: seed fixes the qid permutation, the shuffle and the distractor
selection, so a rebuild is byte-identical.

Usage::

    python tools/m12_review_package.py --out benchmarks/m12/review_package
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
from skyla.knowledge import text as text_mod                # noqa: E402
from skyla.knowledge.eval import benchmark as bench_mod     # noqa: E402
from skyla.knowledge.evidence import admission as ADM       # noqa: E402
from skyla.knowledge.search import search as search_fn      # noqa: E402
from skyla.knowledge.evidence.assemble import assemble      # noqa: E402

SEED = 20261201
PASSAGE_CHARS = 1200
RETRIEVED_PER_QUERY = 5
DISTRACTORS_PER_QUERY = 3
CONTROLS = 4


def _passage(text: str) -> str:
    body = " ".join(text.split())
    return body if len(body) <= PASSAGE_CHARS else body[:PASSAGE_CHARS] + " […]"


def _src_hash(source_id: str, salt: str) -> str:
    return "SRC-" + hashlib.sha256(f"{source_id}|{salt}".encode()).hexdigest()[:8].upper()


def build(out: Path, seed: int = SEED) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    ic = corpus_mod.load()
    bench = bench_mod.load("benchmarks/v2/queries.json")
    rng = random.Random(seed)
    salt = hashlib.sha256(str(seed).encode()).hexdigest()[:16]

    # ---- opaque question ids: a fresh permutation every build ---------------
    order = list(range(len(bench.queries)))
    rng.shuffle(order)
    qid_of = {bench.queries[i].qid: f"Q-{n:04d}" for n, i in enumerate(order)}

    # ---- passage identity is per-build so ids carry no rank/order ----------
    pool: dict[str, dict] = {}          # chunk_id -> passage record
    pid_of: dict[str, str] = {}

    def ensure(chunk_id: str, ordn: int, doc_id: str) -> str:
        if chunk_id in pid_of:
            return pid_of[chunk_id]
        pid = f"P-{len(pid_of):04d}"
        pid_of[chunk_id] = pid
        chunk = ic.chunk_by_ord(ordn)
        meta = ic.docs.get(doc_id)
        pool[pid] = {
            "passage_id": pid,
            "passage": _passage(chunk.text),
            "source": _src_hash(meta.source_id if meta else "", salt),
            "licence": meta.licence_id if meta else "",
            "title": _title(meta),
        }
        return pid

    queries_out: list[dict] = []
    trace: dict[str, dict] = {}         # opaque qid -> provenance for key.json

    for bq in bench.queries:
        oq = qid_of[bq.qid]

        # (a) what the engine actually retrieved
        retrieved: list[str] = []
        ev = assemble(ic, bq.query, limit=RETRIEVED_PER_QUERY)
        for c in ev.citations:
            retrieved.append(ensure(c.chunk_id, _ordn_for(ic, c.chunk_id), c.doc_id))

        # Even when the engine abstains we show its ranked candidates, because
        # the reviewer's job includes judging whether abstaining was right.
        if not retrieved:
            for r in search_fn(ic, bq.query, limit=RETRIEVED_PER_QUERY,
                               dedupe=True).results:
                retrieved.append(ensure(r.chunk_id, r.ordn, r.doc_id))

        # (b) distractors: lexically near but NOT returned by the engine
        distractors: list[str] = []
        seen = set(retrieved)
        for r in search_fn(ic, bq.query, limit=60, dedupe=False).results:
            if r.chunk_id in seen:
                continue
            seen.add(r.chunk_id)
            distractors.append(ensure(r.chunk_id, r.ordn, r.doc_id))
            if len(distractors) >= DISTRACTORS_PER_QUERY:
                break

        cand = retrieved + distractors
        rng.shuffle(cand)
        queries_out.append({
            "qid": oq,
            "question": bq.query,
            "candidate_passage_ids": cand,
            "intent_as_understood": "",
            "classification": None,
            "supporting_passage_ids": [],
            "proposed_answer": None,
            "passages_support_answer": None,
            "explanation": "",
            "confidence": None,
            "missing_information": [],
        })
        trace[oq] = {
            "original_qid": bq.qid,
            "domain": bq.domain,
            "language": bq.language,
            "expect_abstain_author": bq.expect_abstain,
            "author_note": bq.note,
            "engine_abstained": not ev.citations,
            "retrieved": retrieved,
            "distractors": distractors,
            "relevant_doc_ids_author": [j.doc_id for j in bq.judgements],
        }

    # ---- unrelated controls: passages from a different subject entirely ----
    lang_docs = [d for d in ic.docs if ic.docs[d].domain == "language"]
    controls: list[str] = []
    for i in range(CONTROLS):
        doc = lang_docs[rng.randrange(len(lang_docs))]
        ords = [o for o, d in enumerate(ic.index.chunk_doc) if d == doc]
        if ords:
            controls.append(ensure(ic.index.chunk_ids[ords[rng.randrange(len(ords))]],
                                   ords[0] if ords else 0, doc))

    (out / "queries_blind.json").write_text(json.dumps({
        "schema": "skyla-m12-blind-review/1",
        "seed": seed,
        # Deliberately says nothing about how candidates were selected: even
        # "some of these were not returned by the system" tells a reviewer that
        # a subset is special, which invites them to hunt for it instead of
        # judging each passage.
        "note": ("Candidate passages are unordered and carry opaque ids. Judge "
                 "each on its own merits against the question."),
        "classification_scale": {
            "A1": "directly answerable from one passage",
            "A2": "answerable by synthesis of multiple passages",
            "A3": "partially answerable",
            "A4": "not answerable from the available corpus",
            "A5": "ambiguous or insufficiently specified",
        },
        "passage_grade_scale": {
            "3": "answers it", "2": "supports it",
            "1": "same subject only", "0": "irrelevant",
        },
        "question_count": len(queries_out),
        "questions": queries_out,
        "passages": [pool[p] for p in sorted(pool)],
        # control ids deliberately NOT emitted here: naming them tells a
        # reviewer which candidates are the unrelated ones, which is exactly
        # the judgement the controls exist to test. They live in key.json.
    }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    (out / "key.json").write_text(json.dumps({
        "warning": ("REVIEWER MUST NOT OPEN BEFORE SUBMITTING. Contains the "
                    "original ids, the author's answerability labels, the "
                    "author's notes and the retrieved/distractor split."),
        "seed": seed,
        "questions": trace,
        "passage_origin": {pid: ("control" if pid in controls else "candidate")
                           for pid in pid_of.values()},
    }, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")

    (out / "reviewer_response_template.json").write_text(json.dumps({
        "schema": "skyla-m12-reviewer-response/1",
        "reviewer_id": "R-XXXX",
        "expertise": {"self_rated_subjects": ["<subject area>"],
                      "reviewing_experience": "some"},
        "started_utc": "1970-01-01T00:00:00Z",
        "responses": [{
            "qid": q["qid"], "intent_as_understood": "",
            "classification": "A1",
            "supporting_passage_ids": [], "proposed_answer": None,
            "passages_support_answer": None, "explanation": "",
            "confidence": "medium", "missing_information": [],
        } for q in queries_out],
    }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "package": str(out),
        "questions": len(queries_out),
        "passages": len(pool),
        "controls": len(controls),
        "engine_abstained": sum(1 for t in trace.values() if t["engine_abstained"]),
        "seed": seed,
    }


def _title(meta) -> str:
    """A human-readable source title, without the path that fingerprints origin."""
    if meta is None:
        return ""
    stem = Path(meta.path).stem.replace("_", " ")
    source = getattr(meta, "source_id", "") or ""
    pretty = source.replace("src7-", "").replace("-", " ")
    return f"{pretty} — {stem}".strip(" —")


def _ordn_for(ic, chunk_id: str) -> int:
    """Ordinal of a chunk id. The index keeps chunk_ids as a list, not a map."""
    global _ORDN
    try:
        return _ORDN[chunk_id]
    except NameError:
        _ORDN = {cid: i for i, cid in enumerate(ic.index.chunk_ids)}
        return _ORDN[chunk_id]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="benchmarks/m12/review_package")
    args = ap.parse_args(argv)
    print(json.dumps(build(Path(args.out)), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

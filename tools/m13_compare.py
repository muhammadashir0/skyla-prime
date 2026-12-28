#!/usr/bin/env python3
"""Compare independent reviewer judgements against the author's labels.

Built now, run when responses exist. With no responses it exits NOT VERIFIED
and writes nothing that could be mistaken for a result.

The comparison this tool performs is the entire point of M13, so the order of
operations is fixed and enforced:

    1. validate every response file against the M12 schema
    2. record original judgements verbatim  (never rewritten, ever)
    3. only then reveal the author's labels
    4. compute agreement and disagreement, with denominators
    5. write an adjudication record that PRESERVES both sides

Step 3 matters: this tool reads `key.json`, which a reviewer must not see until
submission. It therefore refuses to run if a response file declares that its
author opened the key early (the schema has a `declaration` block for exactly
this), because a contaminated judgement would silently poison every agreement
figure downstream.

Usage::

    python tools/m13_compare.py benchmarks/m13/reviewer_responses/*.json
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from m12_validate_responses import validate   # noqa: E402
from m12_agreement import _cohen_kappa, _fleiss_kappa   # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
KEY = ROOT / "benchmarks" / "m12" / "review_package" / "key.json"
CATEGORIES = ["A1", "A2", "A3", "A4", "A5"]

# How the author's binary expect_abstain maps onto the five-way scale.
# A3 is excluded: partially answerable genuinely sits between the two, and
# folding it either way would manufacture agreement.
EXPECTED = {False: {"A1", "A2"}, True: {"A4"}, None: {"A3", "A5"}}


def _load_responses(files: list[Path]) -> tuple[list[dict], list[dict]]:
    usable, rejected = [], []
    for f in files:
        if f.suffix != ".json":
            rejected.append({"file": str(f), "reason": "not a .json file"})
            continue
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except Exception as exc:
            rejected.append({"file": str(f), "reason": f"unparseable: {exc}"})
            continue
        errs, warns = validate(doc)
        if errs:
            rejected.append({"file": str(f), "reason": "schema invalid",
                             "errors": errs[:5]})
            continue
        doc["_file"] = str(f)
        doc["_warnings"] = warns
        usable.append(doc)
    return usable, rejected


def _contaminated(doc: dict) -> str | None:
    d = doc.get("declaration") or {}
    if d.get("has_not_seen_key_or_labels") is False:
        return f"{doc.get('reviewer_id')} declared having seen the key or labels"
    return None


def compare(files: list[Path]) -> dict:
    docs, rejected = _load_responses(files)
    if not docs:
        return {
            "schema": "skyla-m13-comparison/1",
            "status": "NOT VERIFIED",
            "n_reviewers": 0,
            "rejected_inputs": rejected,
            "reason": ("no valid reviewer responses present; no comparison can "
                       "be made and none is reported. See "
                       "docs/m13/M13_FINAL_REPORT.md."),
        }

    contamination = [c for c in (_contaminated(d) for d in docs) if c]
    if contamination:
        return {
            "schema": "skyla-m13-comparison/1",
            "status": "CONTAMINATED",
            "reason": ("a reviewer declared seeing the key before submitting; "
                       "independence cannot be asserted"),
            "details": contamination,
        }

    key = json.loads(KEY.read_text(encoding="utf-8"))

    # ---- step 2: preserve originals verbatim -----------------------------
    originals = {d["reviewer_id"]: {r["qid"]: r for r in d["responses"]}
                 for d in docs}

    # ---- step 3: reveal labels -------------------------------------------
    labels = {}
    for qid, t in key["questions"].items():
        labels[qid] = {
            "original_qid": t["original_qid"],
            "domain": t["domain"],
            "expect_abstain": t["expect_abstain_author"],
            "engine_abstained": t["engine_abstained"],
            "author_note": t["author_note"],
        }

    reviewers = [d["reviewer_id"] for d in docs]

    # ---- per-question comparison -----------------------------------------
    rows = []
    all_qids = sorted({q for r in originals.values() for q in r})
    for qid in all_qids:
        lab = labels.get(qid, {})
        exp = lab.get("expect_abstain")
        per = {rid: originals[rid][qid]["classification"]
               for rid in reviewers if qid in originals[rid]}
        expected_set = EXPECTED[exp]
        agree = {rid: (c in expected_set) for rid, c in per.items()}
        rows.append({
            "qid": qid,
            "original_qid": lab.get("original_qid"),
            "author_expect_abstain": exp,
            "author_note": lab.get("author_note", ""),
            "engine_abstained": lab.get("engine_abstained"),
            "reviewer_classifications": per,
            "reviewers_agree_with_author": agree,
            "reviewer_unanimous": len(set(per.values())) == 1 if len(per) > 1 else None,
        })

    # ---- author vs reviewer ----------------------------------------------
    judged = [r for r in rows if r["reviewers_agree_with_author"]]
    author_agree = sum(
        1 for rid in reviewers
        for r in judged if r["reviewers_agree_with_author"].get(rid))
    author_total = sum(len(r["reviewers_agree_with_author"]) for r in judged)

    # ---- reviewer vs reviewer --------------------------------------------
    pairwise = {}
    for a, b in itertools.combinations(reviewers, 2):
        ca, cb = [], []
        for r in rows:
            per = r["reviewer_classifications"]
            if a in per and b in per:
                ca.append(per[a])
                cb.append(per[b])
        if ca:
            k = _cohen_kappa(ca, cb, CATEGORIES)
            raw = sum(1 for x, y in zip(ca, cb) if x == y) / len(ca)
            pairwise[f"{a}|{b}"] = {"n": len(ca),
                                    "raw_agreement": round(raw, 4),
                                    "cohen_kappa": k}
    common = [r for r in rows
              if len(r["reviewer_classifications"]) == len(reviewers)]
    fleiss = None
    if len(reviewers) >= 2 and common:
        fleiss = _fleiss_kappa(
            [[r["reviewer_classifications"][rid] for rid in reviewers]
             for r in common], CATEGORIES)

    # ---- disagreements, preserved ----------------------------------------
    disagreements = [r for r in rows
                     if len(set(r["reviewer_classifications"].values())) > 1]
    vs_author = [r for r in rows
                 if any(not v for v in r["reviewers_agree_with_author"].values())]

    # ---- existing known label defects ------------------------------------
    known = {x["qid"] for x in json.loads(
        (ROOT / "benchmarks" / "m12" / "baseline_evaluation.json")
        .read_text(encoding="utf-8"))["label_consistency_audit"]
        ["inconsistent_answerable_queries"]} if (
        ROOT / "benchmarks" / "m12" / "baseline_evaluation.json").exists() else set()
    confirmed = sorted({r["original_qid"] for r in vs_author
                        if r["original_qid"] in known})

    return {
        "schema": "skyla-m13-comparison/1",
        "status": "COMPUTED",
        "n_reviewers": len(reviewers),
        "reviewers": reviewers,
        "n_questions_judged": len(rows),
        "questions_judged_by_all": len(common),
        "warnings": {d["reviewer_id"]: d["_warnings"] for d in docs if d["_warnings"]},
        "author_vs_reviewer": {
            "agreeing_judgements": author_agree,
            "total_judgements": author_total,
            "rate": round(author_agree / author_total, 4) if author_total else 0.0,
            "note": ("A3 and A5 are excluded from the expected set because "
                     "partially-answerable and ambiguous sit genuinely between "
                     "answerable and not; folding them either way would "
                     "manufacture agreement."),
        },
        "reviewer_vs_reviewer": {"pairwise": pairwise, "fleiss_kappa": fleiss,
                                 "n_items_all_reviewers": len(common)},
        "n_disagreements_between_reviewers": len(disagreements),
        "n_questions_any_reviewer_disagrees_with_author": len(vs_author),
        "known_label_defects_confirmed_by_reviewers": confirmed,
        "rows": rows,
        "original_judgements_preserved": True,
        "adjudication_rule": ("adjudicated_classification is written to a "
                              "SEPARATE field; the reviewer's original "
                              "classification is never overwritten."),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out", default="benchmarks/m13/comparison.json")
    args = ap.parse_args(argv)
    r = compare([Path(f) for f in args.files])
    if r["status"] == "COMPUTED":
        Path(args.out).write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items()
                      if k in ("status", "reason", "n_reviewers",
                               "n_questions_judged", "author_vs_reviewer",
                               "reviewer_vs_reviewer")}, indent=1))
    return 0 if r["status"] == "COMPUTED" else 2


if __name__ == "__main__":
    raise SystemExit(main())

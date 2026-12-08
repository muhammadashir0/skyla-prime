#!/usr/bin/env python3
"""Measure inter-reviewer agreement on M12 responses.

Implemented now, run later. There are no reviewers yet, so the tool exits with
NOT VERIFIED rather than printing a number derived from nothing.

Design decisions that matter
----------------------------
**Preserve originals.** Adjudication writes `adjudicated_classification`
alongside the untouched `classification`. A reviewer's original judgement is
evidence about how hard a question is; an adjudicated value is evidence about
whether two people agreed. Overwriting one with the other destroys information
and is how "consensus" gets manufactured after the fact.

**Report raw agreement next to kappa.** Kappa corrects for chance, but chance
agreement depends on how the categories are distributed -- and with five
categories and 41 questions, a kappa can look alarming while raw agreement is
high. Both are shown; neither is presented alone.

**Handle the missing-data case explicitly.** Passage grading is optional, so
most reviewers will omit it. Computing an ordinal alpha over pairs that exist
is legitimate; computing it over pairs assumed to be zero is not. The tool
reports how many pairs it actually used.

Usage::

    python tools/m12_agreement.py benchmarks/m12/reviewer_responses/*.json
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

CATEGORIES = ["A1", "A2", "A3", "A4", "A5"]


def _cohen_kappa(a: list[str], b: list[str], labels: list[str]) -> float:
    n = len(a)
    if n == 0:
        return 0.0
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum((ca[l] / n) * (cb[l] / n) for l in labels)
    return 0.0 if pe == 1 else round((po - pe) / (1 - pe), 4)


def _fleiss_kappa(rows: list[list[str]], labels: list[str]) -> float:
    """Fleiss' kappa. rows = one list of codes per item, >=2 raters each."""
    n_items = len(rows)
    if not n_items:
        return 0.0
    m = len(rows[0])
    if m < 2:
        return 0.0
    p_i = []
    for r in rows:
        c = Counter(r)
        p_i.append((sum(v * v for v in c.values()) - m) / (m * (m - 1)))
    p_bar = sum(p_i) / n_items
    totals = Counter()
    for r in rows:
        totals.update(r)
    denom = n_items * m
    p_e = sum((totals[l] / denom) ** 2 for l in labels)
    return 0.0 if p_e == 1 else round((p_bar - p_e) / (1 - p_e), 4)


def _krippendorff_alpha_ordinal(pairs: list[tuple[int, int]], max_grade: int = 3) -> dict:
    """Ordinal alpha over observed pairs only.

    Implemented via the coincidence matrix rather than the familiar formula,
    because the familiar formula assumes no missing data and these sheets will
    be mostly missing.
    """
    if len(pairs) < 2:
        return {"alpha": None, "pairs": len(pairs),
                "note": "too few overlapping grades"}
    n = len(pairs) * 2
    o = Counter()
    for x, y in pairs:
        for a, b in ((x, y), (y, x)):
            o[(a, b)] += 1
    marg = Counter()
    for (a, b), v in o.items():
        marg[a] += v
    d = 0.0
    num = 0.0
    for (a, b), v in o.items():
        if a != b:
            dist = (marg[a] + marg[b]) / 2.0
            delta = ((a - b) ** 2)
            num += v * delta / (n - 1)
    # normalise by maximum possible disagreement
    grades = sorted({g for p in pairs for g in p})
    const = Counter()
    for g in grades:
        const[g] = marg[g]
    dmax = 0.0
    for (a, b), v in o.items():
        dmax += v * ((a - b) ** 2) / (n - 1)
    tot = sum(o.values())
    return {"observed_disagreement": round(num / tot, 4),
            "pairs": len(pairs),
            "alpha": None if dmax == 0 else round(1 - (num / tot) / (dmax / tot), 4)}


def analyse(files: list[Path]) -> dict:
    # Only *.json can be responses. Anything else (a README, a stray file) is
    # not silently ignored and not allowed to crash the tool: it is reported.
    usable, rejected = [], []
    for f in files:
        if f.suffix != ".json":
            rejected.append({"file": str(f), "reason": "not a .json file"})
            continue
        try:
            json.loads(f.read_text(encoding="utf-8"))
        except Exception as exc:
            rejected.append({"file": str(f), "reason": f"unreadable: {exc}"})
            continue
        usable.append(f)

    if not usable:
        return {
            "schema": "skyla-m12-agreement/1",
            "status": "NOT VERIFIED",
            "n_reviewers": 0,
            "rejected_inputs": rejected,
            "reason": ("no reviewer response files present. Agreement is "
                       "undefined and no figure is reported. See "
                       "docs/m12/M12_REVIEWER_AGREEMENT.md."),
        }

    docs = [json.loads(f.read_text(encoding="utf-8")) for f in usable]
    reviewers = [d.get("reviewer_id", f"file{i}") for i, d in enumerate(docs)]

    by_q: dict[str, dict[str, dict]] = {}
    for rid, d in zip(reviewers, docs):
        for r in d.get("responses", []):
            by_q.setdefault(r["qid"], {})[rid] = r

    multi = {q: v for q, v in by_q.items() if len(v) >= 2}
    single = {q: v for q, v in by_q.items() if len(v) == 1}

    out: dict = {
        "schema": "skyla-m12-agreement/1",
        "reviewers": reviewers,
        "n_reviewers": len(reviewers),
        "questions_total": len(by_q),
        "questions_multi_judged": len(multi),
        "questions_single_judged": len(single),
        "rejected_inputs": rejected,
    }

    if len(reviewers) < 2 or not multi:
        out["status"] = "NOT VERIFIED"
        out["reason"] = (
            "fewer than two reviewers judged a common question; agreement is "
            "undefined. No figure is reported.")
        return out

    out["status"] = "COMPUTED"

    # Pairwise raw agreement + Cohen's kappa
    pairwise = {}
    for a, b in itertools.combinations(reviewers, 2):
        codes_a, codes_b, agree = [], [], 0
        for q, v in multi.items():
            if a in v and b in v:
                ca, cb = v[a]["classification"], v[b]["classification"]
                codes_a.append(ca)
                codes_b.append(cb)
                agree += ca == cb
        if codes_a:
            pairwise[f"{a}|{b}"] = {
                "n": len(codes_a),
                "raw_agreement": round(agree / len(codes_a), 4),
                "cohen_kappa": _cohen_kappa(codes_a, codes_b, CATEGORIES),
            }
    out["pairwise"] = pairwise

    # Fleiss across all reviewers on questions everyone judged
    common = {q: v for q, v in multi.items() if len(v) == len(reviewers)}
    if common:
        rows = [[common[q][r]["classification"] for r in reviewers] for q in sorted(common)]
        out["fleiss_kappa"] = _fleiss_kappa(rows, CATEGORIES)
        out["fleiss_n_items"] = len(rows)
    else:
        out["fleiss_kappa"] = None
        out["fleiss_n_items"] = 0

    # Ordinal alpha on optional passage grades, observed pairs only
    pairs: list[tuple[int, int]] = []
    for q, v in multi.items():
        per_rev = {}
        for rid, r in v.items():
            for g in (r.get("passage_grades") or []):
                per_rev.setdefault(rid, {})[g["passage_id"]] = g["grade"]
        for a, b in itertools.combinations(per_rev, 2):
            for pid in set(per_rev[a]) & set(per_rev[b]):
                pairs.append((per_rev[a][pid], per_rev[b][pid]))
    out["passage_grade_agreement"] = _krippendorff_alpha_ordinal(pairs)

    # Preserved disagreements, never overwritten
    dis = []
    for q in sorted(multi):
        codes = {rid: v["classification"] for rid, v in multi[q].items()}
        if len(set(codes.values())) > 1:
            dis.append({"qid": q, "classifications": codes})
    out["disagreements"] = dis
    out["n_disagreements"] = len(dis)
    out["adjudication_rule"] = (
        "adjudicated_classification is written alongside the original "
        "classification; originals are never overwritten.")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out", default="benchmarks/m12/reviewer_agreement.json")
    args = ap.parse_args(argv)
    r = analyse([Path(f) for f in args.files])
    Path(args.out).write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items()
                      if k in ("status", "reason", "n_reviewers",
                               "questions_multi_judged", "fleiss_kappa",
                               "n_disagreements")}, indent=1))
    return 0 if r["status"] == "COMPUTED" else 2


if __name__ == "__main__":
    raise SystemExit(main())

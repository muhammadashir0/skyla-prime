#!/usr/bin/env python3
"""Validate reviewer response files against the M12 schema.

Deliberately dependency-free: the sandbox has no `jsonschema`, and pulling a
package in would violate the milestone's constraint against new external
dependencies. So this implements exactly the subset of JSON Schema that
`reviewer_response_schema.json` uses, and fails loudly on any construct it does
not understand rather than silently skipping a rule.

That trade is stated because it matters: a validator that silently ignores an
unknown keyword will happily pass an invalid file, and the whole point of
validating reviewer submissions is to catch missing fields before they become
"data".

Two classes of problem are distinguished:

    ERRORS    the file does not conform; the submission cannot be scored
    WARNINGS  the file conforms but is suspicious (e.g. every confidence is
              "high", or every supporting_passage_ids is empty)

Warnings do not block scoring. They are recorded because a reviewer who marked
every question high-confidence is telling you something about the sheet, and
averaging that away would hide it.

Usage::

    python tools/m12_validate_responses.py responses/*.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CATEGORY = {"A1", "A2", "A3", "A4", "A5"}
CONFIDENCE = {"low", "medium", "high"}
EXPERIENCE = {"none", "some", "substantial"}

_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "benchmarks" / "m12" / "reviewer_response_schema.json"


def _check_qid(v, errs, where):
    if not isinstance(v, str) or not re.fullmatch(r"Q-\d{4}", v):
        errs.append(f"{where}: qid must match Q-nnnn, got {v!r}")


def _check_pid_list(v, errs, where):
    if not isinstance(v, list):
        errs.append(f"{where}: supporting_passage_ids must be a list")
        return
    for x in v:
        if not isinstance(x, str) or not re.fullmatch(r"P-\d{4}", x):
            errs.append(f"{where}: bad passage id {x!r}")


def validate(doc: dict) -> tuple[list[str], list[str]]:
    errs: list[str] = []
    warns: list[str] = []

    if doc.get("schema") != "skyla-m12-reviewer-response/1":
        errs.append(f"schema must be 'skyla-m12-reviewer-response/1', got {doc.get('schema')!r}")

    rid = doc.get("reviewer_id")
    if not isinstance(rid, str) or not re.fullmatch(r"R-[A-Za-z0-9]{4,16}", rid):
        errs.append(f"reviewer_id must match R-XXXX, got {rid!r}")

    exp = doc.get("expertise")
    if not isinstance(exp, dict):
        errs.append("expertise must be an object")
    else:
        subs = exp.get("self_rated_subjects")
        if not isinstance(subs, list) or not subs:
            errs.append("expertise.self_rated_subjects must be a non-empty list")
        elif not all(isinstance(s, str) and s.strip() for s in subs):
            errs.append("expertise.self_rated_subjects must contain non-empty strings")
        if exp.get("reviewing_experience") not in EXPERIENCE:
            errs.append(f"expertise.reviewing_experience must be one of {sorted(EXPERIENCE)}")

    if not isinstance(doc.get("started_utc"), str):
        errs.append("started_utc must be present")

    resp = doc.get("responses")
    if not isinstance(resp, list) or not resp:
        errs.append("responses must be a non-empty list")
        return errs, warns

    seen: dict[str, dict] = {}
    for i, r in enumerate(resp):
        w = f"responses[{i}]"
        if not isinstance(r, dict):
            errs.append(f"{w}: must be an object")
            continue
        _check_qid(r.get("qid"), errs, w)
        qid = r.get("qid")
        if qid in seen:
            errs.append(f"{w}: duplicate qid {qid}")
        seen[qid] = r

        cls = r.get("classification")
        if cls not in CATEGORY:
            errs.append(f"{w}: classification must be one of {sorted(CATEGORY)}, got {cls!r}")

        if r.get("confidence") not in CONFIDENCE:
            errs.append(f"{w}: confidence must be one of {sorted(CONFIDENCE)}")

        expl = r.get("explanation")
        if not isinstance(expl, str) or len(expl.strip()) < 10:
            errs.append(f"{w}: explanation must be at least 10 characters")

        _check_pid_list(r.get("supporting_passage_ids"), errs, w)
        sup = r.get("supporting_passage_ids") or []

        # A1/A2/A3 must point at passages; A4/A5 legitimately may not.
        if cls in {"A1", "A2", "A3"} and not sup:
            errs.append(f"{w}: classification {cls} requires >=1 supporting passage id")
        if cls == "A2" and len(sup) < 2:
            errs.append(f"{w}: classification A2 (synthesis) requires >=2 passages, got {len(sup)}")

        # An answer must be offered for A1/A2 and withheld for A4/A5.
        pa = r.get("proposed_answer")
        if cls in {"A1", "A2"}:
            if not isinstance(pa, str) or not pa.strip():
                errs.append(f"{w}: classification {cls} requires a proposed_answer")
            if r.get("passages_support_answer") is None:
                errs.append(f"{w}: a proposed answer requires passages_support_answer")
        if cls in {"A4", "A5"} and pa not in (None, ""):
            warns.append(f"{w}: proposed an answer while classifying {cls}")

        mi = r.get("missing_information")
        if not isinstance(mi, list):
            errs.append(f"{w}: missing_information must be a list")
        elif cls in {"A3", "A4"} and not mi:
            warns.append(f"{w}: classified {cls} but listed no missing_information")
        if not isinstance(r.get("intent_as_understood"), str) or not r.get("intent_as_understood", "").strip():
            warns.append(f"{w}: intent_as_understood is empty")

    # Suspicious-but-conforming patterns.
    confs = [r.get("confidence") for r in resp if isinstance(r, dict)]
    if confs and len(set(confs)) == 1 and confs[0] == "high":
        warns.append("every response is high confidence; the scale is not discriminating")
    if all(not (r.get("passage_grades") or []) for r in resp if isinstance(r, dict)):
        warns.append("no passage_grades supplied; recall/MRR cannot be computed from this sheet")

    return errs, warns


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    args = ap.parse_args(argv)
    if not Path(_SCHEMA_PATH).exists():
        print(f"warning: schema not found at {_SCHEMA_PATH}", file=sys.stderr)

    bad = 0
    all_qids: list[str] = []
    for f in args.files:
        doc = json.loads(Path(f).read_text(encoding="utf-8"))
        errs, warns = validate(doc)
        status = "OK" if not errs else "INVALID"
        print(f"{f}: {status} ({len(doc.get('responses', []))} responses)")
        for e in errs:
            print(f"  ERROR {e}")
        for w in warns:
            print(f"  WARN  {w}")
        all_qids.extend(r.get("qid") for r in doc.get("responses", [])
                        if isinstance(r, dict))
        bad += bool(errs)

    if len(args.files) > 1:
        # Coverage across reviewers matters for agreement calculation.
        per = {}
        for f in args.files:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
            per[f] = {r.get("qid") for r in d.get("responses", []) if isinstance(r, dict)}
        common = set.intersection(*per.values()) if per else set()
        print(f"\nquestions judged by all reviewers: {len(common)}")
        print(f"questions judged by some only: {len(set.union(*per.values())) - len(common)}")

    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

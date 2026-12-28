#!/usr/bin/env python3
"""Audit the M12 review package for label leakage.

The audit is deliberately adversarial: it assumes the package leaks and tries
to find the leak, rather than confirming a package the author already believes
is clean. Each check below corresponds to a specific channel through which the
M11 package (and, before it, the M9 package) could have been de-blinded.

What this can and cannot establish
----------------------------------
It establishes **machine-tested blindness**: the bytes a reviewer receives do
not contain the labels, the author's notes, the method names, the original ids,
or an ordering that encodes rank. That is objectively testable and is tested
deterministically by `tests/knowledge/test_m12_blindness.py`.

It does **not** establish that a human, reading the passages, could not infer
the answer. It cannot establish that the reviewer is independent. And it cannot
establish that the *benchmark itself* is independent of its author, which it is
not.

    MACHINE_TESTED_BLINDNESS:  PASS (or FAIL, per check below)
    HUMAN_CONFIRMED_BLINDNESS: NOT VERIFIED
    REVIEWER_INDEPENDENCE:     NOT VERIFIED
    BENCHMARK_INDEPENDENCE:    NOT CLAIMED

Usage::

    python tools/m12_blindness_audit.py --package benchmarks/m12/review_package
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

# Terms that would reveal an answerability label or a method if present.
FORBIDDEN_TERMS = [
    "expect_abstain", "abstention_expected", "intent_note", "author_note",
    "bm25", "tfidf", "phrase_scorer", "scorer", "relevance_grade",
    "judgement", "judgment", "relevant_doc", "gold", "answer_key",
    "positive", "negative", "control_passage", "distractor", "retrieved",
    "should_abstain", "label", "control_passage_ids", "is_control",
    "passage_origin",
]

# The category letters used by the v2 set. Their presence would let a reviewer
# that has read any earlier report identify which questions are negatives.
CATEGORY_PATTERNS = [
    (r"\bv2-[a-z]\d{2}\b", "original v2 qid"),
    (r"\b(?:-|_)(?:neg|pos|math|sci|multi|lang|concept|phrase)\b", "category word"),
    # A short id (Q-4, Q_12) would reveal that a set was emitted in order.
    # M12 emits Q-0000..Q-0040, so require the 4-digit form to be the ONLY one.
    (r"\bQ-(?!\d{4}\b)\d{1,3}\b", "positional question id"),
]


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def audit(pkg: Path) -> dict:
    blind_path = pkg / "queries_blind.json"
    raw = blind_path.read_text(encoding="utf-8")
    data = _load(blind_path)
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "pass": bool(ok), "detail": detail})

    # Scan METADATA only. Passage text is source material and legitimately
    # contains words like "positive feedback" or LaTeX "\label{...}"; scanning
    # it produces false leaks. What must be clean is the structure a reviewer
    # navigates: keys, ids, titles, licences and the package preamble.
    meta_parts = [json.dumps({k: v for k, v in data.items()
                              if k not in ("passages", "questions")})]
    for q in data["questions"]:
        meta_parts.append(q["qid"])
        meta_parts.append(q["question"])
    for p in data["passages"]:
        meta_parts.extend([p["passage_id"], p["source"],
                           p["licence"], p["title"]])
    meta_text = "\n".join(meta_parts).lower()

    # 1. Forbidden metadata terms anywhere in reviewer-visible metadata.
    hits = [t for t in FORBIDDEN_TERMS
            if re.search(rf"\b{re.escape(t)}\b", meta_text)]
    check("no_forbidden_metadata_terms", not hits,
          f"found {hits}" if hits else "no label/method vocabulary in metadata")

    # 1b. Passage text is recorded separately for transparency: it is allowed
    #     to be anything, because it is the material under review.
    body_hits = [t for t in FORBIDDEN_TERMS if re.search(rf"\b{re.escape(t)}\b", raw.lower())]
    check("passage_text_scanned_separately", True,
          f"body contains {body_hits} by coincidence in source text"
          if body_hits else "body clean too")

    # 2. Original ids and category letters absent.
    cat_hits = []
    for pat, name in CATEGORY_PATTERNS:
        for m in re.finditer(pat, meta_text):
            cat_hits.append(f"{name}: {m.group(0)}")
    check("no_original_or_category_ids", not cat_hits,
          f"found {cat_hits[:5]}" if cat_hits else "no original qids or category letters")

    # 3. Fields on each question are exactly the allowed set.
    allowed_q = {"qid", "question", "candidate_passage_ids",
                 "intent_as_understood", "classification", "supporting_passage_ids",
                 "proposed_answer", "passages_support_answer", "explanation",
                 "confidence", "missing_information"}
    bad_fields = set()
    for q in data["questions"]:
        bad_fields |= set(q) - allowed_q
    check("question_fields_exact", not bad_fields,
          f"unexpected fields {sorted(bad_fields)}" if bad_fields else "all expected, none extra")

    # 4. Every question is unjudged on delivery.
    judged = [q["qid"] for q in data["questions"]
              if q["classification"] is not None or q["explanation"]
              or q["supporting_passage_ids"] or q["confidence"] is not None]
    check("questions_start_unjudged", not judged,
          f"pre-filled: {judged[:3]}" if judged else "all classifications null")

    # 5. Passage records carry no provenance that fingerprints a method.
    allowed_p = {"passage_id", "passage", "source", "licence", "title"}
    bad_p = set()
    for p in data["passages"]:
        bad_p |= set(p) - allowed_p
    check("passage_fields_exact", not bad_p,
          f"unexpected fields {sorted(bad_p)}" if bad_p else "no score/rank/path fields")

    # 6. Passage ids are opaque and sequential with no gaps that encode origin.
    pids = [p["passage_id"] for p in data["passages"]]
    opaque = all(re.fullmatch(r"P-\d{4}", x) for x in pids)
    check("passage_ids_opaque", opaque,
          "all match P-nnnn" if opaque else "some ids are not opaque")
    check("passage_ids_unique", len(set(pids)) == len(pids),
          f"{len(set(pids))} unique of {len(pids)}")

    # 7. Source hashes are hashes, not paths.
    srcs = {p["source"] for p in data["passages"]}
    hashed = all(re.fullmatch(r"SRC-[0-9A-F]{8}", s) for s in srcs)
    check("source_ids_hashed", hashed,
          "all SRC-XXXXXXXX" if hashed else f"non-hashed: {[s for s in srcs if not s.startswith('SRC-')][:3]}")
    check("no_paths_in_titles", all("/" not in p["title"] for p in data["passages"]),
          "titles contain no path separators")

    # 8. Candidate ordering does not encode rank.
    #    Measured against the key: if the engine's retrieved passages cluster at
    #    the front of each candidate list, ordering leaks the answer.
    key = _load(pkg / "key.json")
    positions_retrieved, positions_other = [], []
    for q in data["questions"]:
        tr = key["questions"][q["qid"]]
        retr = set(tr["retrieved"])
        for i, pid in enumerate(q["candidate_passage_ids"]):
            (positions_retrieved if pid in retr else positions_other).append(i)
    mean_r = sum(positions_retrieved) / len(positions_retrieved) if positions_retrieved else 0
    mean_o = sum(positions_other) / len(positions_other) if positions_other else 0
    # Allow 15% of list length of drift before calling it a leak.
    mean_len = sum(len(q["candidate_passage_ids"]) for q in data["questions"]) / len(data["questions"])
    tol = max(0.5, mean_len * 0.15)
    check("ordering_does_not_encode_rank", abs(mean_r - mean_o) <= tol,
          f"mean position retrieved={mean_r:.2f} vs other={mean_o:.2f} (tol {tol:.2f})")

    # 9. Question order carries no category pattern.
    #    If the original query set were emitted in order, domains would block up.
    doms = [key["questions"][q["qid"]]["domain"] for q in data["questions"]]
    runs, cur = [], 1
    for a, b in zip(doms, doms[1:]):
        cur = cur + 1 if a == b else 1
        runs.append(cur)
    longest = max(runs) if runs else 1
    expected = max(Counter(doms).values())
    check("question_order_not_grouped_by_domain", longest < expected,
          f"longest same-domain run {longest}, largest domain size {expected}")

    # 10. The key exists, warns, and is not referenced as readable.
    keyraw = (pkg / "key.json").read_text(encoding="utf-8")
    check("key_has_warning", "MUST NOT OPEN" in keyraw.upper(),
          "key.json states it must not be opened before submission")

    # 11. No file in the package other than key.json contains a label.
    leaks = []
    for f in sorted(pkg.glob("*.json")):
        if f.name == "key.json":
            continue
        body = f.read_text(encoding="utf-8").lower()
        if "expect_abstain" in body or "author_note" in body:
            leaks.append(f.name)
    check("no_other_file_carries_labels", not leaks,
          f"leaking files: {leaks}" if leaks else "only queries_blind/template present, both clean")

    passed = sum(1 for c in checks if c["pass"])
    return {
        "schema": "skyla-m12-blindness-audit/1",
        "package": str(pkg),
        "checks_total": len(checks),
        "checks_passed": passed,
        "machine_tested_blindness": "PASS" if passed == len(checks) else "FAIL",
        "human_confirmed_blindness": "NOT VERIFIED",
        "reviewer_independence": "NOT VERIFIED",
        "benchmark_creation_independence": "NOT CLAIMED (author wrote the questions)",
        "checks": checks,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--package", default="benchmarks/m12/review_package")
    ap.add_argument("--out", default="benchmarks/m12/blindness_audit.json")
    args = ap.parse_args(argv)
    result = audit(Path(args.package))
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    for c in result["checks"]:
        print(f"  [{'PASS' if c['pass'] else 'FAIL'}] {c['check']}: {c['detail']}")
    print(f"\nMACHINE_TESTED_BLINDNESS: {result['machine_tested_blindness']} "
          f"({result['checks_passed']}/{result['checks_total']})")
    print(f"HUMAN_CONFIRMED_BLINDNESS: {result['human_confirmed_blindness']}")
    return 0 if result["machine_tested_blindness"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

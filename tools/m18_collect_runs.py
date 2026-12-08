"""Merge every completed run on disk into `benchmarks/m18/volume/results.json`.

The volume study and the exposure sweep each write their own run when they finish, but
a long sweep leaves completed runs on disk that are not yet in the aggregate. That makes
the repository temporarily inconsistent: checkpoints exist that `results.json` does not
describe, and `skyla.m18.verify` cannot then prove the checkpoint belongs to a reported
result.

This tool scans `benchmarks/m18/volume/*/run.json` and reconciles the aggregate, so a
commit is never half a milestone. It only ever **adds** runs; it never rewrites or drops
a recorded result.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VOL = ROOT / "benchmarks/m18/volume"


def main() -> int:
    agg_path = VOL / "results.json"
    agg = json.loads(agg_path.read_text()) if agg_path.exists() else {
        "schema": "m18-volume-study-v1", "runs": []}

    have = {(r["label"], r["seed"]) for r in agg["runs"]}
    added = []
    for run_json in sorted(VOL.glob("*/run.json")):
        r = json.loads(run_json.read_text())
        key = (r["label"], r["seed"])
        if key in have:
            continue
        # A run is only complete if its checkpoint and curve are both present.
        d = run_json.parent
        if not (d / "final.json").exists() or not (d / "curve.jsonl").exists():
            print(f"  skip incomplete: {r['label']}")
            continue
        agg["runs"].append(r)
        have.add(key)
        added.append(r["label"])

    if added:
        agg["runs"].sort(key=lambda r: (r["label"][0], r.get("tokens_trained", 0)))
        agg["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        agg_path.write_text(json.dumps(agg, indent=1))

    print(f"aggregate now holds {len(agg['runs'])} runs; added {len(added)}: {added}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

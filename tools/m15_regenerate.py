"""Regenerate M15 checkpoint payloads from the recorded run specifications.

The weight binaries are not committed. Each run's `run.json` records everything
needed to recreate them: configuration, seed, token budget, batch size, learning
rate, warmup fraction and the milestone list. Training is deterministic
(`test_run_is_reproducible_across_processes` asserts bit-identical weights for the
same seed and spec), so regenerating a checkpoint reproduces its recorded
`weights_sha256` exactly or the regeneration has failed.

Usage:
    python tools/m15_regenerate.py --run large-s1-5000k
    python tools/m15_regenerate.py --all          # ~6.2 hours
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native.train_kernel import load_weights

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "benchmarks/m15/runs"


def verify(run_dir: Path) -> dict:
    """Check every committed header against the payload on disk."""
    out = {}
    for header_path in sorted(run_dir.glob("*.json")):
        try:
            header = json.loads(header_path.read_text())
        except json.JSONDecodeError:
            continue
        if header.get("format") != "skyla-flat-f64-v1":
            continue
        if not header_path.with_suffix(".f64").exists():
            out[header_path.name] = "MISSING PAYLOAD"
            continue
        k = load_weights(header_path)
        ok = k.weights_sha256() == header["weights_sha256"]
        out[header_path.name] = "OK" if ok else "HASH MISMATCH"
        k.close()
    return out


def regenerate(run_id: str, force: bool = False) -> dict:
    run_json = RUNS / run_id / "run.json"
    run = json.loads(run_json.read_text())
    spec = run["spec"]
    present = list((RUNS / run_id).glob("*.f64"))
    if present and not force:
        return {"run_id": run_id, "status": "present", "files": len(present)}

    # Import here so --verify does not require a compiler.
    sys.path.insert(0, str(ROOT / "tools"))
    import m15_run_experiment as exp

    marks = sorted(int(t) for t in run["milestones"])
    exp.run_one(
        run["config"], run["seed"], run["tokens_processed"],
        batch_size=spec["batch_size"], lr=spec["lr"],
        warmup_frac=spec["warmup"] / spec["steps"], milestones=marks)
    return {"run_id": run_id, "status": "regenerated"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if args.verify or (not args.run and not args.all):
        bad = 0
        for run_dir in sorted(p for p in RUNS.iterdir() if p.is_dir()):
            res = verify(run_dir)
            counts = {}
            for v in res.values():
                counts[v] = counts.get(v, 0) + 1
            print(f"{run_dir.name:20s} {counts}")
            bad += sum(v for kk, v in counts.items() if kk != "OK")
        return 1 if bad else 0

    if args.all:
        for run_dir in sorted(p for p in RUNS.iterdir() if p.is_dir()):
            print(regenerate(run_dir.name, force=args.force))
    else:
        print(regenerate(args.run, force=args.force))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

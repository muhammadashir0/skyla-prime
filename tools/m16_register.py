"""M16: register every tokenizer and model arm with honest statuses.

The registry enforces that new records start EXPERIMENTAL and that any move to
EVALUATED goes through promote() with a reason. No M16 candidate is APPROVED:
the brief forbids approving on loss alone and requires independently verified
acceptance criteria that M16 does not have.

Usage: python tools/m16_register.py [--dry-run]
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native.registry import ModelRegistry

REG = Path("skyla/native/checkpoints/registry.json")


def weight_hashes(arm: str) -> list[str]:
    out = []
    for f in sorted(glob.glob(f"benchmarks/m16/runs/{arm}-s*/final.json")):
        out.append(json.loads(Path(f).read_text())["weights_sha256"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    results = json.loads(Path("docs/m16/M16_RESULTS.json").read_text())
    aud = json.loads(Path("docs/m16/M16_TOKENIZER_AUDIT.json").read_text())
    base = json.loads(Path("docs/m16/M16_BASELINE_MANIFEST.json").read_text())
    exp = json.loads(Path("docs/m16/M16_EXPERIMENT_MANIFEST.json").read_text())
    gen = {json.loads(Path(f).read_text())["arm"]: f
           for f in glob.glob("benchmarks/m16/generation/*.json")}

    reg = ModelRegistry(REG)
    now = datetime.now(timezone.utc).isoformat()
    n_new = 0
    for arm, a in results["arms"].items():
        tok = aud["tokenizers"][arm]
        for wh in weight_hashes(arm)[:1]:      # one record per arm, not per seed
            if wh in reg.records:
                continue
            rec = {
                "model_id": f"skyla-native-m16-{arm}",
                "version": "m16",
                "tokenizer_version": arm,
                "architecture_version": f"native-d{a['architecture']['d']}"
                                        f"-L{a['architecture']['L']}"
                                        f"-ctx{a['architecture']['T']}-V{a['vocab_size']}",
                "parameters": a["parameters"]["total"],
                "tokenizer_fingerprint": tok["fingerprint"],
                "dataset_id": "m14-corpus-v7 (unchanged)",
                "dataset_fingerprint": base["corpus"]["fingerprint"],
                "split_fingerprint": exp["split_fingerprint"],
                "seed": a["seeds"][0],
                "steps": a["optimizer_updates"],
                "optimizer": "SGD momentum 0.9, clip 1.0",
                "scheduler": "cosine, 2% warmup, min_lr_ratio 0.1",
                "duration_s": a["wall_clock_s"][0],
                "environment": "2 vCPU Xeon @2.6GHz, no GPU, SKYLA C kernel",
                "weights_sha256": wh,
                "created_at": now,
                "status": "EXPERIMENTAL",
                "experiment_id": f"m16-{arm}",
                "parent_milestone": "M16",
                "seeds_total": a["n_seeds"],
                "exposure_bytes": a["exposure_bytes"],
                "tokens_consumed": a["tokens_consumed"],
                "eval": {"val_loss_per_token": a["val_loss_per_token"]},
                "generation_audit": gen.get(arm),
                "known_limitations": [
                    "one pass over 3MB of train text; not converged",
                    "generation degenerate in every arm",
                    ("only 2 seeds: PRELIMINARY" if a["n_seeds"] < 3 else "3 seeds"),
                ],
            }
            if not args.dry_run:
                reg.register(rec)
                reg.promote(wh, "EVALUATED", approver="m16_register.py",
                            reason=("scored on held-out val by tools/m16_report_data.py; "
                                    "generation audited by tools/m16_generate.py"))
            n_new += 1

    reg = ModelRegistry(REG) if not args.dry_run else reg
    counts: dict[str, int] = {}
    for r in reg.records.values():
        counts[r.get("status")] = counts.get(r.get("status"), 0) + 1
    print(f"new M16 arm records: {n_new}")
    print(f"registry records: {len(reg.records)}  statuses: {counts}")
    print(f"APPROVED: {counts.get('APPROVED', 0)} (must be 0 for M16 candidates)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

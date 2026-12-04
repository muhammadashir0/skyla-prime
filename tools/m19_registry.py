"""M19 §16: build the experiment registry from the run records.

Every run that exists on disk gets an entry with its full provenance and an explicit state.
The state is derived from the records, not typed by hand, so a run cannot be quietly
promoted. Approval is deliberately NOT derivable from any metric in this file: `state` can
reach APPROVED only if a human-eval record exists, and none does.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRAJ = ROOT / "benchmarks/m19/trajectory"
M17 = ROOT / "benchmarks/m17/runs/lvl4-english"
DOCS_GEN = ROOT / "docs/m19"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="docs/m19/M19_EXPERIMENT_REGISTRY.json")
    a = ap.parse_args(argv)

    experiments = []

    # --- the inherited M17 checkpoint, included so M19 numbers have a parent
    run = json.loads((M17 / "run.json").read_text())
    experiments.append({
        "id": "M17-L4-EN",
        "parent": None,
        "state": "EVALUATED",
        "role": "inherited champion checkpoint, the object M19 tries to beat",
        "architecture": "d64 L3 heads4 ctx128 vocab512",
        "parameters": 224320,
        "tokenizer": "nvtok-v1",
        "corpus_fingerprint": "1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189",
        "seed": run.get("seed"),
        "optimizer": "SGD + momentum 0.9, clip 1.0, no weight decay, float64",
        "lr": 0.02,
        "schedule": "cosine, warmup 100, min_lr_ratio 0.05, horizon = 11718 (its own run)",
        "tokens": run.get("tokens"),
        "updates": run.get("steps"),
        "weights_sha256": run.get("weights_sha256"),
        "validation": {"in_distribution_bits": 5.6683, "bigram_bits": 5.8051,
                       "delta": 0.1368, "ci95": [0.0992, 0.2267], "verdict": "MODEL_WINS"},
        "held_out_test": {"delta": 0.0565, "ci95": [-0.0464, 0.0984],
                          "verdict": "INDISTINGUISHABLE"},
        "generation_audit": "docs/m19/M19_GENERATION_AUDIT.json (included as a checkpoint)",
        "human_eval_status": "NOT_PERFORMED",
        "known_limitations": [
            "loses to the bigram on dialogue in every population (val -0.3052, test -0.7572, OOD -3.1156)",
            "greedy decoding degenerates into 'coure the coure'",
            "no CJK coverage",
        ],
        "approval_evidence": [],
    })

    # --- every M19 trajectory run
    for d in sorted(TRAJ.iterdir()):
        if not (d / "config.json").exists():
            continue
        cfg = json.loads((d / "config.json").read_text())
        tj_p = d / "trajectory.json"
        e = {
            "id": f"M19-{d.name}",
            "parent": None,
            "state": "INCOMPLETE",
            "role": ("LR screening point" if cfg["horizon"] == 2148
                     else "full-horizon trajectory"),
            "architecture": f"d{cfg['arch']['d']} L{cfg['arch']['L']} "
                            f"ctx{cfg['arch']['T']} vocab{cfg['arch']['V']}",
            "parameters": 224320,
            "tokenizer": cfg["tokenizer"],
            "corpus_fingerprint": cfg["corpus_fingerprint"],
            "seed": cfg["seed"],
            "optimizer": f"SGD + momentum {cfg['momentum']}, clip 1.0, "
                         f"weight decay {cfg['weight_decay']}, float64",
            "lr": cfg["lr"],
            "schedule": f"cosine, warmup {cfg['warmup']}, "
                        f"min_lr_ratio {cfg['min_lr_ratio']}, horizon {cfg['horizon']}",
            "updates": cfg["horizon"],
            "tokens": cfg["train_tokens"],
            "config_sha256": sha(d / "config.json"),
            "human_eval_status": "NOT_PERFORMED",
            "approval_evidence": [],
        }
        if not tj_p.exists():
            e["known_limitations"] = ["run did not complete; no trajectory record"]
            experiments.append(e)
            continue
        tj = json.loads(tj_p.read_text())
        ckpts = tj["checkpoints"]
        e["checkpoints"] = [{
            "step": c["step"], "tokens": c["tokens"],
            "in_distribution_bits": c["in_distribution"]["model_bpb"],
            "delta_vs_bigram": c["in_distribution"]["delta_bits"],
            "ci95": c["in_distribution"]["bootstrap"]["ci95"],
            "verdict": c["in_distribution"]["verdict"],
            "weights_sha256_prefix": c["weights_sha256"][:16],
            "by_source_delta": {k: v["delta"] for k, v in
                                c["in_distribution"]["by_source"].items()},
        } for c in ckpts]
        best = min(ckpts, key=lambda c: c["in_distribution"]["model_bpb"])
        e["best_checkpoint"] = {
            "step": best["step"],
            "in_distribution_bits": best["in_distribution"]["model_bpb"],
            "delta_vs_bigram": best["in_distribution"]["delta_bits"],
            "verdict": best["in_distribution"]["verdict"],
        }
        e["state"] = "EVALUATED"
        # State logic: a checkpoint could only be APPROVED with a human review on record,
        # and no human review exists anywhere in M19. This is deliberate, and it is why
        # no entry in this registry is APPROVED.
        lims = []
        if best["in_distribution"]["verdict"] == "BASELINE_WINS":
            lims.append("does not beat the token bigram on held-out in-distribution text")
        losers = [k for k, v in best["in_distribution"]["by_source"].items() if v["delta"] < 0]
        if losers:
            lims.append(f"loses to the bigram on: {', '.join(sorted(losers))}")
        # E1 (found in M20 preflight): "unverified" was wrong. The M19 generation audit
        # MEASURED pseudo-English at all four sampling configurations. That is a G6 FAIL.
        # A registry that records a measured failure as merely unverified understates it.
        if (DOCS_GEN / "M19_GENERATION_AUDIT.md").exists():
            lims.append("generation is measured pseudo-English at every sampling "
                        "configuration (M19 G6 FAIL), not merely unverified")
        else:
            lims.append("generation quality unverified (audit artifact absent)")
        lims.append("human review not performed")
        e["known_limitations"] = lims
        experiments.append(e)

    approved = [e for e in experiments if e["state"] == "APPROVED"]
    out = {
        "schema": "m19-experiment-registry-v1",
        "states_used": ["EVALUATED", "REJECTED", "INCOMPLETE", "APPROVED"],
        "approval_rule": "APPROVED requires a completed human review AND a held-out "
                         "victory across paired seeds AND verified checkpoint restore. "
                         "Loss alone can never produce APPROVED, and no entry here is "
                         "APPROVED because no human review was performed.",
        "research_vs_production": {
            "research_approved": [e["id"] for e in experiments
                                  if e["state"] == "EVALUATED"],
            "production_approved": [e["id"] for e in approved],
            "note": "research approval means 'this result is usable as evidence'. It is not "
                    "production approval, and none of these models is production-approved.",
        },
        "n_experiments": len(experiments),
        "n_approved": len(approved),
        "experiments": experiments,
    }
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(f"wrote {a.out}: {len(experiments)} experiments, {len(approved)} approved")
    for e in experiments:
        b = e.get("best_checkpoint")
        print(f"  {e['id']:26s} {e['state']:10s} " +
              (f"{b['in_distribution_bits']:.4f} bits {b['verdict']}" if b else "-"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""M25 Phase C: the loss-mask objective comparison on the two-pair retrieval task.

Every row of the output varies exactly one principal variable against a paired control:
  mask    answer-only vs all-position (the M24 feature)
  map     memorised key->value table vs a fresh random map per episode
          (the difference between "learn a lookup table" and "learn to retrieve")
  budget  a matched-steps control and a matched-token-exposure control, because answer-only
          concentrates the same total loss on one position and therefore takes a larger step
          at that position

Everything else is held fixed: architecture, vocabulary, data generator, episode ordering
(seeded), optimiser, lr, batch, clip, and evaluation procedure.

Writes JSON to docs/m25/data/ so no number in the report has to be retyped.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import (EpisodeRun, accuracy, correct_prob,
                                        train_episodes)
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m25.retrieval_v2 import (all_query_independent, build, fingerprint,
                                    split_plan, uniform_chance)

OUT = ROOT / "docs/m25/data"
OUT.mkdir(parents=True, exist_ok=True)
D, L, CTX = 64, 2, 6


def evaluate(k, episodes):
    return {
        "n": len(episodes),
        "acc": accuracy(k, episodes),
        "prob": sum(correct_prob(k, e) for e in episodes) / len(episodes),
        "loss": sum(-__import__("math").log(max(correct_prob(k, e), 1e-12))
                    for e in episodes) / len(episodes),
    }


def run(tag, train_split, test_splits, mask, steps, seed, plan, lr=0.05, batch=32):
    tr = build(train_split, 2000, 1000 + seed, **plan[train_split])
    k = NativeKernel(512, D, L, CTX)
    init_kernel_weights(k, seed=seed)
    spec = EpisodeRun(steps=steps, batch=batch, lr=lr, seed=seed, mask=mask)
    r = train_episodes(k, tr, spec)
    row = {"tag": tag, "seed": seed, "mask": mask, "steps": steps, "batch": batch,
           "train_split": train_split, "secs": round(r["seconds"], 1),
           "loss_curve": [round(h["train_loss"], 4) for h in r["history"][::max(1, steps // 8)]],
           "final_train_loss": r["history"][-1]["train_loss"],
           "grad": {k2: v for k2, v in r["history"][-1].items()
                    if k2 not in ("step", "train_loss", "grad_norm", "lr")},
           "splits": {}}
    for s in test_splits:
        te = build(s, 600, 777, **plan[s])
        row["splits"][s] = evaluate(k, te)
    print(f"{tag:<34} {mask:<7} {steps:>5} | " + "  ".join(
        f"{s}={row['splits'][s]['acc']:.3f}" for s in test_splits), flush=True)
    return row


def main():
    plan, _ = split_plan()
    rows = []
    print(f"two-pair retrieval, d={D} L={L} ctx={CTX} batch=32 lr=0.05")
    ref = build("A_novel", 600, 777)
    print(f"A_novel floor: uniform {uniform_chance(ref):.3f}, "
          f"best query-independent {all_query_independent(ref)['best']:.3f}")
    print(f"split fingerprints: " + ", ".join(
        f"{s}={fingerprint(build(s, 200, 77, **plan[s]))}" for s in plan))
    print()

    # Pilot: one seed, both objectives, both maps, at a budget where the easier task T1c
    # had already converged (2000 steps at this architecture).
    for train_split, label in (("memorized", "memorised map"), ("A_novel", "random map")):
        for mask in ("all", "answer"):
            rows.append(run(f"seed1 {label}", train_split,
                            ["memorized", "A_novel", "B_unseen_keys", "C_unseen_vals"],
                            mask, 2000, 1, plan))

    (OUT / "phaseC_pilot.json").write_text(json.dumps(rows, indent=1))
    print(f"\nwrote {OUT / 'phaseC_pilot.json'}")


if __name__ == "__main__":
    main()

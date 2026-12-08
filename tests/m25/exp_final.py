"""M25: three-seed confirmation of the headline comparison, with paired statistics.

The brief requires three independent seeds before any claim, and a paired comparison against
the strongest relevant baseline. This script produces both.

Design
------
Nine runs, one principal variable per contrast, everything else fixed (d=64, L=2, ctx=6,
batch 32, lr 0.05, 4000 steps, identical episode generators and evaluation sets):

  contrast 1  mask: answer-only vs all-position, on the random-map task
  contrast 2  map:  random map (A_novel) vs memorised map, both answer-only

Contrast 1 is paired by seed: seeds 1,2,3 are run under both objectives with the same data.
Contrast 2 is paired by seed in the same way.

Reported per split: n, accuracy, correct-answer probability, loss. Every split is scored with
its own floor — `uniform_chance` (1/n_pairs, computed per episode) and the empirically measured
best query-independent strategy. Nothing is pooled into a single headline number.
"""
from __future__ import annotations

import json
import math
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

D, L, CTX, STEPS, BATCH, LR = 64, 2, 6, 4000, 32, 0.05
SPLITS = ["memorized", "A_novel", "B_unseen_keys", "C_unseen_vals", "D_permutation"]
TRAIN_KEY = {"A_novel": "A_novel_train", "memorized": "memorized"}


def score(k, eps):
    n = len(eps)
    probs = [correct_prob(k, e) for e in eps]
    return {"n": n, "acc": accuracy(k, eps), "prob": sum(probs) / n,
            "loss": sum(-math.log(max(p, 1e-12)) for p in probs) / n}


def main():
    plan, _ = split_plan()
    test = {s: build(s, 600, 777, **plan[s]) for s in SPLITS}
    floors = {s: {"uniform": uniform_chance(test[s]),
                  "query_independent": all_query_independent(test[s])} for s in SPLITS}
    print("floors (measured, not assumed):")
    for s in SPLITS:
        q = floors[s]["query_independent"]
        print(f"  {s:<15} uniform={floors[s]['uniform']:.3f} "
              f"best_QD={q['best']:.3f} ({max((x for x in q if x not in ('best','uniform')), key=lambda x: q[x])})")
    print("fingerprints: " + ", ".join(
        f"{s}={fingerprint(build(s, 200, 77, **plan[s]))}" for s in SPLITS))

    runs = []
    for train_split in ("A_novel", "memorized"):
        for mask in ("all", "answer"):
            for seed in (1, 2, 3):
                # Train on the declared training splits: A_novel trains on the COMPLEMENT of
                # the withheld bindings, so the held-out bindings are genuinely unseen.
                tr = build(TRAIN_KEY[train_split], 2000, 1000 + seed,
                           **plan[TRAIN_KEY[train_split]])
                k = NativeKernel(512, D, L, CTX)
                init_kernel_weights(k, seed=seed)
                r = train_episodes(k, tr, EpisodeRun(steps=STEPS, batch=BATCH, lr=LR,
                                                    seed=seed, mask=mask))
                rec = {"train_split": train_split, "mask": mask, "seed": seed,
                       "steps": STEPS, "secs": round(r["seconds"], 1),
                       "final_train_loss": r["history"][-1]["train_loss"],
                       "grad": {kk: vv for kk, vv in r["history"][-1].items()
                                if kk not in ("step", "train_loss", "grad_norm", "lr")},
                       "splits": {s: score(k, test[s]) for s in SPLITS}}
                runs.append(rec)
                print(f"  {train_split:<10} {mask:<7} seed{seed} "
                      f"train={rec['final_train_loss']:.3f} " + " ".join(
                          f"{s.split('_')[0]}={rec['splits'][s]['acc']:.3f}" for s in SPLITS),
                      flush=True)

    # Paired statistics: same seeds, two conditions.
    def paired(cond_a, cond_b, split):
        a = [r["splits"][split]["acc"] for r in runs
             if (r["train_split"], r["mask"]) == cond_a]
        b = [r["splits"][split]["acc"] for r in runs
             if (r["train_split"], r["mask"]) == cond_b]
        diff = [x - y for x, y in zip(a, b)]
        return {"a": a, "b": b, "mean_a": statistics.mean(a), "mean_b": statistics.mean(b),
                "mean_diff": statistics.mean(diff),
                "sd_diff": statistics.stdev(diff) if len(diff) > 1 else 0.0,
                "sd_a": statistics.stdev(a) if len(a) > 1 else 0.0,
                "sd_b": statistics.stdev(b) if len(b) > 1 else 0.0}

    stats = {
        "mask_effect_on_A_novel": paired(("A_novel", "answer"), ("A_novel", "all"), "A_novel"),
        "mask_effect_on_C_unseen_vals": paired(("A_novel", "answer"), ("A_novel", "all"),
                                               "C_unseen_vals"),
        "map_effect_on_A_novel": paired(("memorized", "answer"), ("A_novel", "answer"),
                                        "A_novel"),
        "map_effect_on_memorized": paired(("memorized", "answer"), ("A_novel", "answer"),
                                          "memorized"),
    }
    print("\npaired contrasts (same seeds):")
    for name, s in stats.items():
        print(f"  {name:<30} {s['mean_a']:.3f} vs {s['mean_b']:.3f}  "
              f"diff={s['mean_diff']:+.3f} (sd {s['sd_diff']:.3f})")

    # Gate 2 evaluation on the primary split, against the strongest baseline.
    prim = [r for r in runs if (r["train_split"], r["mask"]) == ("A_novel", "answer")]
    accs = [r["splits"]["A_novel"]["acc"] for r in prim]
    floor = floors["A_novel"]["query_independent"]["best"]
    lo = statistics.mean(accs) - 2.92 * statistics.stdev(accs) / math.sqrt(len(accs))
    print(f"\nGate 2 primary check (A_novel, answer-only, n=3 seeds):")
    print(f"  mean acc {statistics.mean(accs):.3f}  (min {min(accs):.3f}, max {max(accs):.3f})")
    print(f"  lowest 95% bound {lo:.3f} vs strongest query-independent baseline {floor:.3f}")
    print(f"  verdict: {'PASSES' if lo > floor else 'FAILS'} the above-baseline requirement")

    out = {"config": {"d": D, "L": L, "ctx": CTX, "steps": STEPS, "batch": BATCH, "lr": LR},
           "floors": floors, "runs": runs, "paired": stats,
           "gate2": {"mean": statistics.mean(accs), "sd": statistics.stdev(accs),
                     "low95": lo, "baseline": floor}}
    (OUT / "phaseC_3seed.json").write_text(json.dumps(out, indent=1))
    print(f"\nwrote {OUT / 'phaseC_3seed.json'}")


if __name__ == "__main__":
    main()

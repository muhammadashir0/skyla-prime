"""M26 Phase D: behavioural + causal-intervention checks on the learnable blocks (A and B).

Tasks A and B reach 1.000 accuracy; C (0.095 curr / 0.150 direct) and D (0.145 curr / 0.070 direct)
do not learn. We therefore test the mechanism on A and B:
  1. Counterfactual sensitivity on A: flip the copied symbol X -> X' != X; does output flip to X'?
  2. Counterfactual sensitivity on B: flip only the immediately preceding token D -> D' != D
     (keeping all earlier context fixed); does output flip to D'?
  3. Causal distraction/corruption on B: replace an *earlier* context token (not the immediately
     preceding one) with another symbol; does accuracy remain 1.000?
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, accuracy, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m26.tasks_v1 import TASKS

OUT = ROOT / "docs/m26/data"
OUT.mkdir(parents=True, exist_ok=True)


def argmax_pred(k, seq):
    out = k.forward(seq, want_logits=True)
    logits = out[1] if isinstance(out, tuple) else out
    V = k.V
    last = logits[-1]
    return max(range(V), key=lambda i: last[i])


def main():
    rng = random.Random(777)

    # Task A: train 4000 steps, then counterfactuals
    kA = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(kA, seed=1)
    trA = TASKS["A_identity"](3000, 10)
    train_episodes(kA, trA, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    teA = TASKS["A_identity"](400, 777)
    accA = accuracy(kA, teA)

    cfA_flip = 0
    for ep in teA:
        # ep.seq = [COPY, X]; ep.target = X
        orig = argmax_pred(kA, ep.seq)
        alt_x = ep.target + 1 if ep.target + 1 < 40 else ep.target - 1
        cf_seq = [ep.seq[0], alt_x]
        cf_pred = argmax_pred(kA, cf_seq)
        if orig == ep.target and cf_pred == alt_x:
            cfA_flip += 1

    # Task B: train 4000 steps, then counterfactuals + earlier-token perturbation
    kB = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(kB, seed=1)
    trB = TASKS["B_previous"](3000, 10)
    train_episodes(kB, trB, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    teB = TASKS["B_previous"](400, 777)
    accB = accuracy(kB, teB)

    cfB_flip = 0
    earlier_ok = 0
    earlier_n = 0
    for ep in teB:
        # ep.seq = [t0, ..., t_{m-1}, PREV_TOKEN]; ep.target = t_{m-1}
        orig = argmax_pred(kB, ep.seq)
        alt_d = ep.target + 1 if ep.target + 1 < 40 else ep.target - 1
        cf_seq = list(ep.seq[:-2]) + [alt_d, ep.seq[-1]]
        cf_pred = argmax_pred(kB, cf_seq)
        if orig == ep.target and cf_pred == alt_d:
            cfB_flip += 1

        if len(ep.seq) >= 3:
            earlier_n += 1
            pert = list(ep.seq)
            pert[0] = (pert[0] + 1) if pert[0] + 1 < 40 else (pert[0] - 1)
            if argmax_pred(kB, pert) == ep.target:
                earlier_ok += 1

    res = {
        "A_identity": {
            "heldout_acc": accA,
            "counterfactual_flip_rate": cfA_flip / len(teA),
            "n": len(teA),
        },
        "B_previous": {
            "heldout_acc": accB,
            "counterfactual_flip_rate": cfB_flip / len(teB),
            "earlier_token_perturbation_acc": earlier_ok / max(earlier_n, 1),
            "n": len(teB),
            "n_earlier": earlier_n,
        },
    }
    (OUT / "phaseD_mechanism.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()

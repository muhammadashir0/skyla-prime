"""M27 Phase E: Causal interventions on Task3_short_induction (the 1.000-acc induction model)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, accuracy, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m26.tasks_v1 import task_c

OUT = ROOT / "docs/m27/data"
OUT.mkdir(parents=True, exist_ok=True)


def argmax_pred(k, seq):
    out = k.forward(seq, want_logits=True)
    logits = out[1] if isinstance(out, tuple) else out
    last = logits[-1]
    return max(range(k.V), key=lambda i: last[i])


def main():
    tr = task_c(3000, 10, n_sym=8, max_prefix=2, max_gap=2)
    te = task_c(400, 777, n_sym=8, max_prefix=2, max_gap=2)
    k = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k, seed=1)
    train_episodes(k, tr, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    base_acc = accuracy(k, te)

    cf_cont_flip = 0
    cf_query_change = 0
    for ep in te:
        seq = list(ep.seq)
        a = seq[-1]
        # find first occurrence of a
        idx_a = seq.index(a)
        idx_b = idx_a + 1
        b = seq[idx_b]
        alt_b = b + 1 if b + 1 < 18 else b - 1
        seq_b = list(seq)
        seq_b[idx_b] = alt_b
        if argmax_pred(k, seq_b) == alt_b:
            cf_cont_flip += 1

        alt_a = a + 1 if a + 1 < 18 else a - 1
        seq_a = list(seq)
        seq_a[-1] = alt_a
        if argmax_pred(k, seq_a) != b:
            cf_query_change += 1

    res = {
        "base_acc": base_acc,
        "cf_continuation_flip_rate": cf_cont_flip / len(te),
        "cf_query_change_rate": cf_query_change / len(te),
        "n": len(te),
    }
    (OUT / "phaseE_circuit.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()

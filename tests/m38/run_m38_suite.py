"""M38: Complete 2x2 factorial (init_seed=2, batch_seed=2) + Phase C/D collapse onset."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m33.run_m33_suite import MATCH_0, MATCH_1, build_task_b, logits_last
from tests.m34.run_m34_suite import make_pointer_value_eps
from tests.m37.run_m37_suite import eval_ptr

OUT = ROOT / "docs/m38/data"
OUT.mkdir(parents=True, exist_ok=True)


def trace_run(init_seed: int, batch_seed: int, tr_seq, teB):
    k = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k, seed=init_seed)
    checkpoints = [0, 200, 500, 1000, 2000, 4000]
    traj = []
    # step 0
    ev0 = eval_ptr(k, teB)
    # initial logit margin on teB[:50]
    margins = [logits_last(k, ep.seq)[MATCH_0] - logits_last(k, ep.seq)[MATCH_1] for ep in teB[:50]]
    ev0["step"] = 0
    ev0["mean_m0_minus_m1_logit"] = sum(margins) / len(margins)
    traj.append(ev0)
    print(f"init={init_seed} batch={batch_seed} step=0 acc={ev0['acc']:.4f} bal={ev0['bal_acc']:.4f} margin={ev0['mean_m0_minus_m1_logit']:.4f}", flush=True)

    done = 0
    for target_step in checkpoints[1:]:
        delta = target_step - done
        r = train_episodes(k, tr_seq, EpisodeRun(steps=delta, batch=8, lr=0.05, seed=batch_seed + done, mask="answer"))
        done = target_step
        ev = eval_ptr(k, teB)
        ev["step"] = target_step
        ev["loss"] = r["history"][-1]["train_loss"]
        traj.append(ev)
        print(f"init={init_seed} batch={batch_seed} step={target_step} acc={ev['acc']:.4f} bal={ev['bal_acc']:.4f} cm={ev['cm']}", flush=True)
    return traj


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)
    tr_ptr = make_pointer_value_eps(trB)
    tr_seq = trB + tr_ptr

    traj_2_2 = trace_run(2, 2, tr_seq, teB)
    traj_1_1 = trace_run(1, 1, tr_seq, teB)

    res = {
        "factorial_2x2": {
            "init1_batch1_m36": {"acc": 0.7925, "cm": [[172, 37], [46, 145]]},
            "init1_batch2_m37": {"acc": 0.8450, "cm": [[190, 19], [43, 148]]},
            "init2_batch1_m37": {"acc": 0.5225, "cm": [[209, 0], [191, 0]]},
            "init2_batch2_m38": traj_2_2[-1],
        },
        "traj_init2_batch2": traj_2_2,
        "traj_init1_batch1": traj_1_1,
    }
    (OUT / "m38_results.json").write_text(json.dumps(res, indent=1))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()

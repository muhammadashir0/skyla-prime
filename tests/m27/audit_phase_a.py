"""M27 Phase A: Independent audit of Task C and Task D generators, evaluators, and baselines."""
from __future__ import annotations

import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.m26.tasks_v1 import (
    best_absolute_slot,
    check,
    copy_first_baseline,
    copy_last_baseline,
    m25_binding_pools,
    mode_baseline,
    ngram_baseline,
    task_c,
    task_d,
    uniform_chance,
)

OUT = ROOT / "docs/m27/data"
OUT.mkdir(parents=True, exist_ok=True)


def wilson_ci(k: int, n: int, z: float = 1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def audit_task_c():
    tr = task_c(3000, 10)
    te = task_c(1000, 777)
    for e in te:
        check(e, "C_induction")

    max_len = max(len(e.seq) for e in te)
    min_len = min(len(e.seq) for e in te)
    prev_tok_hits = sum(1 for e in te if e.seq[-2] == e.target)

    # Baselines on identical test set
    u = uniform_chance(te, "C_induction")
    slot, slot_acc = best_absolute_slot(te)
    cf = copy_first_baseline(te)
    cl = copy_last_baseline(te)
    prev_acc = prev_tok_hits / len(te)
    mode_acc = mode_baseline(tr, te)
    ng = {n: ngram_baseline(tr, te, n) for n in range(1, 6)}

    # Statistical check on M26's 0.150 (60/400) vs 0.111
    ci_m26 = wilson_ci(60, 400)
    return {
        "n_test": len(te),
        "min_len": min_len,
        "max_len": max_len,
        "prev_token_hits": prev_tok_hits,
        "baselines": {
            "uniform": u,
            "best_fixed_slot": {"slot": slot, "acc": slot_acc},
            "copy_first": cf,
            "copy_last": cl,
            "previous_token": prev_acc,
            "mode": mode_acc,
            "ngram": ng,
        },
        "m26_10k_0.150_wilson_95ci": [round(ci_m26[0], 4), round(ci_m26[1], 4)],
    }


def audit_task_d():
    HELD, TRAIN_B = m25_binding_pools()
    tr = task_d(3000, 10, binding_pool=TRAIN_B)
    te = task_d(1000, 777, binding_pool=HELD)
    for e in te:
        check(e, "D_binding")

    targets = Counter(e.target for e in te)
    u = uniform_chance(te, "D_binding")
    slot, slot_acc = best_absolute_slot(te)
    cf = copy_first_baseline(te)
    cl = copy_last_baseline(te)
    mode_acc = mode_baseline(tr, te)
    ng = {n: ngram_baseline(tr, te, n) for n in range(1, 6)}

    return {
        "n_test": len(te),
        "n_train_bindings": len(TRAIN_B),
        "n_held_bindings": len(HELD),
        "distinct_targets_in_held": sorted(targets.keys()),
        "target_counts": dict(targets),
        "baselines": {
            "uniform": u,
            "best_fixed_slot": {"slot": slot, "acc": slot_acc},
            "copy_first": cf,
            "copy_last": cl,
            "mode": mode_acc,
            "ngram": ng,
        },
        "note": "D_binding targets are only 2 value tokens (binary), so uniform over value pool is 0.500, "
                "but full-vocab (512) argmax can predict non-value tokens (keys/SEP/other) -> acc < 0.500.",
    }


def main():
    res = {"task_c": audit_task_c(), "task_d": audit_task_d()}
    (OUT / "phaseA_audit.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()

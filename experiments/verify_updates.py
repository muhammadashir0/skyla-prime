"""Prove that a run takes exactly `steps` optimizer updates.

The previous schedule performed `steps - 1` updates because the final step's
learning rate was exactly 0. Counting steps in the history cannot detect that,
so this counts changes to the parameters instead: for each step, compare the
parameter fingerprint before and after. A step that changes nothing is not an
update, whatever the loop says.

Run:  python experiments/verify_updates.py
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from skyla.prime.model import (PrimeConfig, init_params,  # noqa: E402
                               params_fingerprint)
from skyla.prime.train import (AdamW, batch_loss_and_grads,  # noqa: E402
                               make_batches)


def run(steps: int, warmup: int, lr: float, denom_extra: int) -> list[bool]:
    """Replay the schedule and record whether each step moved the parameters."""
    cfg = PrimeConfig(vocab_size=128, n_layer=1, n_head=2, n_embd=16,
                      block_size=16)
    params = init_params(cfg, seed=1337)
    opt = AdamW(lr=lr)
    ids = [(i * 7) % 127 + 1 for i in range(400)]
    import random
    rng = random.Random(1337)
    moved = []
    for step in range(1, steps + 1):
        if step <= warmup:
            lr_now = lr * step / max(1, warmup)
        else:
            frac = min(1.0, (step - warmup) / max(1, steps + denom_extra - warmup))
            import math
            lr_now = lr * 0.5 * (1.0 + math.cos(math.pi * frac))
        opt.lr = lr_now
        before = params_fingerprint(cfg, params, 1337)
        batch = make_batches(ids, cfg.block_size, 1, rng, 1)[0]
        _, grads = batch_loss_and_grads(cfg, params, batch)
        opt.step(params, grads)
        moved.append(params_fingerprint(cfg, params, 1337) != before)
    return moved


def main() -> int:
    ok = True
    for label, extra in (("old schedule (denom steps - warmup)", 0),
                         ("fixed schedule (denom steps + 1 - warmup)", 1)):
        for steps in (60, 80):
            moved = run(steps, warmup=6, lr=3e-3, denom_extra=extra)
            n = sum(moved)
            good = n == steps
            if label.startswith("old"):
                good = n == steps - 1  # expected to be short by one
            ok = ok and good
            tail = "".join("U" if m else "." for m in moved[-3:])
            print(f"  {'PASS' if good else 'FAIL'}  {label:42s} "
                  f"steps={steps:3d}  updates={n:3d}  last3={tail}")
    print()
    print("'U' = parameters changed, '.' = forward pass with no update.")
    print("The old schedule must show a trailing '.', the fixed one must not.")
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

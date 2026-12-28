"""M23 §4: the synthetic contextual-learning benchmark, as a reusable harness.

This module is the artefact the next milestone should test a redesign against. It contains
the tasks, the n-gram baselines, and the trainer, with the two methodological traps I hit
already removed:

  * every control task is solvable from LOCAL statistics, so failing it means the harness is
    broken rather than the architecture being interesting;
  * every n-gram baseline back off to a shorter context and answers EVERY example, so it can
    never score itself only on the examples it happened to memorise (which is how my first
    version produced a spurious "100% accuracy" headline).

Run as a script for a full sweep; import for individual tasks::

    python tests/m23/synthetic_benchmark.py
"""
from __future__ import annotations

import json
import math
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skyla.native.kernel import NativeKernel  # noqa: E402
from skyla.native.train_kernel import init_kernel_weights  # noqa: E402

V, SEP, ANS = 512, 259, 300
KEYS = list(range(100, 132))
VALS = list(range(200, 232))
ALPHA = list(range(100, 110))
A_TOK, B_TOK = 110, 111


# ---------------------------------------------------------------------------- tasks
def c1_constant(rng):
    """CONTROL: a fixed symbol follows SEP. Unigram-solvable."""
    return [rng.choice(ALPHA) for _ in range(5)] + [SEP], ANS


def c2_bigram(rng):
    """CONTROL: after A_TOK always comes B_TOK. Bigram-solvable."""
    seq = []
    for _ in range(4):
        seq.append(A_TOK if rng.random() < 0.5 else rng.choice(ALPHA))
        seq.append(B_TOK if seq[-1] == A_TOK else rng.choice(ALPHA))
    return seq, ANS


def retrieval(n_pairs, n_keys=4):
    """The contextual task: no association repeats, so no n-gram can predict it."""
    keys = KEYS[:n_keys]

    def f(rng):
        ks = rng.sample(keys, n_pairs)
        vs = [rng.choice(VALS) for _ in range(n_pairs)]
        pairs = list(zip(ks, vs))
        rng.shuffle(pairs)
        seq = [t for p in pairs for t in p] + [SEP]
        qi = rng.randrange(n_pairs)
        return seq + [pairs[qi][0]], pairs[qi][1]
    return f


def copy_task(n):
    """Induction: continue the repeated block."""
    def f(rng):
        items = rng.sample(KEYS, n)
        return items + [SEP] + items[:-1], items[-1]
    return f


def build(fn, n, seed):
    rng = random.Random(seed)
    return [fn(rng) for _ in range(n)]


# ------------------------------------------------------------------------ baselines
def ngram_eval(train, test, order):
    """Interpolating/backing-off n-gram. Answers every example; never skips one."""
    table = defaultdict(Counter)
    for seq, tgt in train:
        full = seq + [tgt]
        for i in range(len(full)):
            table[tuple(full[max(0, i - order + 1):i])][full[i]] += 1
    ok = 0
    bits = 0.0
    for seq, tgt in test:
        pred, p = None, 1.0 / V
        for m in range(order, 0, -1):
            c = table.get(tuple(seq[-m:]))
            if c:
                tot = sum(c.values())
                pred = max(c, key=lambda z: c[z])
                p = (c.get(tgt, 0) + 0.5) / (tot + 0.5 * V)
                break
        if pred is None:
            pred = max(table[()], key=lambda z: table[()][z])
        ok += (pred == tgt)
        bits += -math.log2(max(p, 1e-12))
    return ok / len(test), bits / len(test)


def unigram_eval(train, test):
    c = Counter()
    for seq, tgt in train:
        for t in seq + [tgt]:
            c[t] += 1
    tot = sum(c.values())
    pred = max(c, key=lambda z: c[z])
    ok = sum(1 for _s, t in test if pred == t)
    bits = statistics.mean(-math.log2(max((c.get(t, 0) + 0.5) / (tot + 0.5 * V), 1e-12))
                           for _s, t in test)
    return ok / len(test), bits


# ------------------------------------------------------------------------- training
def train(k, data, steps, lr, seed, batch=16, v_scale=1.0):
    """SGD + momentum + global-norm clip, matching the repo's optimiser.

    `v_scale` multiplies the step on the V block only; M23 measured that it changes nothing
    on retrieval, and it is kept so that result stays reproducible.
    """
    rng = random.Random(seed)
    mom = [0.0] * k.n_params
    mask = [1.0] * k.n_params
    for l in range(k.L):
        off, shape = k.block(f"l{l}.Wqkv")
        d = shape[0] // 3
        for i in range(2 * d * d, 3 * d * d):
            mask[off + i] = v_scale
    for _ in range(steps):
        k.zero_grad()
        for _ in range(batch):
            seq, tgt = data[rng.randrange(len(data))]
            tg = seq[1:] + [tgt]
            k.forward(seq, targets=tg, want_logits=False)
            k.backward(seq, tg, scale=1.0 / batch)
        gn = math.sqrt(sum(g * g for g in k.grad))
        gs = min(1.0, 1.0 / gn) if gn > 0 else 1.0
        for i in range(k.n_params):
            mom[i] = 0.9 * mom[i] + k.grad[i] * gs
            k.params[i] -= lr * mom[i] * mask[i]


def accuracy(k, data):
    ok = 0
    for seq, tgt in data:
        lg = k.forward(seq, targets=None, want_logits=True)[-1]
        ok += (max(range(V), key=lambda j: lg[j]) == tgt)
    return ok / len(data)


def run_task(name, fn, ctx, steps=1500, lr=0.05, d=64, L=2, seed=1,
             n_train=600, n_test=200, chance=None):
    tr = build(fn, n_train, 10)
    te = build(fn, n_test, 777)
    k = NativeKernel(V, d, L, ctx)
    init_kernel_weights(k, seed=seed)
    t0 = time.perf_counter()
    train(k, tr, steps, lr, seed)
    elapsed = time.perf_counter() - t0
    acc = accuracy(k, te)
    row = {"task": name, "ctx": ctx, "d": d, "L": L, "steps": steps, "lr": lr,
           "params": k.n_params, "native_acc": acc, "chance": chance,
           "train_s": round(elapsed, 1)}
    for order in (1, 2, 5):
        row[f"ngram{order}_acc"] = ngram_eval(tr, te, order)[0]
    row["unigram_acc"] = unigram_eval(tr, te)[0]
    return row


def main():
    rows = [
        run_task("C1 constant-after-SEP (CONTROL)", c1_constant, ctx=6, steps=600),
        run_task("C2 fixed-bigram (CONTROL)", c2_bigram, ctx=8, steps=600),
        run_task("T1a retrieval 2 pairs", retrieval(2), ctx=6, chance=0.5),
        run_task("T1b retrieval 4 pairs", retrieval(4), ctx=10, chance=0.25),
        run_task("T2 copy-4", copy_task(4), ctx=8, chance=0.25),
    ]
    print(f"{'task':<36} {'native':>7} {'uni':>6} {'o1':>6} {'o2':>6} {'o5':>6} {'chance':>7}")
    for r in rows:
        ch = f"{r['chance']:.2f}" if r["chance"] else "   -"
        print(f"{r['task']:<36} {r['native_acc']:>7.3f} {r['unigram_acc']:>6.3f} "
              f"{r['ngram1_acc']:>6.3f} {r['ngram2_acc']:>6.3f} {r['ngram5_acc']:>6.3f} "
              f"{ch:>7}")
    out = ROOT / "docs/m23/synthetic_benchmark_rerun.json"
    out.write_text(json.dumps(rows, indent=1))
    print(f"\nwritten to {out}")


if __name__ == "__main__":
    main()

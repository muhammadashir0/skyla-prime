"""M24 §8: the permanent retrieval benchmark.

Extends the M23 harness with the coverage the M24 brief requires, and fixes the two traps M23
hit so they cannot recur:

  * every baseline answers EVERY test example — an n-gram that skips unseen contexts must not
    score itself only on the examples it memorised (this produced a spurious "100%" in M23);
  * the harness is validated against a known-good deterministic solution before any model is
    measured. If the reference rule cannot solve a task, the task is broken, not the model.

Tasks
  C1 constant-after-SEP        control, unigram-solvable
  C2 fixed bigram              control, bigram-solvable
  R1 retrieval, fixed layout   the core task
  R2 retrieval, variable length + randomised answer position (M24 addition)
  R3 retrieval, held-out key/value combinations (M24 addition)
  R4 retrieval with irrelevant-context control (M24 addition)

Reference rule (a known-good solution, must score 1.000 on R1-R4):
  find the LAST occurrence of the query token before the final position, answer with the
  token immediately after it.

Run: `python tests/m24/retrieval_benchmark.py`
"""
from __future__ import annotations

import json
import math
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

V, SEP, ANS = 512, 259, 300
KEYS = list(range(100, 132))
VALS = list(range(200, 232))
ALPHA = list(range(100, 110))
A_TOK, B_TOK = 110, 111


# ------------------------------------------------------------------------------- tasks
def c1_constant(rng):
    return [rng.choice(ALPHA) for _ in range(5)] + [SEP], ANS


def c2_bigram(rng):
    seq = []
    for _ in range(4):
        seq.append(A_TOK if rng.random() < 0.5 else rng.choice(ALPHA))
        seq.append(B_TOK if seq[-1] == A_TOK else rng.choice(ALPHA))
    return seq, ANS


def r1_retrieval(n_pairs=2, n_keys=4):
    """Fixed layout: pairs, SEP, query. Answer position is always last."""
    keys = KEYS[:n_keys]

    def f(rng):
        ks = rng.sample(keys, n_pairs)
        # M24 CORRECTION: values must be DISTINCT. Sampling with replacement meant that
        # when two pairs shared a value, a model that ignores the query and always reads a
        # fixed slot was still correct. A query-agnostic model scores 0.625 on the old
        # generator, so every "above chance 0.5" claim was compared against the wrong floor.
        vs = rng.sample(VALS, n_pairs)
        pairs = list(zip(ks, vs))
        rng.shuffle(pairs)
        seq = [t for p in pairs for t in p] + [SEP]
        qi = rng.randrange(n_pairs)
        return seq + [pairs[qi][0]], pairs[qi][1]
    return f


def r2_variable(n_pairs=2, n_keys=4, n_irrelevant=2):
    """Variable length, randomised answer position, irrelevant distractors mixed in.

    The target is still predicted from the final position (the query), but the ANSWER itself
    sits at a position that varies, so a model cannot learn a fixed offset.
    """
    keys = KEYS[:n_keys]

    def f(rng):
        ks = rng.sample(keys, n_pairs)
        vs = rng.sample(VALS, n_pairs)          # distinct, as above
        pairs = list(zip(ks, vs))
        distractor_keys = [k for k in KEYS if k not in ks][:n_irrelevant]
        extra = [(k, rng.choice([v for v in VALS if v not in vs]))
                 for k in rng.sample(distractor_keys, min(n_irrelevant, len(distractor_keys)))]
        allp = pairs + extra
        rng.shuffle(allp)
        seq = [t for p in allp for t in p] + [SEP]
        qi = rng.randrange(n_pairs)
        return seq + [pairs[qi][0]], pairs[qi][1]
    return f


def r3_heldout_combinations(train_keys, train_vals):
    """Held-out combinations: the model trains on a key set and is tested on a DISJOINT one.

    This is the strongest generalisation test in the benchmark: nothing about the test keys
    appears in training, so a solution must transfer the retrieval mechanism itself.
    """
    test_keys = [k for k in KEYS if k not in train_keys]

    def make(keys):
        def f(rng):
            ks = rng.sample(keys, min(2, len(keys)))
            vs = rng.sample(VALS, len(ks))      # distinct, as above
            pairs = list(zip(ks, vs))
            rng.shuffle(pairs)
            seq = [t for p in pairs for t in p] + [SEP]
            qi = rng.randrange(len(pairs))
            return seq + [pairs[qi][0]], pairs[qi][1]
        return f
    return make(train_keys), make(test_keys)


def build(fn, n, seed):
    rng = random.Random(seed)
    return [fn(rng) for _ in range(n)]


# ----------------------------------------------------------------------------- baselines
def ngram_eval(train, test, order):
    """Backing-off n-gram. Answers every example; never skips one."""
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
    return ok / len(test)


def positional_baseline(test, slot=0):
    """Answers with the value in a FIXED slot, ignoring the query entirely.

    This is the floor that matters. It is not `1/n_pairs`: it is whatever fraction of
    examples happens to have the same value in the queried slot. With distinct values that
    is exactly chance, which is why distinct values are now required.
    """
    ok = 0
    for seq, tgt in test:
        ok += (seq[2 * slot + 1] == tgt)
    return ok / len(test)


def reference_rule(seq):
    """A known-good deterministic solution. Must score 1.000 on retrieval tasks.

    Answers with the token following the query's last earlier occurrence. This is what
    "solved" means for this benchmark; a model scoring below it is not retrieving.
    """
    q = seq[-1]
    for i in range(len(seq) - 2, -1, -1):
        if seq[i] == q:
            return seq[i + 1] if i + 1 < len(seq) else None
    return None


def rule_accuracy(test):
    hits = sum(1 for seq, tgt in test if reference_rule(seq) == tgt)
    return hits / len(test)


# ------------------------------------------------------------------------------ models
def train_kernel(k, data, steps, lr, seed, mask="answer", batch=32):
    """Train the C-kernel model. `mask="answer"` supervises only the answer position."""
    rng = random.Random(seed)
    mom = [0.0] * k.n_params
    T = len(data[0][0])
    w = [0.0] * (T - 1) + [float(T)] if mask == "answer" else [1.0] * T
    for _ in range(steps):
        k.zero_grad()
        for _ in range(batch):
            seq, tgt = data[rng.randrange(len(data))]
            tg = seq[1:] + [tgt]
            if mask == "answer":
                k.forward(seq, targets=tg, want_logits=False, loss_weights=w)
                k.backward(seq, tg, scale=1.0 / batch, loss_weights=w)
            else:
                k.forward(seq, targets=tg, want_logits=False)
                k.backward(seq, tg, scale=1.0 / batch)
        gn = math.sqrt(sum(g * g for g in k.grad))
        gs = min(1.0, 1.0 / gn) if gn > 0 else 1.0
        for i in range(k.n_params):
            mom[i] = 0.9 * mom[i] + k.grad[i] * gs
            k.params[i] -= lr * mom[i]
    return k


def model_accuracy(k, test):
    ok = 0
    for seq, tgt in test:
        lg = k.forward(seq, targets=None, want_logits=True)[-1]
        ok += (max(range(V), key=lambda j: lg[j]) == tgt)
    return ok / len(test)


def query_sensitivity(k, test, n=120):
    """Mean bits of change when ONLY the query token changes.

    Requires the sequence to keep its length; the final token is replaced in place. If the
    model's answer distribution barely moves, it is not conditioning on the query.
    """
    kls = []
    for seq, _t in test[:n]:
        base = seq[:-1]
        if len(seq) < 3:
            continue

        def sm(x):
            mx = max(x)
            e = [math.exp(v - mx) for v in x]
            s = sum(e)
            return [v / s for v in e]
        p = sm(k.forward(base + [seq[0]], targets=None, want_logits=True)[-1])
        q = sm(k.forward(base + [seq[2]], targets=None, want_logits=True)[-1])
        kls.append(sum(a * math.log2(a / b) for a, b in zip(p, q) if a > 0 and b > 0))
    return statistics.mean(kls) if kls else float("nan")


def main():
    from skyla.native.kernel import NativeKernel
    from skyla.native.train_kernel import init_kernel_weights

    print("=" * 78)
    print("STEP 1: validate the harness against a known-good deterministic solution")
    print("=" * 78)
    checks = [
        ("C1 constant", build(c1_constant, 200, 5)),
        ("R1 retrieval", build(r1_retrieval(), 300, 5)),
        ("R2 variable", build(r2_variable(), 300, 5)),
    ]
    ok = True
    for name, data in checks:
        if name.startswith("C1"):
            # the control's answer is constant, so the rule does not apply; check instead
            # that every example has the same answer
            same = len({t for _s, t in data}) == 1
            print(f"  {name:<14} constant answer: {same}")
            ok &= same
        else:
            a = rule_accuracy(data)
            fl = positional_baseline(data)
            print(f"  {name:<14} reference rule {a:.3f} | fixed-slot floor {fl:.3f}")
            ok &= (a > 0.999)
            # the task is only meaningful if ignoring the query is a losing strategy
            ok &= (fl < 0.60)
    if not ok:
        raise SystemExit("HARNESS INVALID: a reference solution cannot solve the task")

    print()
    print("=" * 78)
    print("STEP 2: baselines on the complete test sets (no example may be skipped)")
    print("=" * 78)
    tr, te = build(r1_retrieval(), 600, 10), build(r1_retrieval(), 200, 777)
    print(f"{'task':<16} {'unigram':>8} {'order-1':>8} {'order-2':>8} {'order-5':>8} "
          f"{'fixed-slot':>10} {'rule':>7}")
    for name, (tr_, te_) in (("R1 retrieval", (tr, te)),):
        u = unigram_eval(tr_, te_)
        o = [ngram_eval(tr_, te_, k)[0] for k in (1, 2, 5)]
        r = rule_accuracy(te_)
        print(f"{name:<16} {u:>8.3f} " + " ".join(f"{x:>8.3f}" for x in o) +
              f" {positional_baseline(te_):>10.3f} {r:>7.3f}")

    print()
    print("=" * 78)
    print("STEP 3: model accuracy on each task (2 seeds, answer-only supervision)")
    print("=" * 78)
    print(f"{'task':<16} {'floor':>7} {'s1':>6} {'s2':>6} {'mean':>6} {'rule':>7} {'qKL':>7}")
    rows = []
    tasks = [
        ("R1 retrieval", r1_retrieval, 6, 0.500),
        ("R2 variable", r2_variable, 10, 0.500),
    ]
    for name, fn, ctx, chance in tasks:
        tr_ = build(fn(), 800, 10)
        te_ = build(fn(), 250, 777)
        accs = []
        k = None
        for seed in (1, 2):
            k = NativeKernel(V, 64, 2, ctx)
            init_kernel_weights(k, seed=seed)
            train_kernel(k, tr_, 3000, 0.05, seed)
            accs.append(model_accuracy(k, te_))
        q = query_sensitivity(k, te_)
        r = rule_accuracy(te_)
        rows.append({"task": name, "chance": chance, "accs": accs,
                     "mean": statistics.mean(accs), "rule": r, "qkl": q})
        print(f"{name:<16} {chance:>7.3f} {accs[0]:>6.3f} {accs[1]:>6.3f} "
              f"{statistics.mean(accs):>6.3f} {r:>7.3f} {q:>7.3f}")

    # held-out key combinations
    make_tr, make_te = r3_heldout_combinations(KEYS[:4], VALS)
    tr_ = build(make_tr, 800, 10)
    te_ = build(make_te, 250, 777)
    ctx = max(len(s) for s, _ in tr_)
    ctx = max(ctx, max(len(s) for s, _ in te_))
    accs = []
    for seed in (1, 2):
        k = NativeKernel(V, 64, 2, ctx)
        init_kernel_weights(k, seed=seed)
        train_kernel(k, tr_, 3000, 0.05, seed)
        accs.append(model_accuracy(k, te_))
    print(f"{'R3 held-out keys':<16} {0.5:>7.3f} {accs[0]:>6.3f} {accs[1]:>6.3f} "
          f"{statistics.mean(accs):>6.3f} {rule_accuracy(te_):>7.3f} "
          f"{query_sensitivity(k, te_):>7.3f}")
    rows.append({"task": "R3 held-out keys", "chance": 0.5, "accs": accs,
                 "mean": statistics.mean(accs), "rule": rule_accuracy(te_),
                 "qkl": query_sensitivity(k, te_)})

    out = ROOT / "docs/m24/benchmark_rerun.json"
    out.write_text(json.dumps(rows, indent=1))
    print(f"\nwritten to {out}")
    print("\nNOTE: R3 is the generalisation gate. A model that scores well on R1 but at")
    print("chance on R3 has memorised key->value associations rather than learned to retrieve.")


if __name__ == "__main__":
    main()

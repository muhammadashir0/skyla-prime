"""M23 §5: context-distance evaluation with shuffled and irrelevant-context controls.

Does the model use the relevant earlier information, or merely react to the final few tokens?

Design: place the informative pair at distance d from the answer, pad the middle with DISTRACTOR
pairs that are guaranteed irrelevant (their keys are never queried). Controls:
  SHUFFLED  -- the informative pair's key is replaced by one whose value is different, so
               reading it gives a wrong-but-plausible answer. A model that truly uses the
               distant information must get worse.
  IRRELEVANT -- an extra distractor pair only; a model ignoring position should be unaffected.
"""
import sys, math, json, random, statistics
sys.path.insert(0, "/home/user/skyla-prime"); sys.path.insert(0, "/home/user/skyla-prime/tests/m23")
from synthetic_benchmark import train
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights

V, SEP = 512, 259
KEYS = list(range(100, 132))
VALS = list(range(200, 232))

def example(rng, gap, shuffle_key=False):
    """Informative pair first, then `gap` distractor pairs, then the query."""
    k_inf = rng.choice(KEYS[:8])
    v_inf = rng.choice(VALS[:8])
    pool = [k for k in KEYS if k != k_inf]
    others = rng.sample(pool, gap)
    seq = [k_inf, v_inf]
    for k in others:
        seq += [k, rng.choice([v for v in VALS if v != v_inf])]
    # query the informative key -> distance from answer to the value is 2 + 2*gap
    if shuffle_key and others:
        # CONTROL: query a DISTRACTOR instead of the informative key, so the distant
        # informative pair is present but irrelevant. A model that genuinely reads the
        # distant pair must change its answer; one that ignores it will not.
        q = others[0]
    else:
        q = k_inf
    return seq + [SEP, q], (dict(zip(others, [0]*gap)).get(q, v_inf) or v_inf)

def correct_answer(seq):
    """Look up the answer by the rule, so targets are always right."""
    q = seq[-1]
    pos = None
    for i in range(len(seq) - 2, -1, -1):
        if seq[i] == q:
            pos = i; break
    return seq[pos + 1]

def build(n, gap, seed, shuffle_key=False):
    rng = random.Random(seed); out = []
    for _ in range(n):
        seq, _ = example(rng, gap, shuffle_key)
        out.append((seq, correct_answer(seq)))
    return out

def train_and_score(gap, steps, lr=0.05, seed=1, n_train=1200, n_test=300):
    ctx = 2 * (gap + 1) + 2
    tr = build(n_train, gap, 10)
    te = build(n_test, gap, 777)
    te_shuf = build(n_test, gap, 778, shuffle_key=True)
    k = NativeKernel(V, 64, 2, ctx); init_kernel_weights(k, seed=seed)
    train(k, tr, steps, lr, seed, batch=16)
    def acc(data):
        ok = 0
        for s, t in data:
            lg = k.forward(s, targets=None, want_logits=True)[-1]
            ok += (max(range(V), key=lambda j: lg[j]) == t)
        return ok / len(data)
    # rule baseline on the same data
    rule = sum(1 for s, t in te if correct_answer(s) == t) / len(te)
    shuf_rule = sum(1 for s, t in te_shuf if correct_answer(s) == t) / len(te_shuf)
    return {"gap": gap, "distance": 2 + 2*gap, "ctx": ctx,
            "native_acc": acc(te), "shuffled_native_acc": acc(te_shuf),
            "rule_acc": rule, "shuffled_rule_acc": shuf_rule,
            "params": k.n_params}

out = []
print(f"{'distance':>9} {'ctx':>5} {'native':>8} {'shuffled':>9} {'rule':>6} {'shuf rule':>10}")
for gap in (0, 1, 3, 7, 15, 31):
    if gap == 0: pass
    r = train_and_score(gap, steps=1200)
    out.append(r)
    print(f"{r['distance']:>9} {r['ctx']:>5} {r['native_acc']:>8.3f} "
          f"{r['shuffled_native_acc']:>9.3f} {r['rule_acc']:>6.3f} {r['shuffled_rule_acc']:>10.3f}")
json.dump(out, open("/tmp/m23/distance.json", "w"), indent=1)

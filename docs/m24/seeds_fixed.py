"""Multiple seeds at the configuration that works, with a longer budget.

The 0.432/0.318/0.403 at 3000 steps earlier used 1500 training examples and a fresh data
draw per seed; this uses 600 examples (more epochs) and 3 seeds to separate seed variance
from the real effect. Also reports the order-5 n-gram baseline ON THE SAME TEST SET, since
the milestone requires beating appropriate simple baselines, not just chance.
"""
import sys, math, json, random, statistics
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights

V, SEP = 512, 259
KEYS, VALS = list(range(100, 104)), list(range(200, 204))

def gen(n, seed, n_pairs=2):
    rng = random.Random(seed); out = []
    for _ in range(n):
        ks = rng.sample(KEYS[:n_pairs], n_pairs)
        vs = rng.sample(VALS, n_pairs)  # M24 correction: distinct values
        pr = list(zip(ks, vs)); rng.shuffle(pr)
        seq = [t for p in pr for t in p] + [SEP]
        qi = rng.randrange(n_pairs)
        out.append((seq + [pr[qi][0]], pr[qi][1]))
    return out

def train(k, data, steps, lr, seed, mask="answer", batch=32):
    rng = random.Random(seed); mom = [0.0]*k.n_params
    for _ in range(steps):
        k.zero_grad()
        for _ in range(batch):
            seq, tgt = data[rng.randrange(len(data))]
            tg = seq[1:] + [tgt]; T = len(seq)
            if mask == "answer":
                w = [0.0]*(T-1) + [float(T)]
                k.forward(seq, targets=tg, want_logits=False, loss_weights=w)
                k.backward(seq, tg, scale=1.0/batch, loss_weights=w)
            else:
                k.forward(seq, targets=tg, want_logits=False)
                k.backward(seq, tg, scale=1.0/batch)
        gn = math.sqrt(sum(g*g for g in k.grad)); gs = min(1.0,1.0/gn) if gn>0 else 1.0
        for i in range(k.n_params):
            mom[i] = 0.9*mom[i] + k.grad[i]*gs
            k.params[i] -= lr*mom[i]

def acc(k, data):
    ok = 0
    for seq, tgt in data:
        lg = k.forward(seq, targets=None, want_logits=True)[-1]
        ok += (max(range(V), key=lambda j: lg[j]) == tgt)
    return ok/len(data)

def ngram(data_tr, data_te, order):
    from collections import defaultdict, Counter
    C = defaultdict(Counter)
    for seq, tgt in data_tr:
        full = seq + [tgt]
        for i in range(len(full)):
            C[tuple(full[max(0,i-order+1):i])][full[i]] += 1
    ok = 0
    for seq, tgt in data_te:
        pred = None
        for m in range(order, 0, -1):
            c = C.get(tuple(seq[-m:]))
            if c: pred = max(c, key=lambda z: c[z]); break
        if pred is None: pred = max(C[()], key=lambda z: C[()][z])
        ok += (pred == tgt)
    return ok/len(data_te)

tr, te = gen(600, 10), gen(200, 777)
print("2 pairs, 4 keys, ctx 6, chance 0.500, 3000 steps, 600 train / 200 test")
res = {"chance": 0.5}
for mask in ("all", "answer"):
    accs = []
    for seed in (1, 2, 3):
        k = NativeKernel(V, 64, 2, 6); init_kernel_weights(k, seed=seed)
        train(k, tr, 3000, 0.05, seed, mask)
        a = acc(k, te); accs.append(a)
    print(f"  mask={mask:<7} per-seed {[round(a,3) for a in accs]}  "
          f"mean {statistics.mean(accs):.3f}  sd {statistics.stdev(accs):.3f}")
    res[mask] = accs
for o in (1, 2, 5):
    a = ngram(tr, te, o)
    print(f"  order-{o} n-gram: {a:.3f}")
    res[f"ngram{o}"] = a
json.dump(res, open("/tmp/m24/seeds.json","w"), indent=1)

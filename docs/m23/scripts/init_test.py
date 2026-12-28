"""Root cause candidates for a head that never becomes selective.

A single attention head needs its Q/K to become aligned on the retrieval task. If init
scale or the learning rate keeps Q/K in the linear regime, softmax stays uniform forever:
gradients to Wq through a near-uniform softmax are tiny, and the fixed point is
self-reinforcing. Test whether init SCALE unlocks it -- with everything else fixed.
"""
import sys, math, json, random, statistics, time
sys.path.insert(0, "/home/user/skyla-prime")
sys.path.insert(0, "/tmp/m23")
from skyla.native.kernel import NativeKernel

V, SEP = 512, 259
KEYS, VALS = list(range(100, 104)), list(range(200, 204))

def gen(n, seed):
    rng = random.Random(seed); out = []
    for _ in range(n):
        ks = rng.sample(KEYS, 2)
        vs = [rng.choice(VALS) for _ in range(2)]
        pairs = list(zip(ks, vs)); rng.shuffle(pairs)
        seq = [t for p in pairs for t in p] + [SEP]
        qi = rng.randrange(2)
        out.append((seq + [pairs[qi][0]], pairs[qi][1]))
    return out

def init_custom(k, seed, sigma=None, qk_scale=1.0):
    """Same init as init_kernel_weights, optionally scaling only the Q/K weights."""
    import random as _r
    rng = _r.Random(seed)
    s = sigma
    for name, off, shape in k.spec:
        n = 1
        for v in shape: n *= v
        if name in ("lnf_g", "lnf_b") or name.endswith("_g") or name.endswith("_b") or \
           name == "ln1_g" or name.startswith("ln1_b") or name.startswith("ln2_"):
            pass
        # use the library's own init, then adjust below
    from skyla.native.train_kernel import init_kernel_weights
    init_kernel_weights(k, seed=seed)
    if qk_scale != 1.0:
        d = k.d
        for l in range(k.L):
            off, shape = k.block(f"l{l}.Wqkv")
            # scale only the Q and K blocks (first 2d rows), leave V alone
            for i in range(2 * d * d):
                k.params[off + i] *= qk_scale

def score(k, test):
    ok = 0; bits = 0.0
    for seq, tgt in test:
        lg = k.forward(seq, targets=None, want_logits=True)[-1]
        ok += (max(range(V), key=lambda j: lg[j]) == tgt)
        mx = max(lg); lse = mx + math.log(sum(math.exp(v - mx) for v in lg))
        bits += (lse - lg[tgt]) / math.log(2)
    return ok / len(test), bits / len(test)

def train(k, data, steps, lr, seed, batch=16):
    rng = random.Random(seed); m = [0.0] * k.n_params
    for step in range(steps):
        k.zero_grad()
        for _ in range(batch):
            seq, tgt = data[rng.randrange(len(data))]
            tg = seq[1:] + [tgt]
            k.forward(seq, targets=tg, want_logits=False)
            k.backward(seq, tg, scale=1.0 / batch)
        gn = math.sqrt(sum(g * g for g in k.grad))
        gs = min(1.0, 1.0 / gn) if gn > 0 else 1.0
        for i in range(k.n_params):
            mm = 0.9 * m[i] + k.grad[i] * gs
            m[i] = mm
            k.params[i] -= lr * mm

tr, te = gen(800, 10), gen(300, 777)
print(f"task: retrieve the value paired with the query key (4 keys, 2 pairs). chance 0.5")
print(f"{'variant':<34} {'acc':>6} {'bits':>7}")
res = []
for qk in (1.0, 2.0, 4.0, 8.0):
    for lr in (0.05, 0.2):
        k = NativeKernel(V, 64, 2, 6)
        init_custom(k, seed=1, qk_scale=qk)
        train(k, tr, 1200, lr, 1)
        a, b = score(k, te)
        label = f"qk_scale={qk}  lr={lr}"
        res.append({"qk_scale": qk, "lr": lr, "acc": a, "bits": b})
        print(f"  {label:<32} {a:>6.3f} {b:>7.3f}")
json.dump(res, open("/tmp/m23/init_test.json", "w"), indent=1)

"""M23 §7: does DAMPENING the value path unlock selection?

If dV >> dQ is what keeps attention uniform, then reducing the LR applied to the V block (or
equivalently shrinking V's gradient) should let Q/K learn a selective pattern. This is the
smallest possible correction and it needs no architecture change: it is a per-block learning
rate, a standard technique, not a redesign.

Everything else is held fixed: same init, same data, same steps, same lr for the rest.
"""
import sys, math, json, random
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights

V, SEP = 512, 259
KEYS, VALS = list(range(100, 104)), list(range(200, 204))

def gen(n, seed):
    rng = random.Random(seed); out = []
    for _ in range(n):
        ks = rng.sample(KEYS, 2); vs = [rng.choice(VALS) for _ in range(2)]
        pr = list(zip(ks, vs)); rng.shuffle(pr)
        seq = [t for p in pr for t in p] + [SEP]
        qi = rng.randrange(2); out.append((seq + [pr[qi][0]], pr[qi][1]))
    return out

def train(k, data, steps, lr, seed, v_scale=1.0, batch=32):
    """SGD+momentum; v_scale multiplies the effective step on the V block only."""
    rng = random.Random(seed); m = [0.0] * k.n_params
    vmask = [1.0] * k.n_params
    for l in range(k.L):
        off, shape = k.block(f"l{l}.Wqkv"); d = shape[0] // 3
        for i in range(2 * d * d, 3 * d * d):
            vmask[off + i] = v_scale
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
            k.params[i] -= lr * mm * vmask[i]
    return k

def acc(k, te):
    ok = 0
    for seq, tgt in te:
        lg = k.forward(seq, targets=None, want_logits=True)[-1]
        ok += (max(range(V), key=lambda j: lg[j]) == tgt)
    return ok / len(te)

def spread(k, te):
    """attention concentration at the answer position (max-min weight)"""
    import statistics as st
    from skyla.native.model import NativeModel
    def _r(f, s):
        if len(s) == 1: return list(f)
        a, b = s; return [list(f[i*b:(i+1)*b]) for i in range(a)]
    m = NativeModel(512, k.d, k.L, k.T, seed=1)
    for nm, par in m.params.items(): par.data = _r(k.get(nm), par.shape)
    sp = []
    for seq, _t in te[:60]:
        _, cache = m.forward(seq, None)
        w = cache["layer_caches"][0]["attn_cache"][-1][0]
        sp.append(max(w) - min(w))
    return st.mean(sp)

tr, te = gen(800, 10), gen(300, 777)
print("retrieval, 4 keys, 2 pairs, chance 0.50, 1500 steps")
print(f"{'V step scale':>13} {'acc':>6} {'attn spread':>12}")
out = []
for vs in (1.0, 0.3, 0.1, 0.03, 0.0):
    k = NativeKernel(V, 64, 2, 6); init_kernel_weights(k, seed=1)
    train(k, tr, 1500, 0.05, 1, v_scale=vs)
    a = acc(k, te); s = spread(k, te)
    out.append({"v_scale": vs, "acc": a, "spread": s})
    print(f"{vs:>13.2f} {a:>6.3f} {s:>12.4f}")
json.dump(out, open("/tmp/m23/sharpen_fix.json", "w"), indent=1)

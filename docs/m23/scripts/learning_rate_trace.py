"""Is the uniform head a TRAINING-DYNAMICS failure or a structural one?

Trace, during training on the retrieval task, three things that must move if the head is
learning to be selective:
  1. attention spread at the answer position (max weight - min weight)
  2. the Wqkv norm
  3. the retrieval accuracy on held-out data
If (1) never moves while (3) stays at chance, the head never enters the regime where it
could retrieve, regardless of how long we train.
"""
import sys, math, json, random, statistics, time
sys.path.insert(0, "/home/user/skyla-prime")
sys.path.insert(0, "/tmp/m23")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from skyla.native.model import NativeModel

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

def _reshape(flat, shape):
    if len(shape) == 1: return list(flat)
    r, c = shape
    return [list(flat[i * c:(i + 1) * c]) for i in range(r)]

def spread_and_acc(k, te, n=120):
    m = NativeModel(512, 64, 2, 6, seed=1)
    for nm, par in m.params.items():
        par.data = _reshape(k.get(nm), par.shape)
    sp = []
    for seq, tgt in te[:n]:
        _, cache = m.forward(seq, None)
        w = cache["layer_caches"][0]["attn_cache"][-1][0]
        sp.append(max(w) - min(w))
    ok = 0; bits = 0.0
    for seq, tgt in te[:n]:
        lg = m.forward(seq, None)[0][-1] if False else None
    return statistics.mean(sp)

tr, te = gen(800, 10), gen(300, 777)
k = NativeKernel(V, 64, 2, 6); init_kernel_weights(k, seed=1)
rng = random.Random(1); mom = [0.0] * k.n_params
print(f"{'step':>6} {'attn spread':>12} {'||Wqkv||':>10} {'acc':>6} {'bits':>7}")
marks = []
for step in range(1, 2001):
    k.zero_grad()
    for _ in range(16):
        seq, tgt = tr[rng.randrange(len(tr))]
        tg = seq[1:] + [tgt]
        k.forward(seq, targets=tg, want_logits=False)
        k.backward(seq, tg, scale=1.0 / 16)
    gn = math.sqrt(sum(g * g for g in k.grad))
    gs = min(1.0, 1.0 / gn) if gn > 0 else 1.0
    for i in range(k.n_params):
        mm = 0.9 * mom[i] + k.grad[i] * gs
        mom[i] = mm
        k.params[i] -= 0.05 * mm
    if step % 400 == 0 or step == 1:
        sp = spread_and_acc(k, te)
        W = math.sqrt(sum(x * x for x in k.get("l0.Wqkv")))
        ok = 0; bsum = 0.0
        for seq, tgt in te[:150]:
            lg = k.forward(seq, targets=None, want_logits=True)[-1]
            ok += (max(range(V), key=lambda j: lg[j]) == tgt)
            mx = max(lg); lse = mx + math.log(sum(math.exp(v - mx) for v in lg))
            bsum += (lse - lg[tgt]) / math.log(2)
        a, b = ok / 150, bsum / 150
        marks.append({"step": step, "spread": round(sp, 5), "wqkv": round(W, 3),
                      "acc": round(a, 3), "bits": round(b, 3)})
        print(f"{step:>6} {sp:>12.5f} {W:>10.3f} {a:>6.3f} {b:>7.3f}")
json.dump(marks, open("/tmp/m23/learning_trace.json", "w"), indent=1)

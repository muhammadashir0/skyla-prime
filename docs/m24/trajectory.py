"""Track the retrieval trajectory: does answer-only supervision LEARN then COLLAPSE?

1000 steps gave 0.608 and 3000 steps gave 0.384 on nearly the same task. That difference is
larger than seed noise, so something is happening DURING training. This records accuracy and
correct-answer probability every 200 steps to see whether the model reaches a solution and
then overfits, or drifts.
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
        vs = [rng.choice(VALS) for _ in range(n_pairs)]
        pr = list(zip(ks, vs)); rng.shuffle(pr)
        seq = [t for p in pr for t in p] + [SEP]
        qi = rng.randrange(n_pairs)
        out.append((seq + [pr[qi][0]], pr[qi][1]))
    return out

def ev(k, data):
    ok = 0; lp = 0.0
    for seq, tgt in data:
        lg = k.forward(seq, targets=None, want_logits=True)[-1]
        ok += (max(range(V), key=lambda j: lg[j]) == tgt)
        mx = max(lg); lse = mx + math.log(sum(math.exp(v-mx) for v in lg))
        lp += (lse - lg[tgt])/math.log(2)
    return ok/len(data), lp/len(data)

tr, te = gen(600, 10), gen(200, 777)
print(f"{'step':>6} {'train acc':>10} {'test acc':>9} {'test bits':>10} {'||Wqkv||':>9}")
for seed in (1,):
    k = NativeKernel(V, 64, 2, 6); init_kernel_weights(k, seed=seed)
    rng = random.Random(seed); mom = [0.0]*k.n_params
    for step in range(1, 3001):
        k.zero_grad()
        for _ in range(32):
            seq, tgt = tr[rng.randrange(len(tr))]
            tg = seq[1:] + [tgt]; T = len(seq)
            w = [0.0]*(T-1) + [float(T)]
            k.forward(seq, targets=tg, want_logits=False, loss_weights=w)
            k.backward(seq, tg, scale=1.0/32, loss_weights=w)
        gn = math.sqrt(sum(g*g for g in k.grad)); gs = min(1.0, 1.0/gn) if gn>0 else 1.0
        for i in range(k.n_params):
            mom[i] = 0.9*mom[i] + k.grad[i]*gs
            k.params[i] -= 0.05*mom[i]
        if step % 250 == 0:
            ta, _ = ev(k, tr[:200]); sa, sb = ev(k, te)
            W = math.sqrt(sum(x*x for x in k.get("l0.Wqkv")))
            print(f"{step:>6} {ta:>10.3f} {sa:>9.3f} {sb:>10.3f} {W:>9.2f}")

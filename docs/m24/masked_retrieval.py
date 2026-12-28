"""THE decisive M24 experiment: does supervising the answer position unlock retrieval?

Same data, same init, same seed, same optimiser, same steps, same lr, same clipping.
The ONLY variable is the loss mask. Multiple seeds, because M23's whole failure was
"pinned at chance" and a single seed could not distinguish learning from luck.

M23 trained with a plain mean over all positions. On a 6-token example that makes the only
informative position 1/6 of the loss; at 64 tokens, 1/66. This tests whether that dilution --
not the architecture -- was the blocker.
"""
import sys, math, json, random, time, statistics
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
        pairs = list(zip(ks, vs)); rng.shuffle(pairs)
        seq = [t for p in pairs for t in p] + [SEP]
        qi = rng.randrange(n_pairs)
        out.append((seq + [pairs[qi][0]], pairs[qi][1]))
    return out

def train(k, data, steps, lr, seed, mask, batch=32):
    rng = random.Random(seed); mom = [0.0]*k.n_params
    for _ in range(steps):
        k.zero_grad()
        for _ in range(batch):
            seq, tgt = data[rng.randrange(len(data))]
            tg = seq[1:] + [tgt]
            T = len(seq)
            if mask == "answer":
                w = [0.0]*(T-1) + [float(T)]
                k.forward(seq, targets=tg, want_logits=False, loss_weights=w)
                k.backward(seq, tg, scale=1.0/batch, loss_weights=w)
            else:
                k.forward(seq, targets=tg, want_logits=False)
                k.backward(seq, tg, scale=1.0/batch)
        gn = math.sqrt(sum(g*g for g in k.grad))
        gs = min(1.0, 1.0/gn) if gn > 0 else 1.0
        for i in range(k.n_params):
            mom[i] = 0.9*mom[i] + k.grad[i]*gs
            k.params[i] -= lr*mom[i]

def evaluate(k, data):
    ok = 0; lp = 0.0
    for seq, tgt in data:
        lg = k.forward(seq, targets=None, want_logits=True)[-1]
        ok += (max(range(V), key=lambda j: lg[j]) == tgt)
        mx = max(lg); lse = mx + math.log(sum(math.exp(v-mx) for v in lg))
        lp += (lse - lg[tgt])/math.log(2)
    return ok/len(data), lp/len(data)

tr, te = gen(600, 10), gen(200, 777)
print(f"retrieval: 2 pairs, 4 keys, ctx 6, chance 0.500, {len(tr)} train / {len(te)} test, 1000 steps")
print(f"{'mask':<10} {'seed':>5} {'acc':>7} {'bits':>8}")
res = []
for mask in ("all", "answer"):
    accs = []
    for seed in (1, 2, 3):
        k = NativeKernel(V, 64, 2, 6); init_kernel_weights(k, seed=seed)
        t0 = time.perf_counter(); train(k, tr, 1000, 0.05, seed, mask)
        dt = time.perf_counter()-t0
        a, b = evaluate(k, te)
        accs.append(a)
        res.append({"mask": mask, "seed": seed, "acc": a, "bits": b, "s": round(dt,1)})
        print(f"  {mask:<8} {seed:>5} {a:>7.3f} {b:>8.3f}")
    print(f"  {'':<8} {'mean':>5} {statistics.mean(accs):>7.3f}")
json.dump(res, open("/tmp/m24/masked_retrieval.json","w"), indent=1)

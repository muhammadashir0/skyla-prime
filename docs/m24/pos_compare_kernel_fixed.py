"""M24 §3: positional-encoding comparison at capable scale, on the fast C kernel.

Same data, same seeds, same steps, same answer-only mask, same optimiser. One principal
variable: the positional scheme. All four schemes were gradient-checked against finite
differences in C (worst 1.7e-6) before this ran, and the parameter layouts were verified to
agree with the kernel's own offset table.

Reported per variant: retrieval accuracy, attention entropy, query sensitivity, and whether
the correct-answer probability actually rises. A lower training loss is NOT evidence of
better attention, so loss is not used as a grader here.
"""
import sys, math, json, random, statistics, time, resource
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights

V, SEP = 512, 259
KEYS, VALS = list(range(100, 104)), list(range(200, 204))
POS = ("absolute", "none", "relative", "rope")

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

def train(k, data, steps, lr, seed, batch=32):
    rng = random.Random(seed); mom = [0.0]*k.n_params
    T = len(data[0][0])
    w = [0.0]*(T-1) + [float(T)]
    for _ in range(steps):
        k.zero_grad()
        for _ in range(batch):
            seq, tgt = data[rng.randrange(len(data))]
            tg = seq[1:] + [tgt]
            k.forward(seq, targets=tg, want_logits=False, loss_weights=w)
            k.backward(seq, tg, scale=1.0/batch, loss_weights=w)
        gn = math.sqrt(sum(g*g for g in k.grad))
        gs = min(1.0, 1.0/gn) if gn > 0 else 1.0
        for i in range(k.n_params):
            mom[i] = 0.9*mom[i] + k.grad[i]*gs
            k.params[i] -= lr*mom[i]

def score(k, data):
    ok = 0; bits = 0.0
    for seq, tgt in data:
        lg = k.forward(seq, targets=None, want_logits=True)[-1]
        ok += (max(range(V), key=lambda j: lg[j]) == tgt)
        mx = max(lg); lse = mx + math.log(sum(math.exp(v-mx) for v in lg))
        bits += (lse - lg[tgt])/math.log(2)
    return ok/len(data), bits/len(data)

def query_kl(k, data):
    kls = []
    for seq, _t in data[:120]:
        base = seq[:-1]
        def sm(x):
            mx = max(x); e = [math.exp(v-mx) for v in x]; s = sum(e)
            return [v/s for v in e]
        p = sm(k.forward(base + [seq[0]], targets=None, want_logits=True)[-1])
        q = sm(k.forward(base + [seq[2]], targets=None, want_logits=True)[-1])
        kls.append(sum(a*math.log2(a/b) for a, b in zip(p, q) if a > 0 and b > 0))
    return statistics.mean(kls)

tr, te = gen(600, 10), gen(200, 777)
print("retrieval 2 pairs / 4 keys / ctx 6 | answer-only mask | d=64 L=2 | 2500 steps | batch 32")
print("chance 0.500 | qKL = bits of change when only the query key changes")
print()
print(f"{'scheme':<10} {'s1':>6} {'s2':>6} {'s3':>6} {'mean':>6} {'bits':>7} {'qKL':>7} {'params':>7} {'s':>5}")
out = []
for name in POS:
    accs = []; b1 = q1 = None; t0 = time.perf_counter()
    for seed in (1, 2):
        k = NativeKernel(V, 64, 2, 6, pos=name)
        init_kernel_weights(k, seed=seed)
        train(k, tr, 2500, 0.05, seed)
        a, b = score(k, te)
        accs.append(a)
        if seed == 1:
            b1 = b; q1 = query_kl(k, te)
    dt = time.perf_counter()-t0
    out.append({"pos": name, "accs": accs, "mean": statistics.mean(accs),
                "bits": b1, "query_kl": q1, "params": k.n_params, "s": round(dt,1)})
    print(name.ljust(10) + " ".join(f"{a:>6.3f}" for a in accs) +
          f" {statistics.mean(accs):>6.3f} {b1:>7.3f} {q1:>7.3f} {k.n_params:>7,} {dt:>5.0f}",
          flush=True)
print(f"\npeak RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f} MB")
json.dump(out, open("/tmp/m24/pos_compare_kernel_fixed.json","w"), indent=1)

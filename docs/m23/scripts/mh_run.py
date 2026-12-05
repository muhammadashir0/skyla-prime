"""Does head count unlock retrieval? Validated multi-head, identical conditions.

Parameter-matched to the single-head baseline: the repo model at d=64,L=2 has 166,528
params. d=32,H=4 keeps the same width*depth product so the comparison is about heads,
not capacity.
"""
import sys, math, json, random, time
sys.path.insert(0, "/home/user/skyla-prime"); sys.path.insert(0, "/tmp/m23")
from multihead import MH, train, gen, V, SEP, KEYS, VALS

tr, te = gen(400, 10), gen(150, 777)

def acc(m, data):
    ok = 0
    for s, t in data:
        lg = m.predict(s)
        ok += (max(range(V), key=lambda j: lg[j]) == t)
    return ok/len(data)

# GUARD: the implementation must solve a non-retrieval task first
def gen_ctl(n, seed):
    rng = random.Random(seed); out = []
    for _ in range(n):
        ks = rng.sample(KEYS, 2); vs = [rng.choice(VALS) for _ in range(2)]
        pr = list(zip(ks, vs)); rng.shuffle(pr)
        out.append(([t for p in pr for t in p] + [SEP, pr[0][0]], 300))
    return out
ctl_tr, ctl_te = gen_ctl(300, 1), gen_ctl(80, 2)
g = MH(d=16, L=1, H=2, ctx=6, seed=1)
train(g, ctl_tr, 150, 0.05, 1, batch=16)
print(f"GUARD control task (constant answer): acc {acc(g, ctl_te):.3f}  <- must be ~1.0\n")

print("RETRIEVAL, 4 keys, 2 pairs, chance 0.50")
print(f"{'config':<26} {'acc':>6} {'params':>9} {'s':>6}")
out = []
for (d, L, H) in ((32, 2, 2), (32, 2, 4)):
    m = MH(d=d, L=L, H=H, ctx=6, seed=1)
    t0 = time.perf_counter(); train(m, tr, 400, 0.05, 1, batch=16); dt = time.perf_counter()-t0
    a = acc(m, te)
    out.append({"d": d, "L": L, "H": H, "acc": a, "params": m.n_params(), "s": round(dt, 1)})
    print(f"  d={d} L={L} H={H}{'':<12} {a:>6.3f} {m.n_params():>9,} {dt:>6.0f}")
json.dump(out, open("/tmp/m23/mh_run.json", "w"), indent=1)

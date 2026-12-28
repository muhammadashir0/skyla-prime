"""The sharpest possible statement of the defect.

Change ONLY the query key at the final position (keeping the whole pair list identical, so
the correct answer changes with it). If the model's output distribution is the same either
way, the query has no causal influence -- the model is not conditioning on the part of the
input that determines the answer.
"""
import sys, math, statistics, json, random
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights, load_weights

V, SEP = 512, 259
KEYS, VALS = list(range(100, 104)), list(range(200, 204))

def gen(n, seed):
    rng = random.Random(seed); out = []
    for _ in range(n):
        ks = rng.sample(KEYS, 2); vs = [rng.choice(VALS) for _ in range(2)]
        pr = list(zip(ks, vs)); rng.shuffle(pr)
        seq = [t for p in pr for t in p] + [SEP]
        out.append((seq, pr))
    return out

def train(k, data, steps, lr, seed, batch=32):
    rng = random.Random(seed); m = [0.0]*k.n_params
    for step in range(steps):
        k.zero_grad()
        for _ in range(batch):
            seq, pr = data[rng.randrange(len(data))]
            qi = rng.randrange(2)
            full = seq + [pr[qi][0]]; tgt = pr[qi][1]
            tg = full[1:] + [tgt]
            k.forward(full, targets=tg, want_logits=False)
            k.backward(full, tg, scale=1.0/batch)
        gn = math.sqrt(sum(g*g for g in k.grad)); gs = min(1.0, 1.0/gn) if gn > 0 else 1.0
        for i in range(k.n_params):
            mm = 0.9*m[i] + k.grad[i]*gs; m[i] = mm; k.params[i] -= lr*mm

tr, te = gen(800, 10), gen(300, 777)
k = NativeKernel(V, 64, 2, 6); init_kernel_weights(k, seed=1)
train(k, tr, 1500, 0.05, 1)

def logits(seq):
    return k.forward(seq, targets=None, want_logits=True)[-1]

def softmax(lg):
    mx = max(lg); e = [math.exp(v-mx) for v in lg]; s = sum(e)
    return [v/s for v in e]

def kl(p, q):
    return sum(a*math.log2(a/b) for a, b in zip(p, q) if a > 0 and b > 0)

print("Switch ONLY the query key; the pair list above it is identical.")
print(f"{'example':<10} {'KL between the two answers':>28} {'prediction changes?':>22}")
kls = []
changed = 0
for n, (seq, pr) in enumerate(te[:40]):
    (k1, v1), (k2, v2) = pr[0], pr[1]
    # query k1 vs query k2: identical prefix, different query, different correct answer
    p1 = softmax(logits(seq + [k1]))
    p2 = softmax(logits(seq + [k2]))
    d = kl(p1, p2)
    kls.append(d)
    a1 = max(range(V), key=lambda j: p1[j]); a2 = max(range(V), key=lambda j: p2[j])
    changed += (a1 != a2)
    if n < 5:
        print(f"  {n:<8} {d:>28.5f} {'yes' if a1 != a2 else 'no':>22}")
print(f"\nmean KL when the query changes: {statistics.mean(kls):.5f} bits")
print(f"predictions that changed at all: {changed}/40")
print("\ninterpretation: 0.000 bits means the answer distribution is completely")
print("independent of which key was asked about.")

# compare against a task the model DOES solve (constant answer) as a control
print("\ncontrol: same measurement on the CONSTANT-answer task (which it solves)")
def gen_c(n, seed):
    rng = random.Random(seed); out = []
    for _ in range(n):
        ks = rng.sample(KEYS, 2); vs = [rng.choice(VALS) for _ in range(2)]
        pr = list(zip(ks, vs)); rng.shuffle(pr)
        out.append(([t for p in pr for t in p] + [SEP], pr))
    return out
kc = NativeKernel(V, 64, 2, 6); init_kernel_weights(kc, seed=1)
rng = random.Random(1); m = [0.0]*kc.n_params
ctr = gen_c(400, 1)
for step in range(600):
    kc.zero_grad()
    for _ in range(32):
        seq, pr = ctr[rng.randrange(len(ctr))]
        qi = rng.randrange(2)
        full = seq + [pr[qi][0]]; tg = full[1:] + [300]
        kc.forward(full, targets=tg, want_logits=False); kc.backward(full, tg, scale=1.0/32)
    gn = math.sqrt(sum(g*g for g in kc.grad)); gs = min(1.0, 1.0/gn) if gn > 0 else 1.0
    for i in range(kc.n_params):
        mm = 0.9*m[i] + kc.grad[i]*gs; m[i] = mm; kc.params[i] -= 0.05*mm
ok = 0
for seq, pr in gen_c(100, 2):
    for qi in (0, 1):
        lg = kc.forward(seq + [pr[qi][0]], targets=None, want_logits=True)[-1]
        ok += (max(range(V), key=lambda j: lg[j]) == 300)
print(f"  constant-answer accuracy: {ok/200:.3f}  (this task needs no query conditioning)")
json.dump({"mean_kl_query_change": statistics.mean(kls),
           "predictions_changed": changed}, open("/tmp/m23/query_influence.json", "w"), indent=1)

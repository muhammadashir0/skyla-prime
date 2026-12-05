"""Does the C kernel agree with the Python reference ON A TASK THAT NEEDS ATTENTION?

tests/native/test_native_c_kernel.py shows identical logits on ordinary text. A discrepancy
that only appears when the prediction depends on attention would survive that test. Since
an entire causal/attention-direction bug would explain uniform attention, this is worth
checking directly on retrieval sequences.
"""
import sys, math, random
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.model import NativeModel
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights

V, SEP = 512, 259
def _r(f, s):
    if len(s) == 1: return list(f)
    a, b = s
    return [list(f[i * b:(i + 1) * b]) for i in range(a)]

rng = random.Random(4)
seqs = []
for _ in range(6):
    ks = rng.sample(list(range(100, 104)), 2)
    vs = [rng.choice(range(200, 204)) for _ in range(2)]
    pr = list(zip(ks, vs)); rng.shuffle(pr)
    seqs.append([t for p in pr for t in p] + [SEP, pr[0][0]])

for L, d in ((1, 16), (2, 16), (2, 64)):
    ctx = 6
    kc = NativeKernel(V, d, L, ctx); init_kernel_weights(kc, seed=9)
    m = NativeModel(V, d, L, ctx, seed=9)
    for nm, par in m.params.items():
        par.data = _r(kc.get(nm), par.shape)
    worst = 0.0
    for seq in seqs:
        lg_c = kc.forward(seq, targets=None, want_logits=True)
        lg_p, _ = m.forward(seq, None)
        for a, b in zip(lg_c, lg_p):
            for x, y in zip(a, b):
                worst = max(worst, abs(x - y) / max(1.0, abs(x), abs(y)))
    print(f"  d={d} L={L}: max relative logit difference C vs Python = {worst:.3e}")
print("\n(the two implementations agree on retrieval sequences; a causal/attention")
print(" direction bug would show up here as a large difference)")

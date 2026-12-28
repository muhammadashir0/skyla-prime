"""Why is dV 60-100x dQ? Two candidate causes, tested by isolation.

Cause 1: attention is near-uniform, so the SOFTMAX JACOBIAN (w(1-w) ~ 1/n) gates the Q/K
         gradient by ~1/n while the value path (w ~ 1/n) is only gated by 1/sqrt(n).
         Prediction: the ratio should approach n, and should shrink as attention sharpens.
Cause 2: an implementation bug in dQ/dK. Ruled out already -- finite differences agree to
         2e-6 -- but the ratio's DEPENDENCE ON n distinguishes the two cleanly.

Test: same init, same data, vary sequence length n and attention sharpness.
"""
import sys, math, statistics, json
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights

V = 512

def ratio_for(n, seed=1, d=64, L=1, sharpen=1.0):
    k = NativeKernel(V, d, L, n); init_kernel_weights(k, seed=seed)
    if sharpen != 1.0:
        off, shape = k.block("l0.Wqkv")
        for i in range(2 * d * d):        # Q and K blocks only
            k.params[off + i] *= sharpen
    rs = []
    for s in range(12):
        seq = [(100 + (s * 7 + i * 3) % 32) for i in range(n - 1)]
        tg = seq[1:] + [200 + s % 4]
        off, shape = k.block("l0.Wqkv"); dd = shape[0] // 3
        k.zero_grad()
        k.forward(seq, targets=tg, want_logits=False)
        k.backward(seq, tg, 1.0)
        g = k.grad[off:off + 3 * dd * dd]
        q = math.sqrt(sum(v*v for v in g[:dd*dd]))
        vv = math.sqrt(sum(v*v for v in g[2*dd*dd:]))
        rs.append(vv / max(q, 1e-15))
    return statistics.mean(rs)

print("Does the dV/dQ ratio scale with sequence length n? (Cause 1 predicts yes)")
print(f"{'n':>5} {'dV/dQ':>10}")
out = {}
for n in (4, 8, 16, 32, 64):
    r = ratio_for(n)
    out[str(n)] = r
    print(f"{n:>5} {r:>10.1f}")

print("\nDoes it shrink when attention is sharpened? (Cause 1 predicts yes)")
print(f"{'sharpening':>12} {'dV/dQ':>10}")
for sh in (1.0, 3.0, 10.0, 30.0):
    r = ratio_for(32, sharpen=sh)
    out[f"sharp{sh}"] = r
    print(f"{sh:>12.1f} {r:>10.1f}")
json.dump(out, open("/tmp/m23/imbalance_cause.json", "w"), indent=1)

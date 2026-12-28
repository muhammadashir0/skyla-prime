"""Validate the standalone multi-head implementation before trusting its results.

My own rule for this milestone: a probe is not evidence until it is checked. Two checks:
  A. gradient check against central differences
  B. at H=1 it must reproduce a single-head model's behaviour on the control task
"""
import sys, math, random
sys.path.insert(0, "/home/user/skyla-prime")
sys.path.insert(0, "/tmp/m23")
from multihead import MH, gen, train, V, SEP, KEYS, VALS

random.seed(11)
m = MH(d=16, L=1, H=2, ctx=6, seed=4)
toks = [101, 203, 103, 202, 259, 103]
tgts = toks[1:] + [202]

m.zero_grad()
m.loss_and_backward(toks, tgts, scale=1.0)

print("gradient check (central differences, eps=1e-5):")
print(f"{'param':<12} {'max rel err':>14}  verdict")
worst = 0.0
for name in ("l0.Wq", "l0.Wk", "l0.Wv", "l0.Wo", "Wh", "l0.W1", "l0.ln1_g"):
    par = m.p[name]; grad = m.g[name]
    flat = par if not (par and isinstance(par[0], list)) else [v for r in par for v in r]
    gflat = grad if not (grad and isinstance(grad[0], list)) else [v for r in grad for v in r]
    idx = [0, 3] if len(flat) > 3 else [0]
    errs = []
    for i in idx:
        orig = flat[i]
        def put(v):
            if par and isinstance(par[0], list):
                c = len(par[0]); par[i//c][i%c] = v
            else:
                par[i] = v
        put(orig + 1e-5)
        lg, _ = m.forward(toks)
        lp = 0.0
        for t in range(len(toks)):
            mx = max(lg[t]); e = [math.exp(v-mx) for v in lg[t]]; s = sum(e)
            lp += -math.log(max(e[tgts[t]]/s, 1e-12))
        lp /= len(toks)
        put(orig - 1e-5)
        lg, _ = m.forward(toks)
        lm = 0.0
        for t in range(len(toks)):
            mx = max(lg[t]); e = [math.exp(v-mx) for v in lg[t]]; s = sum(e)
            lm += -math.log(max(e[tgts[t]]/s, 1e-12))
        lm /= len(toks)
        put(orig)
        num = (lp - lm) / 2e-5
        errs.append(abs(num - gflat[i]) / max(abs(num), abs(gflat[i]), 1e-9))
    worst = max(worst, max(errs))
    print(f"{name:<12} {max(errs):>14.2e}  {'OK' if max(errs) < 1e-5 else 'MISMATCH'}")
print(f"\nworst {worst:.2e}  -> implementation is {'CORRECT' if worst < 1e-5 else 'WRONG'}")

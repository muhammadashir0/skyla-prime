"""Gradient-check ALL FOUR positional variants before using any of them for a claim.

M23 taught me this the hard way: my first multi-head backward was garbage (1.9 relative
error) and I nearly published "multi-head fails" from a broken model. Every variant here is
checked against central differences on the FULL masked loss, including the RoPE rotation
transpose and the relative-bias gradient.
"""
import sys, math
sys.path.insert(0, "/tmp/m24")
from transformer_variants import Var

toks = [101, 203, 103, 202, 259, 103]
tgts = toks[1:] + [202]
weights = [0.0, 0.0, 0.0, 0.0, 0.0, 6.0]

def L(m):
    logits, _ = m.forward(toks)
    tot = 0.0
    for t in range(len(toks)):
        lg = logits[t]; mx = max(lg)
        e = [math.exp(v - mx) for v in lg]; sm = sum(e)
        p = e[tgts[t]] / sm
        tot += -math.log(max(p, 1e-12)) * weights[t]
    return tot / sum(weights)

for kind in ("absolute", "none", "relative", "rope"):
    m = Var(kind, d=16, L=1, ctx=6, seed=4)
    m.zero_grad()
    m.loss_and_backward(toks, tgts, weights=weights, scale=1.0)
    names = ["l0.Wq", "l0.Wk", "l0.Wv", "l0.Wo", "Wh", "tok"]
    if kind == "absolute": names.append("pos")
    if kind == "relative": names.append("rel")
    worst = 0.0
    print(f"\n{kind}:")
    for name in names:
        par, grad = m.P[name], m.G[name]
        flat = par if not (par and isinstance(par[0], list)) else [v for r in par for v in r]
        gflat = grad if not (grad and isinstance(grad[0], list)) else \
                [v for r in grad for v in r]
        errs = []
        for i in (0, 3):
            if i >= len(flat): continue
            orig = flat[i]
            def put(v):
                if par and isinstance(par[0], list):
                    c = len(par[0]); par[i // c][i % c] = v
                else:
                    par[i] = v
            eps = 1e-5
            put(orig + eps); lp = L(m)
            put(orig - eps); lm = L(m)
            put(orig)
            num = (lp - lm) / (2 * eps)
            errs.append(abs(num - gflat[i]) / max(abs(num), abs(gflat[i]), 1e-9))
        worst = max(worst, max(errs))
        print(f"   {name:<8} {max(errs):>10.2e}  {'OK' if max(errs) < 1e-4 else 'MISMATCH'}")
    print(f"   WORST {worst:.2e} -> {'CORRECT' if worst < 1e-4 else 'WRONG'}")

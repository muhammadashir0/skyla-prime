"""Tighten the Wqkv gradient check.

1.06e-4 relative error on Wqkv is above my 1e-4 bar and needs explaining, not excusing.
Two candidate causes: finite-difference truncation error (eps too large for a quantity with
high curvature), or a genuine error localised to the Q/K block. Distinguish by sweeping eps:
a numerical artefact shrinks as eps^2 until round-off dominates; a real bug stays put.
Also check the Q, K and V blocks separately, since they enter the backward pass differently.
"""
import sys, math, json
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.model import NativeModel

def flat(p):
    """p may be a Param or a raw nested-list gradient."""
    d = p.data if hasattr(p, "data") else p
    return d[:] if not (d and isinstance(d[0], list)) else [v for r in d for v in r]

def setf(p, vals):
    if p.data and isinstance(p.data[0], list):
        c = len(p.data[0])
        for i, v in enumerate(vals): p.data[i // c][i % c] = v
    else:
        for i, v in enumerate(vals): p.data[i] = v

m = NativeModel(512, 16, 2, 8, seed=3)
toks = [101, 203, 103, 202, 259, 103, 0, 0]
tgts = toks[1:] + [202]
for p in m.params.values(): p.zero_grad()
l, _, cache = m.forward(toks, tgts)
m.backward(cache)

par = m.params["l0.Wqkv"]
grad = flat(par.grad)
d = m.d_model
labels = {0: "Q[0]", 1: "Q[1]", d * d: "K[0]", 2 * d * d: "V[0]"}
print("eps sweep on l0.Wqkv, per block:")
print(f"{'eps':>8} " + " ".join(f"{lab:>10}" for lab in labels.values()))
rows = []
for eps in (1e-4, 1e-5, 1e-6, 1e-7, 1e-8):
    line = []
    for i in labels:
        data = flat(par); orig = data[i]
        data[i] = orig + eps; setf(par, data)
        lp, _, _ = m.forward(toks, tgts)
        data = flat(par); data[i] = orig - eps; setf(par, data)
        lm, _, _ = m.forward(toks, tgts)
        data = flat(par); data[i] = orig; setf(par, data)
        num = (lp - lm) / (2 * eps)
        ana = grad[i]
        line.append(abs(num - ana) / max(abs(num), abs(ana), 1e-12))
    rows.append({"eps": eps, **{k: v for k, v in zip(labels.values(), line)}})
    print(f"{eps:>8.0e} " + " ".join(f"{v:>10.2e}" for v in line))

best = min(min(r["Q[0]"], r["K[0]"], r["V[0]"], r["Q[1]"]) for r in rows)
print(f"\nbest achievable relative error: {best:.2e}")
print("if this falls well below 1e-4 at some eps, the earlier 1.06e-4 was truncation")
print("error, not a gradient bug.")
json.dump(rows, open("/tmp/m23/gradcheck2.json", "w"), indent=1)

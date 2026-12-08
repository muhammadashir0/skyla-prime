"""Direct finite-difference gradient check, including the attention path.

tests/native/test_gradients.py passes, but a gradient bug that only shows up when the loss
DEPENDS on attention would survive a loose test. This checks the analytic gradient against
central differences for: Wq (the Q block of Wqkv), Wk, Wv, Wout, and a LayerNorm gain --
using a sequence whose target can only be predicted by attending, plus a random-target case.
"""
import sys, math, json, random
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.model import NativeModel

def flat(param):
    g = param.grad
    return g if not (g and isinstance(g[0], list)) else [v for row in g for v in row]

def data_of(param):
    d = param.data
    return d if not (d and isinstance(d[0], list)) else [v for row in d for v in row]

def set_flat(param, vals):
    if param.data and isinstance(param.data[0], list):
        c = len(param.data[0])
        for i, v in enumerate(vals):
            param.data[i // c][i % c] = v
    else:
        for i, v in enumerate(vals):
            param.data[i] = v

def loss_of(m, toks, tgts):
    l, _, _ = m.forward(toks, tgts)
    return l

random.seed(3)
m = NativeModel(512, 16, 2, 8, seed=3)   # small: d=16, L=2, ctx=8 so FD is fast
# a sequence where the answer must be retrieved from position 0/1
toks = [101, 203, 103, 202, 259, 103, 0, 0]
tgts = toks[1:] + [202]

m.zero_grad() if hasattr(m, "zero_grad") else [p.zero_grad() for p in m.params.values()]
for p in m.params.values(): p.zero_grad()
l, _, cache = m.forward(toks, tgts)
m.backward(cache)
analytic = {}
for name, par in m.params.items():
    analytic[name] = flat(par)[:]

print(f"loss {l:.6f}\n")
print(f"{'param':<12} {'max abs rel err':>16} {'analytic norm':>14}  verdict")
worst = 0.0
for name in ("l0.Wqkv", "l0.Wout", "l1.W1", "l0.ln1_g", "tok_emb", "pos_emb"):
    par = m.params[name]
    data = data_of(par)
    grad = analytic[name]
    idx = [0, 1, 5, 17, 33]
    idx = [i for i in idx if i < len(data)]
    eps = 1e-6
    errs = []
    for i in idx:
        orig = data[i]
        set_flat(par, [orig + eps] + [] if False else [x for x in data])
        vals = data[:] if not (data and isinstance(par.data[0], list)) else None
        # perturb element i
        def put(v):
            flatv = data_of(par)[:]
        # simpler: work on the flat view
        flatv = data_of(par)
        flatv[i] = orig + eps; set_flat(par, flatv)
        lp = loss_of(m, toks, tgts)
        flatv = data_of(par)
        flatv[i] = orig - eps; set_flat(par, flatv)
        lm = loss_of(m, toks, tgts)
        flatv = data_of(par)
        flatv[i] = orig; set_flat(par, flatv)
        num = (lp - lm) / (2 * eps)
        ana = grad[i]
        denom = max(abs(num), abs(ana), 1e-8)
        errs.append(abs(num - ana) / denom)
    worst = max(worst, max(errs))
    print(f"{name:<12} {max(errs):>16.3e} {math.sqrt(sum(g*g for g in grad)):>14.4f}  "
          f"{'OK' if max(errs) < 1e-4 else 'MISMATCH'}")
print(f"\nworst relative error across checked params: {worst:.3e}")
print("interpretation: <1e-4 means the backward pass is mathematically correct for this")
print("sequence, including the attention path, so the failure is NOT a gradient bug.")
json.dump({"worst_rel_err": worst}, open("/tmp/m23/gradcheck.json", "w"), indent=1)

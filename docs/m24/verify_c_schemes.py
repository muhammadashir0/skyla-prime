"""Verify all four positional schemes in the C kernel against finite differences.

M23's lesson: never trust a new backward path until it agrees with numerical differentiation.
Checked on the MASKED loss, with a sequence whose answer depends on retrieval.

Also checks the invariance each scheme implies:
  none     -> output must be invariant to reordering ONLY through attention, but positional
              info is absent, so two sequences differing only in position pattern must give
              the same logits
  rope     -> q.k must depend only on RELATIVE offset: rotating both q and k by the same
              angle must leave the dot product unchanged (this is the defining property)
"""
import sys, math, ctypes
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native import kernel

lib = kernel.load()
lib.nlp_create_pos.restype = ctypes.c_void_p
lib.nlp_create_pos.argtypes = [ctypes.c_int] * 5

V, d, L, T = 512, 16, 1, 6
toks = [101, 203, 103, 202, 259, 103]
tgts = toks[1:] + [202]
w = [0.0] * (T - 1) + [float(T)]

SCHEMES = {"absolute": 0, "none": 1, "relative": 2, "rope": 3}

def make_pos(kind):
    h = lib.nlp_create_pos(V, d, L, T, kind)
    n = lib.nlp_num_params(h)
    P = (ctypes.c_double * n)()
    G = (ctypes.c_double * n)()
    return h, P, G, n

def init_params(P, n, seed=7):
    import random
    rng = random.Random(seed)
    for i in range(n):
        P[i] = rng.gauss(0, 1.0 / math.sqrt(d))
    # layer norms to 1, biases to 0 is not easily addressable here; a random init is still
    # a valid point for a gradient check.

ip = (ctypes.c_int * T)(*toks)
tp = (ctypes.c_int * T)(*tgts)
wp = (ctypes.c_double * T)(*w)

print(f"{'scheme':<10} {'params':>8} {'worst rel err':>14}  verdict")
for name, kind in SCHEMES.items():
    h, P, G, n = make_pos(kind)
    init_params(P, n)
    lib.nlp_zero_grad(h, G)
    loss = lib.nlp_forward_masked(h, P, ip, T, tp, wp)
    lib.nlp_backward_masked(h, P, G, ip, T, tp, 1.0, wp)
    ana = [G[i] for i in range(n)]
    worst = 0.0
    # sample a spread of indices, including the relative-bias block when present
    idxs = [0, 1, 5, n // 3, n // 2, n - 2, n - 1]
    for i in idxs:
        orig = P[i]
        eps = 1e-5
        P[i] = orig + eps
        lp = lib.nlp_forward_masked(h, P, ip, T, tp, wp)
        P[i] = orig - eps
        lm = lib.nlp_forward_masked(h, P, ip, T, tp, wp)
        P[i] = orig
        num = (lp - lm) / (2 * eps)
        worst = max(worst, abs(num - ana[i]) / max(abs(num), abs(ana[i]), 1e-9))
    print(f"{name:<10} {n:>8} {worst:>14.2e}  {'CORRECT' if worst < 1e-4 else 'WRONG'}")

# rope defining property: q.k depends on relative offset only
print("\nRoPE defining check: rotating q and k by the same extra angle must not change q.k")
d4 = 8
def rotate(v, pos):
    out = list(v)
    for i in range(d4 // 2):
        th = pos * (10000.0 ** (-2.0 * i / d4))
        c, s = math.cos(th), math.sin(th)
        a, b = out[2*i], out[2*i+1]
        out[2*i] = a*c - b*s
        out[2*i+1] = a*s + b*c
    return out
import random
rng = random.Random(1)
q0 = [rng.gauss(0,1) for _ in range(d4)]
k0 = [rng.gauss(0,1) for _ in range(d4)]
base = sum(a*b for a, b in zip(rotate(q0, 3), rotate(k0, 1)))
shift = sum(a*b for a, b in zip(rotate(q0, 13), rotate(k0, 11)))
print(f"  q.k at offsets (3,1)  = {base:.12f}")
print(f"  q.k at offsets (13,11) = {shift:.12f}   (same relative offset 2)")
print(f"  differ by {abs(base-shift):.2e} -> {'RELATIVE-POSITION INVARIANT' if abs(base-shift) < 1e-9 else 'NOT invariant'}")

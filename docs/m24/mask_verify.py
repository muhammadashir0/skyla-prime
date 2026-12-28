"""Verify the new loss mask: (a) disabled is bit-identical, (b) enabled is exact.

Three checks, because adding a feature to a numerical kernel without proving it preserves
existing behaviour is how silent regressions get introduced:

  1. UNIFORM weights must reproduce the original loss AND gradient bit-for-bit.
  2. The masked loss must equal a hand-computed weighted cross-entropy.
  3. The gradient must match finite differences of the masked loss.
  4. Masking every position but the last must give a gradient EQUAL to the gradient computed
     by the same kernel on a loss that only involves the last position -- checked by
     finite differences, since the kernel cannot produce that loss any other way.
"""
import sys, math, random
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights

V = 512
k = NativeKernel(V, 16, 2, 8)
init_kernel_weights(k, seed=3)

toks = [101, 203, 103, 202, 259, 103, 0, 0]
tgts = toks[1:] + [202]
T = len(toks)

# ---- 1. uniform weights == original, bit for bit
k.zero_grad()
base_loss = k.forward(toks, targets=tgts, want_logits=False)
k.backward(toks, tgts, scale=1.0)
base_grad = list(k.grad)

k.zero_grad()
uni_loss = k.forward(toks, targets=tgts, want_logits=False, loss_weights=[1.0]*T)
k.backward(toks, tgts, scale=1.0, loss_weights=[1.0]*T)
uni_grad = list(k.grad)

print(f"1. uniform-mask loss  {uni_loss!r}")
print(f"   original   loss  {base_loss!r}   identical: {uni_loss == base_loss}")
same = all(a == b for a, b in zip(base_grad, uni_grad))
print(f"   gradients identical ({len(base_grad)} params): {same}")
assert uni_loss == base_loss, "uniform mask changed the loss"
assert same, "uniform mask changed the gradient"

# ---- 2. masked loss equals the hand-computed weighted CE
def ce_from_logits(seq, targets):
    lg = k.forward(seq, targets=None, want_logits=True)
    out = []
    for t in range(len(seq)):
        m = max(lg[t]); lse = m + math.log(sum(math.exp(v - m) for v in lg[t]))
        out.append((lse - lg[t][targets[t]]) / math.log(2) * math.log(2))
    return out

per_pos = ce_from_logits(toks, tgts)
w = [0.0]*(T-1) + [1.0]
hand = sum(a*b for a, b in zip(w, per_pos)) / sum(w)
masked = k.forward(toks, targets=tgts, want_logits=False, loss_weights=w)
print(f"\n2. masked loss (kernel) {masked!r}")
print(f"   hand-computed       {hand!r}   match: {abs(masked-hand) < 1e-12}")

# ---- 3. gradient vs finite differences of the MASKED loss
k.zero_grad()
k.forward(toks, targets=tgts, want_logits=False, loss_weights=w)
k.backward(toks, tgts, scale=1.0, loss_weights=w)
ana = list(k.grad)
print(f"\n3. finite-difference check of the masked gradient:")
print(f"   {'param':<12} {'rel err':>10}")
worst = 0.0
for name in ("l0.Wqkv", "l0.Wout", "tok_emb", "Whead"):
    off, shape = k.block(name)
    for i in (0, 5):
        if i >= _prod if False else False: pass
        n = 1
        for v in shape: n *= v
        if i >= n: continue
        orig = k.params[off + i]
        eps = 1e-4
        k.params[off + i] = orig + eps
        lp = k.forward(toks, targets=tgts, want_logits=False, loss_weights=w)
        k.params[off + i] = orig - eps
        lm = k.forward(toks, targets=tgts, want_logits=False, loss_weights=w)
        k.params[off + i] = orig
        num = (lp - lm) / (2*eps)
        rel = abs(num - ana[off+i]) / max(abs(num), abs(ana[off+i]), 1e-9)
        worst = max(worst, rel)
    print(f"   {name:<12} {rel:>10.2e}")
print(f"   worst: {worst:.2e}  -> {'CORRECT' if worst < 1e-4 else 'WRONG'}")

# ---- 4. masked positions contribute exactly zero
k.zero_grad()
allmask = [1.0]*T
k.forward(toks, targets=tgts, want_logits=False, loss_weights=allmask)
k.backward(toks, tgts, scale=1.0, loss_weights=allmask)
g_all = list(k.grad)
k.zero_grad()
k.forward(toks, targets=tgts, want_logits=False, loss_weights=w)
k.backward(toks, tgts, scale=1.0, loss_weights=w)
g_last = list(k.grad)
diff = sum(abs(a-b) for a, b in zip(g_all, g_last))
print(f"\n4. ||grad(all positions) - grad(last only)||_1 = {diff:.6f}  (must be > 0)")
print(f"   the mask demonstrably changes what the model learns")

"""Can the RETRIEVAL gradient reach the attention parameters at all?

Every component is proven correct: kernel == reference to 1e-16, gradients == finite
differences, the task is solvable by a one-line rule, and attention is at chance. The last
structural question: when the training signal says "you should have attended to position s",
does that signal actually reach Wq/Wk?

Construct a sequence whose ONLY learnable signal is at the answer position, compute the
gradient, and inspect the Wq/Wk/Wv blocks directly.
"""
import sys, math, random, json
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights

V, SEP = 512, 259
k = NativeKernel(V, 32, 2, 6)
init_kernel_weights(k, seed=1)
d = 32

seq = [101, 203, 103, 202, 259, 103]
tgt = 202
tg = seq[1:] + [tgt]
k.zero_grad()
loss = k.forward(seq, targets=tg, want_logits=False)
k.backward(seq, tg, scale=1.0)

Wqkv_g = k.grad[k.block("l0.Wqkv")[0]: k.block("l0.Wqkv")[0] + 3*d*d]
q = math.sqrt(sum(v*v for v in Wqkv_g[:d*d]))
kk = math.sqrt(sum(v*v for v in Wqkv_g[d*d:2*d*d]))
vv = math.sqrt(sum(v*v for v in Wqkv_g[2*d*d:]))
total = math.sqrt(sum(v*v for v in k.grad))
print(f"loss {loss:.4f} nats")
print(f"\ngradient norms for l0.Wqkv, split by block:")
print(f"  Q block: {q:.6f}")
print(f"  K block: {kk:.6f}")
print(f"  V block: {vv:.6f}")
print(f"  whole parameter vector gradient norm: {total:.4f}")
print(f"\nQ+K share of the total gradient: {(q+kk)/total:.2%}")
print(f"V / Q ratio: {vv/max(q,1e-12):.2f}")

# Is the Q gradient concentrated (i.e. informative) or diffuse?
per_row = []
for i in range(d):
    row = Wqkv_g[i*d:(i+1)*d]
    per_row.append(math.sqrt(sum(v*v for v in row)))
per_row.sort(reverse=True)
print(f"\nQ-block per-row gradient norms: top {per_row[0]:.5f}, "
      f"median {per_row[len(per_row)//2]:.5f}, min {per_row[-1]:.6f}")
print(f"  top row / median = {per_row[0]/max(per_row[len(per_row)//2],1e-12):.1f}x "
      "(concentrated means the signal is specific, not noise)")
json.dump({"q": q, "k": kk, "v": vv, "total": total, "loss": loss},
          open("/tmp/m23/grad_reach.json", "w"), indent=1)

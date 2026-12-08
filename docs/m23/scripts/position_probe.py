"""M23 §3: is position information USABLE, or merely present?

M22 found the champion gains nothing from context beyond ~16 tokens. One hypothesis is an
implementation defect in the position channel. The kernel adds a learned positional
embedding `pos_emb[t]` to the token embedding, so positions are *present* -- but present is
not the same as usable, and a learned table can collapse to a near-constant vector while
still passing a "does a table exist" audit.
"""
import sys, math, json, statistics
from pathlib import Path
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.train_kernel import load_weights

ROOT = Path("/home/user/skyla-prime")
CKPT = ROOT / "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json"

k = load_weights(CKPT)
d = len(k.get("pos_emb")) // k.T
pos = k.get("pos_emb")
tok = k.get("tok_emb")
T = k.T
print(f"params {k.n_params:,}  V {k.V}  d {d}  T {T}")

pos_v = [pos[t * d:(t + 1) * d] for t in range(T)]
tok_v = [tok[t * d:(t + 1) * d] for t in range(k.V)]

def norm(v): return math.sqrt(sum(x * x for x in v))
def mean(v): return sum(v) / len(v)
def cos(a, b):
    na, nb = norm(a), norm(b)
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0

pos_norms = [norm(v) for v in pos_v]
tok_norms = [norm(v) for v in tok_v]
print(f"\npos_emb row norm: min {min(pos_norms):.4f} mean {mean(pos_norms):.4f} max {max(pos_norms):.4f}")
print(f"tok_emb row norm: min {min(tok_norms):.4f} mean {mean(tok_norms):.4f} max {max(tok_norms):.4f}")

# Are position vectors distinguishable from one another?
pc = []
for a in range(0, T, 8):
    for b in range(a + 1, T, 11):
        pc.append(cos(pos_v[a], pos_v[b]))
print(f"\npairwise cos(pos_a, pos_b): mean {mean(pc):+.4f}  "
      f"min {min(pc):+.4f}  max {max(pc):+.4f}  (|cos| near 1 => positions indistinguishable)")
absmean = mean([abs(x) for x in pc])
print(f"  mean |cos| = {absmean:.4f}")

# Is the position signal large enough to matter relative to the token signal?
ratio = mean(pos_norms) / mean(tok_norms)
print(f"\nrelative magnitude  ||pos|| / ||tok|| = {ratio:.4f}")

# The decisive test: does changing only the POSITION of a token change its prediction?
def last_logits(model, ids):
    return model.forward(ids, targets=None, want_logits=True)[-1]

def kl_bits(p, q):
    m = max(p); import math as _m
    lp = [v - (m + _m.log(sum(_m.exp(x - m) for x in p))) for v in p]
    mq = max(q)
    lq = [v - (mq + _m.log(sum(_m.exp(x - mq) for x in q))) for v in q]
    return sum(_m.exp(a) * (a - b) for a, b in zip(lp, lq)) / _m.log(2)

# same token, different position: prefix it with k copies of a filler token
filler = 259
probe_tok = 300
print("\nprediction for the SAME token at DIFFERENT positions (KL in bits):")
base_len = 40
for extra in (0, 1, 4, 16, 64):
    ids = [filler] * (base_len + extra) + [probe_tok]
    if len(ids) > T:
        print(f"  +{extra:>3} filler: exceeds ctx, skipped"); continue
    lg = last_logits(k, ids)
    if extra == 0:
        ref = lg
    print(f"  position {base_len + extra:>3}: KL vs position {base_len} = {kl_bits(ref, lg):6.4f} bits")

out = {
    "pos_norm_mean": mean(pos_norms), "tok_norm_mean": mean(tok_norms),
    "pos_tok_ratio": ratio, "mean_abs_cos_positions": absmean,
}
json.dump(out, open("/tmp/m23/position_probe.json", "w"), indent=1)

"""Confirm the Q/K-vs-V gradient imbalance systematically.

One sequence proves nothing. This measures, over many real retrieval examples and over
training, the ratio ||dL/dV|| / ||dL/dQ|| in the attention projection. If V dominates by
two orders of magnitude, SGD will always move the value path first and attention selection
last -- and on a task with a small time budget, selection never happens.

Also measures the same ratio on the REAL corpus, to see whether the imbalance is a property
of the task or a property of the architecture.
"""
import sys, math, random, statistics, json
from pathlib import Path
sys.path.insert(0, "/home/user/skyla-prime")
sys.path.insert(0, "/tmp/m23")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights, load_weights
from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer

V, SEP = 512, 259
KEYS, VALS = list(range(100, 104)), list(range(200, 204))

def gen(n, seed):
    rng = random.Random(seed); out = []
    for _ in range(n):
        ks = rng.sample(KEYS, 2); vs = [rng.choice(VALS) for _ in range(2)]
        pr = list(zip(ks, vs)); rng.shuffle(pr)
        seq = [t for p in pr for t in p] + [SEP]
        qi = rng.randrange(2); out.append((seq + [pr[qi][0]], pr[qi][1]))
    return out

def qkv_ratio(k, seq, tgt):
    d = k.d * 0
    off, shape = k.block("l0.Wqkv")
    d = shape[0] // 3
    tg = seq[1:] + [tgt]
    k.zero_grad()
    k.forward(seq, targets=tg, want_logits=False)
    k.backward(seq, tg, scale=1.0)
    g = k.grad[off:off + 3 * d * d]
    q = math.sqrt(sum(v*v for v in g[:d*d]))
    kk = math.sqrt(sum(v*v for v in g[d*d:2*d*d]))
    vv = math.sqrt(sum(v*v for v in g[2*d*d:]))
    return q, kk, vv

print("RETRIEVAL task, untrained init, l0 and l1:")
data = gen(60, 3)
k = NativeKernel(V, 64, 2, 6); init_kernel_weights(k, seed=1)
for layer in (0, 1):
    name = f"l{layer}.Wqkv"
    rs = []
    for seq, tgt in data:
        off, shape = k.block(name); d = shape[0] // 3
        tg = seq[1:] + [tgt]
        k.zero_grad(); k.forward(seq, targets=tg, want_logits=False); k.backward(seq, tg, 1.0)
        g = k.grad[off:off + 3 * d * d]
        q = math.sqrt(sum(v*v for v in g[:d*d]))
        kk = math.sqrt(sum(v*v for v in g[d*d:2*d*d]))
        vv = math.sqrt(sum(v*v for v in g[2*d*d:]))
        rs.append((q, kk, vv))
    Q = statistics.mean(r[0] for r in rs); K = statistics.mean(r[1] for r in rs)
    Vv = statistics.mean(r[2] for r in rs)
    print(f"  {name}: ||dQ|| {Q:.5f}  ||dK|| {K:.5f}  ||dV|| {Vv:.5f}   "
          f"V/Q = {Vv/max(Q,1e-15):.1f}x")

print("\nREAL CORPUS, champion checkpoint:")
ROOT = Path("/home/user/skyla-prime")
docs, _ = D.load_documents(); by = {d.doc_id: d for d in docs}
man = D.SplitManifest.load(str(ROOT / "skyla/native/manifests/m14-split-v1.json"))
tok = NativeTokenizer.load(str(ROOT / "skyla/native/manifests/nvtok-v1.json"))
tr = [by[k] for k, v in man.documents.items() if v["split"] == "train"]
ids = tok.encode(tr[0].text)[:128]
kc = load_weights(ROOT / "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json")
for layer in (0, 1, 2):
    name = f"l{layer}.Wqkv"
    off, shape = kc.block(name); d = shape[0] // 3
    kc.zero_grad()
    kc.forward(ids[:-1], targets=ids[1:], want_logits=False)
    kc.backward(ids[:-1], ids[1:], 1.0)
    g = kc.grad[off:off + 3 * d * d]
    q = math.sqrt(sum(v*v for v in g[:d*d]))
    kk = math.sqrt(sum(v*v for v in g[d*d:2*d*d]))
    vv = math.sqrt(sum(v*v for v in g[2*d*d:]))
    print(f"  {name}: ||dQ|| {q:.5f}  ||dK|| {kk:.5f}  ||dV|| {vv:.5f}   V/Q = {vv/max(q,1e-15):.1f}x")

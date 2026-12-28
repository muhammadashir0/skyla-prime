"""Decisive ablation: does attention contribute ANYTHING to the champion?

If replacing every attention output with the uniform average of values changes the loss
by almost nothing, then the trained model is not using attention at all -- it is a
bag-of-tokens/Markov model wearing a transformer's parameters. That single measurement
would explain all of M22: unusable long context, n-gram parity, and uniform layers.

Ablation is done in the Python reference (which exposes attention), with the reference
verified equal to the C kernel by tests/native/test_native_c_kernel.py.
"""
import sys, math, json, statistics
from pathlib import Path
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train_kernel import load_weights
from skyla.native.model import NativeModel, softmax, _matvec_batch

ROOT = Path("/home/user/skyla-prime")
docs, _ = D.load_documents(); by = {d.doc_id: d for d in docs}
man = D.SplitManifest.load(str(ROOT / "skyla/native/manifests/m14-split-v1.json"))
tok = NativeTokenizer.load(str(ROOT / "skyla/native/manifests/nvtok-v1.json"))
val = [by[k] for k, v in man.documents.items() if v["split"] == "val"]
ids = tok.encode(val[0].text)[:128]

def _reshape(flat, shape):
    if len(shape) == 1: return list(flat)
    r, c = shape
    return [list(flat[i * c:(i + 1) * c]) for i in range(r)]

def load_into(m, p):
    k = load_weights(p)
    for nm, par in m.params.items():
        par.data = _reshape(k.get(nm), par.shape)

def bits(logits, targets):
    tot = 0.0
    for t in range(len(targets)):
        p = softmax(logits[t])
        tot += -math.log2(max(p[targets[t]], 1e-12))
    return tot / len(targets)

def forward_uniform_attention(m, tokens, mode="normal"):
    """Reimplementation of NativeModel.forward with attention optionally neutralised."""
    P = m.params
    T = len(tokens)
    d = m.d_model
    inv_sqrt_d = 1.0 / math.sqrt(d)
    x = [[a + b for a, b in zip(P["tok_emb"].data[tokens[t]], P["pos_emb"].data[t])]
         for t in range(T)]
    for l in range(m.n_layer):
        p = f"l{l}."
        from skyla.native.model import layer_norm
        h = []; ln1_c = []
        for t in range(T):
            y, c = layer_norm(x[t], P[p + "ln1_g"].data, P[p + "ln1_b"].data)
            h.append(y); ln1_c.append(c)
        qkv = _matvec_batch(P[p + "Wqkv"].data, h)
        qkv = [[v + b for v, b in zip(row, P[p + "bqkv"].data)] for row in qkv]
        qs = [r[:d] for r in qkv]; ks = [r[d:2*d] for r in qkv]; vs = [r[2*d:] for r in qkv]
        attn_out = []
        for t in range(T):
            if mode == "uniform":
                # every position attends equally: is attention information-bearing?
                ctx_t = [sum(vs[s][i] for s in range(t + 1)) / (t + 1) for i in range(d)]
            else:
                scores = [sum(a * b for a, b in zip(qs[t], ks[s])) * inv_sqrt_d
                          for s in range(t + 1)]
                w = softmax(scores)
                ctx_t = [sum(w[s] * vs[s][i] for s in range(t + 1)) for i in range(d)]
            attn_out.append(ctx_t)
        proj = _matvec_batch(P[p + "Wout"].data, attn_out)
        proj = [[v + b for v, b in zip(row, P[p + "bout"].data)] for row in proj]
        x = [[a + b for a, b in zip(x[t], proj[t])] for t in range(T)]
        h2 = []
        for t in range(T):
            y, _ = layer_norm(x[t], P[p + "ln2_g"].data, P[p + "ln2_b"].data)
            h2.append(y)
        f1 = _matvec_batch(P[p + "W1"].data, h2)
        f1 = [[v + b for v, b in zip(row, P[p + "b1"].data)] for row in f1]
        act = [[v if v > 0 else 0.0 for v in row] for row in f1]
        f2 = _matvec_batch(P[p + "W2"].data, act)
        f2 = [[v + b for v, b in zip(row, P[p + "b2"].data)] for row in f2]
        x = [[a + b for a, b in zip(x[t], f2[t])] for t in range(T)]
    hf = []
    for t in range(T):
        y, _ = layer_norm(x[t], P["lnf_g"].data, P["lnf_b"].data)
        hf.append(y)
    logits = _matvec_batch(P["Whead"].data, hf)
    logits = [[v + b for v, b in zip(row, P["bhead"].data)] for row in logits]
    return logits

CKPTS = {
    "champion(M19)": ROOT / "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json",
    "M22-ctx128-s1": Path("/tmp/m22/ctx/final-ctx128.json"),
}
out = {}
for name, p in CKPTS.items():
    if not Path(p).exists(): continue
    m = NativeModel(512, 64, 3, 128)
    load_into(m, p)
    tgt = ids[1:]
    normal = bits(forward_uniform_attention(m, ids, "normal"), tgt)
    unif = bits(forward_uniform_attention(m, ids, "uniform"), tgt)
    # sanity: the reimplementation must match the model's own forward
    logits_ref, _ = m.forward(ids, None)
    ref = bits(logits_ref, tgt)
    print(f"\n=== {name}")
    print(f"  reference forward (must match reimplementation): {ref:.4f} bits")
    print(f"  my reimplementation, normal attention:           {normal:.4f} bits")
    print(f"  attention replaced by UNIFORM averaging:         {unif:.4f} bits")
    print(f"  -> cost of discarding attention entirely: {unif - normal:+.4f} bits")
    out[name] = {"ref": ref, "normal": normal, "uniform": unif,
                 "delta": unif - normal}
json.dump(out, open("/tmp/m23/attn_ablate.json", "w"), indent=1)

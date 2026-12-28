"""M23 §3: is attention SELECTIVE, or nearly uniform?

A model that cannot use long context either does not attend to distant tokens, or attends
to everything about equally -- which is the same as not attending. Attention entropy
separates the two: uniform attention over t+1 positions has entropy log2(t+1) bits, so
"entropy close to log2(t+1)" means the head is doing nothing but averaging.

Measured through the Python reference (`skyla/native/model.py`), whose attention cache is
exposed; the C kernel is verified numerically equivalent to it by tests/native/test_native_c_kernel.py.
"""
import sys, math, json, statistics
from pathlib import Path
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.model import NativeModel   # reference implementation
from skyla.native.train_kernel import load_weights

def _reshape(flat, shape):
    if len(shape) == 1:
        return list(flat)
    rows, cols = shape
    return [list(flat[r * cols:(r + 1) * cols]) for r in range(rows)]

ROOT = Path("/home/user/skyla-prime")
docs, _ = D.load_documents(); by = {d.doc_id: d for d in docs}
man = D.SplitManifest.load(str(ROOT / "skyla/native/manifests/m14-split-v1.json"))
tok = NativeTokenizer.load(str(ROOT / "skyla/native/manifests/nvtok-v1.json"))
val = [by[k] for k, v in man.documents.items() if v["split"] == "val"]
ids = tok.encode(val[0].text)[:96]

CKPTS = {
    "champion(M19)": ROOT / "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json",
    "M22-ctx128-s1": Path("/tmp/m22/ctx/final-ctx128.json"),
    "UNTRAINED-init": None,
}
out = {}
for name, p in CKPTS.items():
    m = NativeModel(vocab_size=512, d_model=64, n_layer=3, ctx=128, seed=5)
    if p is not None:
        if not Path(p).exists(): continue
        # copy checkpoint weights into the reference model by parameter name
        kk = load_weights(p)
        for name_p, par in m.params.items():
            par.data = _reshape(kk.get(name_p), par.shape)
    logits, cache = m.forward(ids, None)
    lc = cache["layer_caches"] if cache else None
    print(f"\n=== {name}  T={len(ids)}")
    if lc is None:
        print("  (forward cache shape unexpected; attrs:", [a for a in dir(m) if not a.startswith('_')][:12], ")")
        continue
    T = len(ids)
    for l, c in enumerate(lc):
        ents, dists, maxw = [], [], []
        for t in range(1, T):
            row = c["attn_cache"][t][0]
            pr = list(row)
            ent = -sum(q * math.log2(q) for q in pr if q > 0)
            ents.append(ent)
            dists.append(sum((t - i) * pr[i] for i in range(t + 1)))
            maxw.append(max(pr))
        uni = statistics.mean([math.log2(t + 1) for t in range(1, T)])
        out[f"{name}-L{l}"] = {"entropy": statistics.mean(ents), "uniform": uni,
                               "distance": statistics.mean(dists), "maxw": statistics.mean(maxw)}
        print(f"  layer {l}: entropy {statistics.mean(ents):5.2f} bits "
              f"(uniform {uni:5.2f}) | mean attended distance {statistics.mean(dists):5.1f} "
              f"| mean max weight {statistics.mean(maxw):.3f}")
json.dump(out, open("/tmp/m23/attn_probe.json", "w"), indent=1)

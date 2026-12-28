"""The hypothesised structural defect: position is added to the TOKEN stream, not to the
KEY/QUERY stream, so q.k cannot distinguish "the key k at position p" from "the key k at
the answer position".

Mechanism: at the answer position t the query is q(x_t + pos_t). At a pair position p the
key is k(x_k + pos_p). If the model needs a large q.k exactly when x_k matches the query
token, it must suppress the distracting pos_p term -- the same token at different positions
gives different keys, so a "match this token" head cannot work position-independently.
Conversely the model CANNOT use position to say "match the token that came 3 positions
ago" while ALSO matching by content, because both q and k are linear in (embedding + pos).

Direct evidence for the hypothesis, without needing to train: measure how much of the
key-space variation is explained by position rather than token identity.
"""
import sys, math, statistics, json
from pathlib import Path
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train_kernel import load_weights

ROOT = Path("/home/user/skyla-prime")
docs, _ = D.load_documents(); by = {d.doc_id: d for d in docs}
man = D.SplitManifest.load(str(ROOT / "skyla/native/manifests/m14-split-v1.json"))
tok = NativeTokenizer.load(str(ROOT / "skyla/native/manifests/nvtok-v1.json"))
val = [by[k] for k, v in man.documents.items() if v["split"] == "val"]
ids = tok.encode(val[0].text)[:128]

k = load_weights(ROOT / "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json")
d = 64
pos = [k.get("pos_emb")[t * d:(t + 1) * d] for t in range(k.T)]
tokv = k.get("tok_emb")

def norm(v): return math.sqrt(sum(x * x for x in v))

# 1. how large is the position vector relative to the token vector, in the residual stream
pn = statistics.mean(norm(p) for p in pos)
tn = statistics.mean(norm(tokv[t * d:(t + 1) * d]) for t in range(k.V))
print(f"1. ||pos_t|| mean {pn:.3f} vs ||tok_e|| mean {tn:.3f}  -> pos is {pn/tn:.1%} of token")

# 2. variance decomposition of the KEY projection input
#    key input = Wk (x + pos). For a fixed token the key depends on position, so identical
#    tokens at different positions produce DIFFERENT keys. Quantify with layer-0 Wk.
Wqkv = k.get("l0.Wqkv")
Wk = [Wqkv[(d + i) * d:(d + i + 1) * d] for i in range(d)]
def keyof(tok_id, t):
    x = [tokv[tok_id * d + i] + pos[t][i] for i in range(d)]
    return [sum(Wk[j][i] * x[i] for i in range(d)) for j in range(d)]

tokA = ids[5]
k10 = keyof(tokA, 10); k90 = keyof(tokA, 90)
cos = sum(a * b for a, b in zip(k10, k90)) / (norm(k10) * norm(k90))
print(f"\n2. the SAME token at position 10 vs 90 gives keys with cosine {cos:+.3f}")
print(f"   (cos = +1.000 would mean position is invisible to the matching mechanism)")

# 3. is a token's key closer to ITSELF at a distant position, or to a DIFFERENT token at
#    the same position?
tokB = ids[6]
kA_p = keyof(tokA, 50); kB_p = keyof(tokB, 50); kA_q = keyof(tokA, 120)
c_same_tok = sum(a * b for a, b in zip(kA_p, kA_q)) / (norm(kA_p) * norm(kA_q))
c_same_pos = sum(a * b for a, b in zip(kA_p, kB_p)) / (norm(kA_p) * norm(kB_p))
print(f"\n3. same TOKEN, different position:  cosine {c_same_tok:+.3f}")
print(f"   different TOKEN, same position:  cosine {c_same_pos:+.3f}")
print(f"   -> {'POSITION dominates token identity in key space' if c_same_pos > c_same_tok else 'token identity dominates position'}")

json.dump({"pos_over_tok": pn / tn, "same_token_diff_pos_cos": c_same_tok,
           "diff_token_same_pos_cos": c_same_pos},
          open("/tmp/m23/position_key.json", "w"), indent=1)

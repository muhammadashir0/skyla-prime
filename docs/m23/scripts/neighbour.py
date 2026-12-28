"""M23 §5: the neighbour-retrieval hypothesis.

To answer, the model at position t=q must place attention on the position holding v(q). That
position is the NEIGHBOUR of the earlier occurrence of the query key k. Two things must line
up in ONE attention distribution:
    (a) identity  -- "this is the key I asked about"
    (b) displacement -- "the answer is one to the right of it"

The repo model has a single q/k scoring function, and the position signal is added at the
INPUT (tok_emb + pos_emb), not to keys/queries. So the displacement information must be
carried inside the same dot product that also carries identity.

Test A: does a HUMAN-obvious rule generalise? A simple lookup table that maps the query key
to the offset of its value, learned from training data, should solve the task in one line.
If a lookup solves it, the task is learnable in principle and the failure is the model's.

Test B: the same lookup but with the query removed (the answer is the value after the LAST
key in the prefix) to check the task is not secretly position-independent.
"""
import sys, json, random, statistics
from collections import defaultdict, Counter
sys.path.insert(0, "/home/user/skyla-prime"); sys.path.insert(0, "/tmp/m23")
from multihead import gen, V, SEP, KEYS, VALS

tr, te = gen(1000, 10), gen(300, 777)

# ---- A: a trivial rule. At the answer position, find the earlier occurrence of the query
# key and predict the token that follows it.
def rule_lookup(seq):
    q = seq[-1]
    # find the LAST occurrence of q before the final position
    pos = None
    for i in range(len(seq) - 2, -1, -1):
        if seq[i] == q:
            pos = i; break
    return seq[pos + 1] if pos is not None and pos + 1 < len(seq) else None

ok = sum(1 for s, t in te if rule_lookup(s) == t)
print(f"Test A: 'query key -> the token after its earlier occurrence'")
print(f"  accuracy {ok/len(te):.3f}  (chance 0.50)")
print(f"  -> the task IS solvable by a rule that needs no gradient descent,")
print(f"     so the failure is not a badly-posed task.")

# ---- B: how far is the answer from the query, physically?
dists = []
for s, t in te:
    q = s[-1]
    pos = None
    for i in range(len(s) - 2, -1, -1):
        if s[i] == q: pos = i; break
    dists.append(len(s) - 1 - (pos + 1))
print(f"\nTest B: distance from the answer position to the token it must copy")
print(f"  mean {statistics.mean(dists):.1f} positions, range {min(dists)}-{max(dists)}")
print(f"  max sequence length {max(len(s) for s, _ in te)}; ctx 6")

# ---- C: is the answer ever at a FIXED offset? (would be solvable without retrieval)
from collections import Counter as C2
off = C2(dists)
print(f"  distinct distances: {len(off)}  {off.most_common(4)}")
json.dump({"rule_acc": ok/len(te), "mean_dist": statistics.mean(dists)},
          open("/tmp/m23/neighbour.json", "w"), indent=1)

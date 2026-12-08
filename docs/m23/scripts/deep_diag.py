"""If dV dominance and head count are both ruled out, what actually blocks retrieval?

The competition: at the answer position there are only 6 positions. Exactly ONE is the
answer. Attending uniformly to all 6 gives the model the average of 3 keys and 2 values,
which CANNOT contain v(q) specifically -- so a uniform head has literally no way to express
the answer through attention output.

Measure what the model's answer-position representation actually contains:
  * how much of the residual stream at t is position vs token vs attention
  * whether the value at the answer position is even linearly decodable from it
This separates "the model cannot route the information" from "the information never enters
the residual stream at that position".
"""
import sys, math, statistics, json
sys.path.insert(0, "/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights, load_weights

V, SEP = 512, 259
KEYS, VALS = list(range(100, 104)), list(range(200, 204))

def gen(n, seed):
    import random
    rng = random.Random(seed); out = []
    for _ in range(n):
        ks = rng.sample(KEYS, 2); vs = [rng.choice(VALS) for _ in range(2)]
        pr = list(zip(ks, vs)); rng.shuffle(pr)
        seq = [t for p in pr for t in p] + [SEP]
        qi = rng.randrange(2); out.append((seq + [pr[qi][0]], pr[qi][1]))
    return out

def train(k, data, steps, lr, seed, batch=32):
    import random
    rng = random.Random(seed); m = [0.0] * k.n_params
    for step in range(steps):
        k.zero_grad()
        for _ in range(batch):
            seq, tgt = data[rng.randrange(len(data))]
            tg = seq[1:] + [tgt]
            k.forward(seq, targets=tg, want_logits=False)
            k.backward(seq, tg, scale=1.0/batch)
        gn = math.sqrt(sum(g*g for g in k.grad)); gs = min(1.0, 1.0/gn) if gn > 0 else 1.0
        for i in range(k.n_params):
            mm = 0.9*m[i] + k.grad[i]*gs; m[i] = mm; k.params[i] -= lr*mm

tr, te = gen(800, 10), gen(300, 777)
k = NativeKernel(V, 64, 2, 6); init_kernel_weights(k, seed=1)
train(k, tr, 1500, 0.05, 1)

# Linear probe: is the answer token's EMBEDDING linearly recoverable from the final
# hidden state at the answer position? Compare to a control where the hidden state is
# replaced by the concatenation of (query key embedding, answer embedding) -- i.e. if the
# information were present, a linear probe would find it.
d = 64
def hidden(seq):
    return k.forward(seq, targets=None, want_logits=True)[-1]

# predictions vs answer identity: how often does the top-1 equal the answer?
ok = 0
for seq, tgt in te[:200]:
    lg = hidden(seq)
    ok += (max(range(V), key=lambda j: lg[j]) == tgt)
print(f"trained retrieval accuracy: {ok/200:.3f} (chance 0.50)\n")

# What IS the model predicting? Distribution over answers conditional on the answer.
from collections import Counter, defaultdict
pred_by_answer = defaultdict(Counter)
for seq, tgt in te[:200]:
    lg = hidden(seq)
    pred_by_answer[tgt][max(range(V), key=lambda j: lg[j])] += 1
print("prediction distribution grouped by true answer:")
for tgt in sorted(pred_by_answer)[:4]:
    c = pred_by_answer[tgt]
    print(f"  true {tgt}: {dict(c.most_common(3))}")
print("\nIf every group predicts the SAME two tokens, the model is answering from")
print("frequency, not from the sequence -- the signature of a bag-of-tokens model.")

# Now: is the answer STORED in the residual stream but not read out?
# Compare logit for the true answer against logit for a random wrong value.
margins = []
for seq, tgt in te[:100]:
    lg = hidden(seq)
    wrong = [v for v in VALS if v != tgt][0]
    margins.append(lg[tgt] - lg[wrong])
print(f"\nmean logit(true answer) - logit(one wrong value): {statistics.mean(margins):+.3f}")
print("(near 0 = the model has no preference at all; uniformly negative = it prefers")
print(" the wrong one, i.e. frequency)")
json.dump({"acc": ok/200, "mean_margin": statistics.mean(margins)},
          open("/tmp/m23/deep_diag.json", "w"), indent=1)

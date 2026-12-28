# M21 — Architecture Comparison (fixed protocol)

**Purpose.** M21's decision report named capacity as the binding constraint. That claim
needed a direct test rather than an inference from a train-loss floor. This is that test,
run with the decision rule fixed *before* the runs.

**Decision rule, declared in advance:** if no shape brings held-out in-distribution bits
below **4.0**, the limitation is not the model shape.

---

## 1. Results

Same corpus (2,144,932 tokens, BOS/EOS bounded), same split, same 8,000 steps, same
batch 8, context 128, cosine schedule, warmup 200, seed 1.

| d_model | layers | parameters | train bits | held-out id bits | vs control | held-out OOD bits | time |
|---|---|---|---|---|---|---|---|
| 64 | 3 | 224,320 | 5.675 | **5.588** | — | 11.371 | 1,246 s |
| 128 | 3 | 743,040 | 5.446 | **5.377** | **−0.211** | 10.609 | 4,126 s |
| 128 | 6 | 1,337,856 | 5.501 | 5.445 | −0.143 | 10.325 | 7,748 s |

Reference: the M19 champion (224k parameters, lr 0.16, 8,593 steps) measures train 5.170,
held-out in-distribution 5.484.

**All three shapes fail the 4.0-bit threshold.** 6× the parameters buys 0.21 bits on
held-out in-distribution loss and does not approach usable output.

---

## 2. What this establishes

1. **Width helps, a little and with diminishing returns.** 3.3× parameters → −0.211 bits.
   6.0× parameters → −0.143 bits. Doubling depth on top of width made it *worse* than
   width alone at this step budget.
2. **Parameter count is not the lever.** Even at 1.34M parameters the model sits around
   5.4–5.5 bits, which is word-salad territory. Scaling the shape is not the next step.
3. **OOD improves more than in-distribution** (11.37 → 10.33). The bigger models are
   learning *something* general about byte structure, but 10.3 bits is still worse than
   uniform over the 512-token vocabulary (9.0 bits). No multilingual capability exists.

## 3. A confound that must be stated

**Learning rate was held fixed at 0.05 across all three shapes.** Larger models generally
want a different learning rate, so part of the gap between d=64 and d=128 may be a
mis-tuned step size rather than capacity. The 6-layer result in particular may be
under-trained for its size rather than intrinsically worse.

This does **not** overturn the decision-rule conclusion — all three are far from 4.0 bits,
not marginally short — but it does mean the *ranking* between the 128-wide variants is not
established, and "6 layers is worse than 3" must not be cited as a finding.

## 4. Why train loss never falls

A separate overfit probe on 4,288 tokens for 600 steps reached train 1.259 bits at d=128
L=3 and 1.491 bits at d=128 L=6. So the models *can* memorise: the mechanism is not broken.
With 2.1M tokens and 8000 steps (3.1 epochs) the same models sit near 5.5 bits.

That combination — able to memorise a small set, unable to fit a 2.1M-token corpus in
~3 epochs — is consistent with a step/throughput limit rather than a representation limit.
At the measured ~6.7 tokens/ms, one useful epoch over 2.1M tokens costs hours; the
4.1-epoch M19 schedule already consumed ~36 minutes per run in a much smaller experiment.

---

## 5. Recommendation

Neither "bigger model" nor "more learning-rate sweeps". The two candidates, in order:

1. **Context length.** Every experiment in this milestone used context 128. The corpus is
   code, mathematics and multi-section documents; 128 tokens cannot express a function
   signature plus its body plus its call site. Widening context is a one-parameter change
   that no M19–M21 run has tested, and it is the most likely remaining explanation for a
   model that memorises short spans but never predicts real continuations.
2. **Throughput.** If context does not move the floor, the constraint is that this box
   renders ~6.7 tokens/ms, which makes the multi-epoch training a usable model needs
   impractical at this corpus size. That is a resource finding, not a modelling one, and it
   belongs in the resource report rather than being papered over with more runs.

Both are cheap to settle. Neither requires new hardware or paid resources.

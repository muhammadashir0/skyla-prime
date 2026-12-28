# M23 — Synthetic Contextual-Learning Benchmark

Can the native transformer learn a task that local n-gram statistics cannot solve?

**Answer: no, not one.** It solves tasks that a unigram or bigram can solve and fails every
task that requires conditioning on a distant position. Detailed below, including two
methodological errors of mine that were caught and corrected before they became conclusions.

Scripts: `/tmp/m23/synth2.py`, `controls.py`, `retrieval.py`, `diag.py`, `deep_diag.py`,
`query_influence.py`, `neighbour.py`, `multihead.py`, `mh_run.py`.
JSON: `docs/m23/*.json`.

## Tasks

| id | task | solvable by |
|---|---|---|
| C1 | `[a,b,c,d,e, SEP] → 300` (fixed symbol after SEP) | unigram (constant) |
| C2 | after token A always comes token B | bigram |
| T0 | single key→value pair, then the key | bigram |
| T1 | 2–8 random key/value pairs, shuffled, then one key → its value | **retrieval only** |
| T2 | `[a1..an, SEP, a1..an-1] → an` | induction (copy) |

In T1 the key→value map is redrawn per example, so no association is ever seen twice. An
n-gram can learn "a value follows a key, uniformly" and nothing more. Chance is 1/n_pairs.

## Results

| task | native transformer | unigram | order-1 | order-2 | order-5 | chance |
|---|---:|---:|---:|---:|---:|---:|
| C1 constant-after-SEP | **1.000** | 0.000 | 0.000 | 1.000 | 0.350 | — |
| C2 fixed bigram | **1.000** | 0.000 | 0.000 | 0.020 | 0.435 | — |
| T0 single pair | 0.025 | 0.000 | 0.000 | 0.020 | 0.345 | 0.031 |
| T1a 2 pairs | 0.043 | 0.000 | 0.000 | 0.030 | 0.507 | 0.500 |
| T1b 4 pairs | 0.035 | 0.000 | 0.000 | 0.015 | 0.065 | 0.250 |
| T1c 8 pairs | 0.020 | 0.000 | 0.000 | 0.040 | 0.030 | 0.125 |
| T2 copy-4 | 0.015 | 0.000 | 0.000 | 0.000 | 0.020 | 0.250 |

Spanning `learning rates 0.02–0.2`, `layers 1–3`, `d 64`, `1200–2500 steps`, `600–1500`
training examples, and `2/4/8` candidate keys, retrieval accuracy never exceeded **0.383**,
and in the majority of configurations was pinned at exactly **0.257–0.260**.

### The controls validate the harness

C1 and C2 reach **1.000** with 0.003 and 0.005 bits. A broken trainer cannot do that. So the
retrieval failure is a property of the model, not of my loop. I also checked my loop against
the repo's own `train()` on the real corpus: final loss 5.795 vs 5.960 nats over 40 steps
(2.8% apart, attributable to warmup schedule differences — my loop had no warmup floor).

## Why it fails: the query has no causal influence

The sharpest measurement. Hold the pair list fixed and switch only the query key; the correct
answer changes with it.

| measurement | value |
|---|---|
| mean KL between the two answer distributions | **0.00729 bits** |
| predictions that changed at all | **0 / 40** |

And the model's predictions are pure frequency: whatever the true answer, it predicts **202
or 203** — the two most frequent values in the training data:

| true answer | model's prediction |
|---|---|
| 200 | 202 (40), 203 (13) |
| 201 | 202 (30), 203 (9) |
| 202 | 202 (36), 203 (14) |
| 203 | 202 (45), 203 (13) |

The same model scores **1.000** on the constant-answer version of the identical task, which
needs no query conditioning. So it can learn, it can read its input, and it can fit an
answer — it simply never learns to *look up*.

Independent confirmation that the task is well-posed: a one-line rule
("find the query key's last earlier occurrence, answer with the token after it") scores
**1.000** on the test set with no learning at all. The answer sits 2 or 4 positions away,
inside a 6-token window.

## Two methodological errors of mine, caught and corrected

**1. A "control" that was not a control.** My first task was labelled "single-pair control",
but with a per-example random key→value map the answer depended on an earlier position, so a
bigram could not solve it (0.345 accuracy, close to the 0.031 chance level) and the label was
simply wrong. I replaced it with C1/C2, chosen so a local statistic provably suffices. This
mattered: without valid controls the 2.5% retrieval accuracy looked like a harness failure and
I could have spent the milestone debugging working code.

**2. An n-gram baseline that cheated.** My first n-gram harness skipped examples whose
context had not been seen in training, and scored accuracy only over the examples it
answered. That produced "order-5 n-gram: 100% accuracy" — on roughly 5% of the data, with
*worse* bits than order-1, which is the contradiction that exposed it. Fixed with proper
backoff so every baseline answers every example. **The corrected order-5 baseline is at 0.02–
0.51, not 1.00.** Any earlier draft of mine that cited a strong n-gram on this task was wrong.

## Ruled out as causes

| hypothesis | test | result |
|---|---|---|
| broken trainer | C1/C2 controls | pass at 1.000 |
| attention math bug | C vs Python, FD gradient check | 1e-16 and 2e-6 |
| head count | validated multi-head, 2 and 4 heads, param-matched | 0.36 / 0.30, still chance |
| init scale | Q/K scaled 2×, 4×, 8× | 0.257 → 0.383 max |
| learning rate | 0.02, 0.05, 0.15, 0.2 | all 0.260 |
| depth | L = 1, 2, 3 | all 0.260 |
| value-path gradient dominance | V step scaled to 0.0 | 0.257 unchanged |
| position table dead | zeroed `pos_emb` during training | 0.273, still chance |
| task ill-posed | one-line rule | 1.000 |

## What the multi-head test needed first

I wrote a standalone multi-head decoder (no repo change) and **my first version's backward
pass was wrong** — the gradient check returned relative errors of 1.7–1.9, i.e. garbage. The
bug was that I seeded the post-attention gradient accumulator to zero and thereby dropped the
residual shortcut path. After the fix, and after an eps sweep showing the residual 1e-5
discrepancy was finite-difference round-off (1.95e-6 at eps 1e-4), the implementation checks
out and is trustworthy. Without that check I would have published "multi-head fails" from a
broken model.

## Conclusion

**M23's success criterion is not met.** SKYLA's native transformer has not been shown to
learn even one reproducible contextual task that a local n-gram baseline cannot solve. It
learns exactly those tasks solvable from local statistics, which is consistent with the
corpus result that an order-5 n-gram (5.102 bits) beats the champion (5.4843 bits).

A synthetic task passing would establish only the tested capability. Nothing here passes, so
there is no capability to claim — and correspondingly no real-corpus evaluation is justified
under §8, which makes that step conditional on synthetic contextual learning working.

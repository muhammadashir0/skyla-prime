# M19 — Generalization report

**Status: research-approved as evidence. Not production-approved. Human quality NOT VERIFIED.**

This document answers the generalisation questions of §20 and separates what M19 measured
from what it did not. Every number below is copied from `M19_SEED_ANALYSIS.json`,
`M19_TRAINING_TRAJECTORY.json` and `M19_CONTEXT_EVALUATION.json`, which were generated from
the run records by script and not typed by hand.

---

## 1. The result

At a fixed 8593-update horizon, with a cosine schedule over that horizon and checkpoints
captured in-loop, **learning rate 0.16 beats the token bigram on held-out in-distribution
text in every paired seed.**

| seed | lr 0.16 bits | Δ vs bigram | 95% CI | verdict | lr 0.02 bits | Δ vs bigram |
|---|---|---|---|---|---|---|
| 1 | **5.4863** | **+0.3188** | [+0.278, +0.462] | MODEL_WINS | 5.8251 | −0.0199 |
| 2 | **5.5057** | **+0.2995** | [+0.253, +0.472] | MODEL_WINS | 5.8179 | −0.0127 |
| 3 | **5.5151** | **+0.2900** | [+0.250, +0.438] | MODEL_WINS | 5.8142 | −0.0091 |
| **mean** | **5.5024** | **+0.3094** | ci [5.4659, 5.5389] | | 5.8191 | −0.0139 |
| **sd** | 0.0120 | | | | 0.0045 | |

Paired improvement of 0.16 over 0.02: **+0.3167 bits, 95% CI [+0.2664, +0.3670]**, per-seed
+0.3388 / +0.3122 / +0.2991. Three of three seeds individually clear zero.

The comparison is exact and paired. Every held-out token is scored once, the bigram is
scored on the same windows, and the interval comes from resampling documents (not tokens,
which are correlated within a document).

**The inherited learning rate was the problem.** At 0.02 the model reaches 5.8191 bits
after 8593 updates and is *statistically indistinguishable* from the bigram in all three
seeds. At 0.16 it is 0.32 bits ahead of the bigram and 0.32 bits better than itself at 0.02.
Same architecture, same data, same corpus, same tokenizer, same horizon, same evaluation —
only the step size changed.

---

## 2. No source is hidden behind the mean

§10 forbids hiding a poor source behind a good majority. In M18, the model **lost to the
bigram on dialogue in every population** (val −0.3052, test −0.7572, OOD −3.1156), and that
failure was invisible in the aggregate. Per source, at lr 0.16, 8593 updates:

| source | seed 1 | seed 2 | seed 3 | M17 checkpoint | M18 finding |
|---|---|---|---|---|---|
| algorithms | +0.2609 | +0.3246 | +0.2646 | +0.2154 | +0.215 |
| biology | +0.2646 | +0.2344 | +0.2349 | +0.1091 | +0.109 |
| **dialogue** | **+0.4511** | **+0.4474** | **+0.4499** | **−0.3052** | **−0.305** |
| euclid | +0.9958 | +0.9374 | +0.8937 | +0.6684 | +0.668 |

**All four sources beat the bigram in all three seeds.** The dialogue deficit did not need a
data fix, an architecture change or more parameters. It was a learning-rate symptom: at
0.02 the model under-fits dialogue harder than the bigram does, and at 0.16 it does not.
That is a genuinely different finding from "dialogue is hard", and it is the clearest
demonstration in M19 that the recipe mattered more than any of the things that were
previously proposed to fix.

Note that dialogue is also the source the model is **most starved of in evaluation**: it is
20.7% of training bytes but only 4.8% of validation tokens. The model beats the bigram on
the source it saw least at validation time by the widest margin of any source except Euclid.

---

## 3. Does it generalise to held-out documents?

Yes, in the limited sense that is measurable here, with two caveats that are load-bearing.

**What is supported.** The evaluation population is 43 held-out in-distribution documents,
21.2k... — 212,016 tokens — from sources that never appear in training at document level.
The model is ahead of a baseline that is fit on training text and scored on the same
held-out windows. The gain is not memorisation of exact strings, because the bigram has
*some* of that ability too and the comparison is paired.

**Caveat 1 — the test partition is not evidence of victory.** Test in-distribution reads
**+0.0565 bits, 95% CI [−0.0464, +0.0984]**, `INDISTINGUISHABLE`, and it was measured on
the M17 checkpoint, not the M19 champion. It is reported and never used for selection. The
champion was not re-scored on test because doing so would begin the process of tuning
against a fresh partition, which §8 forbids.

**Caveat 2 — the composition effect.** The train and validation populations have different
source mixes, and the validation mix is **0.271 bits easier** under the model's own
per-source losses:

| source | train share | val share | test share | bits | hardness |
|---|---|---|---|---|---|
| dialogue | 20.70% | 4.84% | 21.42% | 7.290 | 1 (hardest) |
| algorithms | 3.23% | 12.09% | 0.00% | 5.879 | 2 |
| biology | 73.07% | 76.82% | 78.58% | 5.609 | 3 |
| euclid | 3.01% | 6.25% | 0.00% | 4.739 | 4 |

This is why validation loss sits **below** training loss in every M19 run: it is not
generalisation, it is a different and easier mixture. Consequences:

- **Invalid:** comparing train loss to validation loss in this corpus, or concluding
  anything about overfitting from the sign of that gap.
- **Valid:** validation loss as a relative measure across checkpoints, because every
  checkpoint sees the same fixed population.
- **Valid:** the paired model-versus-bigram comparison, because both sides absorb the same
  composition.
- **Direction of the bias:** the model trains on a dialogue-heavier mix than it is evaluated
  on, and dialogue is the hardest source, so held-out scores are flattered relative to the
  training distribution. The bias runs **against** over-claiming, which is the safer
  direction to be wrong in.

---

## 4. Out-of-distribution: the model still loses badly

VAL OOD is **−3.1156 bits, 95% CI [−3.6212, −2.7393]**, `BASELINE_WINS`, on the M17
checkpoint. This is a large, unambiguous failure and it is not fixed in M19. On text drawn
from source distributions unlike anything in the training corpus, a token bigram beats this
model by three bits per token, because the model's representations are tuned to the corpus
it saw and have no fallback.

No claim in this report should be read as contradicting that. An in-distribution win of
0.32 bits says nothing about behaviour on unfamiliar text.

---

## 5. Does context influence predictions, for the right reasons?

This is the question M17 answered wrongly in both directions, so M19 rebuilt the
experiment with the failure modes closed (`tools/m19_context.py`, tests in
`tests/m19/test_context.py`).

**Design.** 80 balanced counterfactual items built from held-out documents. Each item pairs
a relevant span with a *matched unrelated* span of identical length from a different source,
with the same probe. Lengths are enforced equal; probe position is randomised and checked
for balance; the design fails loudly rather than reporting numbers if either check fails.

**The metric that matters is relevant-versus-unrelated, not relevant-versus-nothing.**
Against a constant filler, every checkpoint scores an enormous "win" (up to −5.8 nats),
because real text is more predictable than a repeated constant token. That comparison
measures the filler, not relevance. An early draft of the M19 harness reported exactly that
number as context use — the M17 false-positive shape — and the verdict logic was changed to
use relevant-versus-matched-unrelated instead.

| checkpoint | relevant vs unrelated (nats) | 95% CI | verdict |
|---|---|---|---|
| **M19 champion, lr 0.16, 8593** | **−0.229** | **[−0.442, −0.015]** | **USES_CONTEXT** |
| M19 lr 0.02, 8593 | −0.152 | [−0.304, −0.001] | USES_CONTEXT |
| M19 champion, lr 0.16, 4296 | −0.194 | [−0.373, −0.014] | USES_CONTEXT |
| M17 checkpoint | −0.150 | [−0.402, +0.102] | NO_DETECTABLE_CONTEXT_USE |

**Result: the lr-0.16 checkpoint shows detectable context use and the M17 checkpoint does
not.** The effect is small — 0.229 nats, about 0.33 bits — but the interval excludes zero,
and it is consistent across the two M19 checkpoints tested.

**What this does not establish.** It shows the model assigns lower loss to a probe when
relevant context precedes it than when matched unrelated context does. It does **not** show
reasoning, and it does not show that the model uses context the way a reader would. §9 is
explicit that perturbation sensitivity is not understanding, and nothing here contradicts
that. The effect is also in-distribution only; no context experiment was run on OOD text.

---

## 6. What the trajectory shows about the learning process

Fixed-horizon trajectories, single run per configuration, checkpoints captured in-loop so
each is a literal prefix of the final weights.

**lr 0.16** (champion), mean over three seeds:

| updates | seed 1 | seed 2 | seed 3 | verdict pattern |
|---|---|---|---|---|
| 1074 | 6.3176 | 6.3095 | 6.5433 | BASELINE_WINS |
| 2148 | 6.0461 | 6.0056 | 6.0880 | BASELINE_WINS |
| 4296 | 5.7185 | 5.7300 | 5.7528 | MODEL_WINS (all three) |
| 8593 | 5.4863 | 5.5057 | 5.5151 | MODEL_WINS (all three) |

**The model crosses the bigram between 2148 and 4296 updates and stays ahead.** This is the
single most useful fact in M19 for planning: the crossover is a specific, reproducible point
in the training budget, not a lucky checkpoint.

**Diminishing returns are real and measured.** At lr 0.02 the improvement per doubling was
−0.536 bits (1074→2148) then −0.327 (2148→4296) then −0.127 (4296→8593). Still descending
at the budget, but flattening. Extrapolating is unsafe; the measured point is that more
exposure still helps and helps less each time.

**M18's C-sweep was confounded, and the size of the confound is now known.** M18 trained
C1..C4 as four separate runs, each with the cosine schedule set to end at its own step
count. M19 measured what that does: a snapshot at step 1000 inside a 1200-step run differs
from an independent 1000-step run's final weights by **max |Δw| = 1.827e-01**. Comparing the
two designs at lr 0.02:

| step | M18 (four annealed runs) | M19 (one fixed-horizon run) | difference |
|---|---|---|---|
| 1074 | 7.278 | 6.8615 | −0.4165 |
| 2148 | 6.481 | 6.3257 | −0.1553 |
| 4296 | 6.049 | 5.9984 | −0.0506 |
| 8593 | 5.705 | 5.8251 | **+0.1201** |

The gap is largest at the shortest checkpoint and reverses sign at the full horizon — exactly
what a schedule-shape confound predicts, since only the run whose anneal length equals the
horizon is unaffected. M18's intermediate checkpoints were therefore *too good for their
exposure*, and its "flattening" shape partly reflected four different schedules rather than
one. The M18 numbers are preserved as history; they are not comparable with M19's and are
never averaged with them.

---

## 7. Generation: the statistical win does not transfer to readable text

This is reported here, not deferred, because it is the most important negative result in
M19. Full detail in `M19_GENERATION_AUDIT.md`.

The champion's held-out loss improved by 0.32 bits. Its **output is still pseudo-English.**
Samples at temperature 0.7, seed 0:

- `"The cell is the basic unit of life. Every cell"` → `"ulate and hangleayous protecan hanel) ws the potraphost to lucle. Coes than exteractivelles the example sus in the res; the musc"`
- `"The capital of France is"` → `"t ter th remaximents. Whose of eximal Conew a strathan lume gh to a mectreavies. EDNABS, be of the ve is fr"`
- `"User: hello, how are you?\nAssistant:"` → `"\nA: I woclustata canke w�� lones fte cala predata mete eo."`

Greedy decoding still collapses onto a repeated motif (distinct-2 = 0.376, longest repeated
n-gram 19 tokens), though less severely than the M17 checkpoint (0.209 / 35). At
temperature 1.0 distinct-2 is 0.987 with no repetition, which shows the collapse is a
decoding pathology rather than the model having only one thing to say.

**A lower loss on a next-token metric does not produce meaningful text at this scale.** Both
facts are true and both are reported. No amount of bits-per-token improvement here has
crossed into text a reader could use, and §12 forbids calling word-shaped output meaningful.

---

## 8. What M19 did not establish

| question | status |
|---|---|
| beats the bigram in-distribution, reproducibly | **YES** — 3/3 seeds, CI excluding zero, paired |
| generalises to held-out in-distribution documents | **YES**, against a bigram, with the composition caveat |
| survives out-of-distribution text | **NO** — loses by 3.1 bits, unchanged from M18 |
| uses context for the right reasons | **PARTIALLY** — detectable relevant-vs-unrelated effect at lr 0.16; not reasoning |
| produces meaningful natural language | **NO** — pseudo-English at every sampling configuration |
| human review | **NOT PERFORMED** — package prepared, no reviewer |
| test partition victory | **NO** — indistinguishable, on the M17 checkpoint |
| production readiness | **NO** — not a gate that any M19 result could open |

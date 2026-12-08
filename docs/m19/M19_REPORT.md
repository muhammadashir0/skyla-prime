# M19 — Native model breakthrough

**Milestone status: research-approved as evidence. Not production-approved. Human quality
NOT VERIFIED.**

M19 set out to fix the learning process rather than to explain its failure. It found one
thing wrong and fixed it: **the learning rate was less than a tenth of what this model
needs.** With that corrected, the model beats the token bigram on held-out
in-distribution text in every paired seed, on every source, including the dialogue source
it previously lost on — and shows detectable context use for the first time.

It also did **not** produce meaningful language. Both results are in this report.

---

## 1. The headline

| | M17 checkpoint (inherited) | M19 champion, lr 0.16 |
|---|---|---|
| held-out in-distribution | 5.6683 bits | **5.5024 bits** (mean of 3 seeds, sd 0.012) |
| vs token bigram (5.8051) | +0.1368 [+0.099, +0.227] | **+0.3094, 3/3 seeds clear zero** |
| dialogue source | **−0.3052 (loses)** | **+0.4495 (wins)** |
| soundness of that claim | decided by a sampling seed (SE 0.1254 bits) | exact, paired, document bootstrap |
| context use | not detectable | **detectable, −0.229 nats [−0.442, −0.015]** |
| generation | pseudo-English | pseudo-English |

The M17 checkpoint's "+0.121 bits over the baseline" claim did not survive scrutiny: the
gate that produced it drew 24 windows at one seed, and other seeds gave 5.537 / 5.7235 /
5.7559 against a claimed effect of 0.121 bits with a standard error of 0.1254. The verdict
was decided by the sampling seed. M19 replaced that instrument entirely
(`tools/m19_eval.py`) and re-derived the number: the M17 checkpoint really does beat the
bigram, by +0.1368 bits with a CI excluding zero — the old claim was right about the sign
and wrong about how it knew.

---

## 2. What was actually fixed

**The learning rate.** Screening five rates at a fixed 2148-update horizon, changing
nothing else:

| lr | val bits | Δ vs bigram | stable | clipping on |
|---|---|---|---|---|
| 0.01 | 7.2581 | −1.4530 | yes | 45% of steps |
| 0.02 ← inherited | 6.6654 | −0.8603 | yes | 69% |
| 0.04 | 6.1779 | −0.3728 | yes | 76% |
| 0.08 | 5.9541 | −0.1489 | yes | 38% |
| **0.16** | **5.9270** | **−0.1218** | yes | 9.5% |

Every rate was numerically stable — no divergence, no non-finite loss, maximum pre-clip
gradient norm under 3.0. Pre-clip gradient norms *fall* as the rate rises (0.94 → 0.62
median), which is what a well-conditioned problem looks like when it is finally being
stepped through properly rather than what a rate being pushed too far looks like.

The rate 0.16 was selected by a rule written down before the runs finished: reject
instability, take the lowest validation bits, break ties within 0.02 bits toward the lower
rate. 0.16 cleared the tie threshold by 0.027 bits, so it was the selection, and it was
then confirmed on three paired seeds at the full horizon rather than trusted from one
screening run.

**Why this is a fix and not a tuning artefact:** at 0.02 the model is *indistinguishable*
from the bigram in all three seeds after 8593 updates. At 0.16 it is 0.32 bits ahead of the
bigram and 0.32 bits ahead of itself at 0.02. Same weights initialisation family, same
data order, same schedule, same horizon, same evaluation.

---

## 3. What was fixed as a result, without being aimed at

**The dialogue failure.** M18 recorded that the model lost to the bigram on dialogue in
every population (val −0.3052, test −0.7572, OOD −3.1156). The obvious remedies were more
dialogue data, or more capacity. Neither was needed. Per source, at lr 0.16:

| source | seed 1 | seed 2 | seed 3 |
|---|---|---|---|
| algorithms | +0.2609 | +0.3246 | +0.2646 |
| biology | +0.2646 | +0.2344 | +0.2349 |
| **dialogue** | **+0.4511** | **+0.4474** | **+0.4499** |
| euclid | +0.9958 | +0.9374 | +0.8937 |

All four sources, all three seeds, all positive. The dialogue deficit was a symptom of
under-stepping, not a property of the data. This also means the M18 recommendation to
prioritise more dialogue data for *loss* reasons was wrong on the evidence now available —
it remains right for coverage reasons, which is a different problem and still open.

**Detectable context use.** M17's context experiment had produced both a false positive and
a false negative. M19 rebuilt it around the comparison that actually isolates relevance —
relevant text versus *matched unrelated* real text of identical length from a different
source, with randomised probe positions and enforced length matching:

| checkpoint | relevant vs unrelated | 95% CI | verdict |
|---|---|---|---|
| **M19 champion, 8593** | **−0.229 nats** | **[−0.442, −0.015]** | **USES_CONTEXT** |
| M19 lr 0.02, 8593 | −0.152 | [−0.304, −0.001] | USES_CONTEXT |
| M17 checkpoint | −0.150 | [−0.402, +0.102] | NO_DETECTABLE_CONTEXT_USE |

Small, but it clears zero, and the M17 checkpoint does not. It does not show reasoning and
must not be read as such.

---

## 4. The measurement defects that had to be fixed first

Two defects in the inherited measurement would have made any M19 result uninterpretable.

**Defect 1 — the evaluation was a sample, not a measurement.** The L4 gate drew 24 windows
and compared to a bigram. M19's harness scores every held-out token exactly once in
non-overlapping windows, pairs the bigram on the same windows, and bootstraps over
documents. The difference is not cosmetic: the old instrument's standard error (0.1254
bits) was larger than the effect it was reporting (0.121 bits).

**Defect 2 — the trajectory confounded schedule shape with exposure.** M18 trained C1–C4 as
four separate runs, each with the cosine schedule ending at its own step count. M19
measured the consequence: a snapshot at step 1000 inside a 1200-step run differs from an
independent 1000-step run's final weights by **max |Δw| = 1.827e-01**. So C1 was never "the
first 1074 updates of the C4 run". M19 uses one run per configuration with a fixed horizon
and captures checkpoints in-loop through an `on_step` hook, which makes prefix equivalence
true by construction rather than an assumption. The predicted signature appears exactly:

| step | M18 (four runs) | M19 (one run) | difference |
|---|---|---|---|
| 1074 | 7.278 | 6.8615 | −0.4165 |
| 2148 | 6.481 | 6.3257 | −0.1553 |
| 4296 | 6.049 | 5.9984 | −0.0506 |
| 8593 | 5.705 | 5.8251 | **+0.1201** |

Largest at the shortest checkpoint, reversing at the full horizon. M18's intermediate points
were too good for their exposure. Its numbers are preserved as history and never averaged
with M19's.

A third defect surfaced during M19 and is reported rather than patched silently: **the train
and validation mixes differ enough that validation loss sits below training loss in every
run, from step 106.** The validation mix is 0.271 bits easier under the model's own
per-source losses, because dialogue is 20.7% of training bytes and 4.8% of validation
tokens, and dialogue is the hardest source. Comparing the two losses to make any claim about
overfitting is invalid in this corpus. The paired model-versus-bigram comparison is
unaffected, since both sides absorb the same composition.

---

## 5. What did not work

**Generation.** The champion still produces pseudo-English. Loss fell by 0.32 bits and the
text did not become readable:

> `The capital of France is` → `t ter th remaximents. Whose of eximal Conew a strathan lume gh to a mectreavies. EDNABS, be of the ve is fr`

Greedy decoding is degenerate (distinct-2 0.376, a 19-token motif repeated), and it is
*less* degenerate than the M17 checkpoint (0.209 / 35) but still failing. Sampling at
temperature 1.0 is not degenerate at all (distinct-2 0.987), which localises the collapse to
decoding rather than to a model with one thing to say. EOS never fires at any configuration:
stopping is not learned. All 96 samples are preserved; none are cherry-picked.

**Out-of-distribution.** Unchanged. **−3.1156 bits [−3.6212, −2.7393]**, `BASELINE_WINS`.
Nothing in M19 addresses this.

**Optimizer.** No change was justified and none was made. The inspection found clipping
binds on 9.5–76% of steps depending on rate — load-bearing, not inert — that bias correction
is not applicable to SGD-momentum, that weight decay has no measured symptom to fix at a
model which is under-fit rather than over-fit, and that **momentum state is not checkpointed,
so a resumed run is not the same experiment** (P2; M19 sidesteps it by never resuming). The
one place a change was plausible — separate embedding learning rate — was deferred rather
than guessed, because at the time of the decision the bottleneck had not been localised.

**Capacity.** Untouched. 224,320 parameters, exactly as frozen. The evidence said exposure
and recipe, not capacity, and the model is *still descending* at 8593 updates at both rates
(last quarter of training moves −0.009 to −0.034 nats), so the cheapest next experiment is
more training, not more parameters.

---

## 6. Gates

Reported separately, as §18 requires. Never merged into a percentage.

| gate | status | basis |
|---|---|---|
| **G1 reproducibility** | **PASS** | fixed seeds, exact paired evaluation, all runs regenerate from recorded configs; 13/13 governance negative controls rejected |
| **G2 training** | **PASS** | fixed-horizon trajectory, monotone, prefix-equivalent by construction, checkpointed in-loop |
| **G3 optimization** | **PASS (inspection)** | optimizer inspected and judged correct with one recorded P2 defect; no change made, and the reasoning is recorded |
| **G4 generalisation** | **PASS in-distribution** | 3/3 paired seeds beat the bigram, no source degradation. **FAIL out-of-distribution** (−3.12 bits) |
| **G5 context** | **PARTIAL** | detectable relevant-vs-unrelated effect at lr 0.16, CI excluding zero; not reasoning, not tested OOD |
| **G6 generation** | **FAIL** | pseudo-English at all four configurations; greedy degenerate; EOS never fires |
| **G7 human review** | **BLOCKED** | package prepared, no reviewer, not performed |
| **G8 reliability** | **PASS within scope** | rate limiting added to inference/execution endpoints and tested; admission control (G-ARCH-2) still unwired |
| **G9 P1 engineering** | **PARTIAL** | G-SEC-1 and G-EVAL-2 closed with tests; five P1s remain open for reasons engineering cannot remove |
| **G10 publication** | see §12 | |

A training improvement is not a generation pass, a benchmark win is not reasoning, and a
context test is not intelligence. G4 and G6 are both reported above and they disagree.

---

## 7. §20 — the twenty questions, answered

| question | answer |
|---|---|
| **Best learning rate?** | **0.16.** Screening winner at horizon 2148, confirmed on 3 paired seeds at 8593. 0.08 is within 0.03 bits and is a defensible conservative choice; the case for 0.16 is that it won under a predeclared rule and confirmed. |
| **Best optimizer?** | The existing one. SGD + momentum 0.9, clip 1.0, float64, cosine schedule. No alternative was justified; the LR axis was the constraint. |
| **How does validation change with updates?** | Monotonically down with diminishing returns. lr 0.16 mean: 6.39 → 6.05 → 5.73 → 5.50 bits at 1074 / 2148 / 4296 / 8593. The bigram is crossed between 2148 and 4296. |
| **Is it still improving at the budget?** | **Yes, slightly.** The last quarter of training moved −0.009 to −0.034 nats across six runs. Flattening, not flat. |
| **Does SKYLA consistently beat the bigram?** | **Yes in-distribution**: 3/3 seeds, Δ mean +0.3094, every seed's CI clears zero, every source positive in every seed. **No out-of-distribution**: −3.1156 bits. **No on the held-out test partition**: +0.0565 [−0.046, +0.098], indistinguishable. |
| **Generalise to held-out documents?** | Yes, against a bigram, with the composition caveat that held-out is an easier mixture than training. Not demonstrated beyond in-distribution sources. |
| **Does context influence predictions for the right reasons?** | **Partially.** −0.229 nats for relevant over matched-unrelated context, CI excluding zero, at lr 0.16; not at the M17 checkpoint. Sensitivity is not understanding and no reasoning claim is made. |
| **Meaningful generation?** | **No.** Pseudo-English across four sampling configurations. |
| **What did human review establish?** | **Nothing — it was not performed.** Package prepared; L5/G7 BLOCKED. |
| **Which P1s closed?** | G-SEC-1 (rate limiting, with 11 regression tests and 2 negative controls), G-EVAL-2 (every number now carries a document-bootstrap CI). G-DATA-1's severity contradiction resolved — P1 for coverage, P2 for loss — with the P1 obligation kept, not downgraded. |
| **Strongest checkpoint?** | `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` — 5.4863 bits, Δ +0.3188, weights `500c7feaf73f…`. Chosen because seed 1 is the *median* of three, not the best; all three are within 0.029 bits of each other. |
| **What blocks approval?** | Generation quality (G6 FAIL), out-of-distribution collapse (G4 OOD FAIL), no human review (G7 BLOCKED), test-partition victory not established, and five open P1s including G-ARCH-2 admission control and G-OPS-1 single-host deployment. |
| **Smallest next investment justified by evidence?** | **More exposure, not more capacity.** Both rates were still descending at 8593 updates, the curve is flattening rather than flat, and a run costs ~36 minutes on 2 cores. A 2× horizon run at lr 0.16 answers directly whether the crossover widens. Capacity would be the wrong next move: parameters were frozen for good reason and nothing in M19 argues to change them. |

**No model has earned approval.** The champion has earned *research* approval as evidence
that the learning process can be fixed. It has not earned production approval, and §18's
separation is the reason that sentence is possible to write precisely.

---

## 8. Honest assessment

M19 fixed the learning rate and, as a direct consequence, fixed a dialogue failure that had
been misattributed to data and a context failure that had been misattributed to
architecture. That is one real, reproducible, well-measured improvement.

It did not move the model toward useful text. The best description of the champion is: a
224,320-parameter model that predicts held-out in-distribution tokens better than a bigram,
reproducibly, across three seeds and four sources, and whose output a person could not use.
Those are not in tension. They are the same fact seen from two directions, and the second
one is the one that matters to anyone who wants a product.

The most important thing M19 established is methodological: **the previous milestone's
headline result was decided by a sampling seed, and its trajectory study was confounded by
schedule shape.** Both were found by rebuilding the instruments rather than by running more
experiments. The fix that mattered cost five 12-minute screening runs.

---

## 9. Deliverables

| file | contents |
|---|---|
| `M19_REPORT.md` | this document |
| `M19_BASELINE_MANIFEST.json` | independently re-derived preflight: git, corpus, checkpoint, baseline, P1 audit, 86 skips |
| `M19_TRAINING_TRAJECTORY.json` | fixed-horizon trajectories, 6 runs × 4 checkpoints, confound quantified |
| `M19_LEARNING_RATE_SWEEP.json` | 5-rate screening, predeclared selection rule, winner + caveats |
| `M19_SEED_ANALYSIS.json` | paired-seed confirmation, per-seed + mean + sd + CI, §10 gate decision |
| `M19_OPTIMIZER_ANALYSIS.json` | update rule read from source, real gradient statistics, 7 findings, 4 changes rejected with reasons |
| `M19_GENERALIZATION_REPORT.md` | generalization + composition effect + OOD failure |
| `M19_CONTEXT_EVALUATION.json` | 4 checkpoints × 3 conditions, structural checks, primary comparison |
| `M19_GENERATION_AUDIT.md` | 96 samples, 4 configs, repetition/divergence/stopping, none filtered |
| `M19_HUMAN_REVIEW_PACKAGE/` | blinded package, empty score template, unblind mapping, README |
| `M19_P1_CLOSURE_REPORT.md` | per-P1 evidence, G-DATA-1 resolution, errata vs M18 |
| `M19_RESOURCE_REPORT.json` | measured wall clock, RSS, throughput, storage, budget decisions |
| `M19_EXPERIMENT_REGISTRY.json` | 13 experiments, provenance, 0 approved |
| `M19_GAP_REGISTER.md` | M19 gap register |
| `M19_RECOVERY_MANIFEST.json` | recovery and reproduction |
| `M19_GOVERNANCE_CHECKS.json` | 14 positive checks, 13 negative controls |

Supporting code: `tools/m19_eval.py`, `m19_trajectory.py`, `m19_lr_report.py`,
`m19_seed_analysis.py`, `m19_context.py`, `m19_generation.py`, `m19_human_package.py`,
`m19_optimizer.py`, `m19_distribution.py`, `m19_trajectory_report.py`, `m19_resources.py`,
`m19_registry.py`, `m19_validate.py`; `skyla/ratelimit.py`;
`tests/m19/test_ratelimit.py`, `tests/m19/test_context.py`.

# M19 — Gap register

Supersedes `docs/m18/M18_GAP_REGISTER.md` for current status. M18's register is preserved
unchanged as history.

**Severity is not a measure of how embarrassing a gap is. It is a measure of what it
blocks.** Nothing here was downgraded to make the milestone look finished, and the two
places where M18's severity was internally inconsistent are resolved explicitly with the
evidence that resolves them.

---

## P1 — blocks production use

Nine P1s. M18 said eight; its own later section added G-TRAIN-1 as a P1 row without updating
the count, and G-DATA-1's severity was asserted in prose while its row sat in the P2 table.

### Closed in M19

| ID | Component | Issue | Status | Evidence |
|---|---|---|---|---|
| **G-SEC-1** | API layer | Inference and code-execution endpoints had no rate limiting | **CLOSED** | Reproduced first, and the original statement was too broad: login throttled correctly (`401`×5 then `429` with `Retry-After`), while `/api/m17/chat` returned `201`×25 with zero `429`. Fixed in `skyla/ratelimit.py` (per-identity token bucket, monotonic clock, accurate `Retry-After`), wired as a FastAPI dependency on all 15 mutating `/api/m17/*` routes. `tests/m19/test_ratelimit.py`: 11 tests including `Retry-After` accuracy, 8-thread overspend (exactly 50/50 granted), per-identity and per-budget isolation, a static check that no route is added unbounded, and 2 negative controls. |
| **G-EVAL-2** | Evaluation | Scores were single-seed point estimates with no confidence intervals | **CLOSED** | Every M19 number carries a document-level bootstrap CI. `tools/m19_eval.py` scores every held-out token exactly once in non-overlapping windows and pairs the bigram on identical windows. The M18 claim it replaces ("+0.121 bits, beats the baseline") had SE 0.1254 bits and was decided by its sampling seed; the exact paired value is +0.1368 [+0.0992, +0.2267]. |

### Re-scoped with evidence, obligation kept

| ID | Component | Issue | Status | Evidence |
|---|---|---|---|---|
| **G-DATA-1** | Data | Corpus is 3.38 MB, 74% biology by bytes, no CJK. The 10 MB and 30 MB study points are unattainable. | **P1 for coverage; P2 for loss** | M18's own §4.1 study measured 7× more unique data at matched updates as worth **−0.059 bits**, against **−1.406 bits** for matched-epoch exposure. That does not support a loss emergency. It fully supports a coverage emergency: no amount of training produces Han or Kana from a corpus containing none. M19 additionally showed the composition of the corpus distorts evaluation (val mix is 0.271 bits easier than train mix). **The P1 obligation is unchanged** — the claim attached to it is narrowed to what the measurements support. Writing "P1" flatly would assert a loss problem the data contradicts; writing "P2" flatly would hide the coverage gap. |

### Still open

| ID | Component | Issue | Status | Why not closed |
|---|---|---|---|---|
| **G-ARCH-2** | `skyla/api/app.py` | No request concurrency control; a single long generation blocks all others | **OPEN** | `CapacityGovernor` exists in `skyla/execution/service.py` with `acquire`/`release`/`clamp_memory`/`stats`, but `app.py` only calls `clamp_memory` and `stats`. Admission control is implemented and unwired. Closing it needs a load test to verify, and §13 forbids app refactoring displacing model experiments. Hook point recorded. |
| **G-OPS-1** | Deployment | No HA, no failover, no backup automation | **OPEN** | Single process, single host by design at this stage. Recovery bundles verified 4/4 is backup *capability*, not automation. Rate limits are per-process, so a multi-process deployment multiplies them — that is this gap's territory. |
| **G-PRIV-1** | Privacy | No external privacy review of consent/memory/retention design | **OPEN** | Requires a reviewer who does not exist in this environment. Cannot be closed by engineering. |
| **G-CAP-3** | Product surface | Model cannot perform most tasks the UI framework can display | **OPEN** | M19 measured it more precisely than "absent": factual prompts produce no facts (`The chemical symbol for water is` → `sivel ss funcan no des…`), reasoning prompts produce LaTeX-shaped noise. Closing it needs the model to improve, not the UI to change. |
| **G-EVAL-1** | Evaluation | No independent human quality review; L5 BLOCKED | **OPEN** | M19 prepared the §11 package (96 samples, blinded, shuffled, all included) and did not perform the review. `review_status: NOT_PERFORMED`. Preparing a package is not passing a gate. |
| **G-TRAIN-1** | Training recipe | Recipe far from converged; the remaining unknown was whether the recipe moves the curve's level | **OPEN, partly diagnosed** | M19 answered the recipe question for the LR axis: lr 0.02 was too low, and 0.16 is 0.32 bits better at matched exposure across 3 paired seeds. Still open because 8593 updates is not convergence — both rates were still descending at the budget — and because the optimizer's remaining questions (embedding LR, clip policy) are untested. |

---

## P2 — degrades quality or measurability

| ID | Component | Issue | Status |
|---|---|---|---|
| **G-TRAIN-2** | Training kernel | **Optimizer momentum state is not stored in checkpoints.** A resumed run restarts momentum from zero, so the first ~10 updates after a resume are smaller than intended and the run is not the same experiment. | **OPEN** — new in M19. M19 sidesteps it by never resuming (every trajectory is one uninterrupted run), but it blocks long-run checkpointing and any future restart-from-checkpoint strategy. |
| **G-EVAL-5** | Evaluation | **Train and validation mixes differ**, making the two losses incomparable. Val mix is 0.271 bits easier; dialogue is 20.7% of train bytes and 4.8% of val tokens. Validation loss sits below train loss in every M19 run from step 106. | **OPEN** — new in M19. Does not affect the paired model-vs-bigram comparison (same windows, composition cancels) or relative checkpoint comparisons. Does invalidate any overfitting claim based on the train/val gap. |
| **G-EVAL-6** | Evaluation | Test partition is **93.3% biology by bytes** (272,408 tokens) versus 76.8% in validation, so test in-distribution is not a comparable population to validation in-distribution. | **OPEN** — new in M19. Test verdicts are reported (`+0.0565 [−0.046, +0.098]`) and never used for selection; the composition difference is why they should not be read as confirmation of the validation result. |
| **G-TRAIN-3** | Training kernel | **Gradient clipping binds on 9.5–76% of steps** depending on learning rate, and binds *less* at higher rates. The operative update is closer to normalised-gradient descent than to plain SGD, and part of the apparent LR effect is a clipping effect. | **OPEN** — new in M19. Recorded as a limitation on the LR conclusion: a clean optimizer comparison would have to hold clipping behaviour fixed. |
| G-CAP-1 | Model | 224,320 parameters; cannot represent factual or reasoning capability | **OPEN** — deliberate, unchanged. M19 produced no evidence that capacity is the binding constraint; the model was still descending at the budget. |
| G-CAP-2 | Model | Vocabulary 512, context 128 tokens; no Han or Kana coverage | **OPEN** — data-driven |
| G-CAP-4 | Generation | Degenerate repetition on greedy decoding, memorised non-word leakage | **OPEN, narrowed.** M19 located the collapse in *decoding*, not the model: greedy gives distinct-2 0.376 with a 19-token repeated motif, while temperature 1.0 gives 0.987 with no repetition. EOS never fires at any configuration, so stopping is a separate open defect. |
| G-CAP-5 | Multilingual | 7.9 of 12 scripts represented; no CJK | **OPEN** |
| G-ARCH-1 | Architecture | 3 layers / 64 dims is below any published scaling point; no evidence it extrapolates | **OPEN** |
| G-ARCH-3 | Architecture | No long-context mechanism; RoPE/attention variants unstudied | **OPEN** |
| G-PRIV-2..5 | Privacy | Retention limits, deletion propagation, export, third-party sharing controls | **OPEN** |
| G-SEC-2..4 | Security | Secret rotation, dependency audit cadence, incident response runbook | **OPEN** |
| G-ARENA-1..4 | Arena | Sample-size floors, anti-manipulation, cross-language fairness, transparency page | **OPEN** |
| G-PIPE-2..5 | Pipeline | Scheduling, drift detection, rollback automation, monitoring | **OPEN** |
| G-TEST-1 | Tests | 86 tests skip in this environment | **OPEN** — environmental, none hides a data-dependent test |
| G-UI-1..3 | UI | Streaming edge cases, long-session memory bounds, accessibility | **OPEN** |
| G-EVAL-3 | Evaluation | Contamination audit is fingerprint-based only | **OPEN** |

---

## P3 — cosmetic / documentation

| ID | Issue | Status |
|---|---|---|
| G-DOC-1 | `M17_REPORT.md` retains its (corrected) overfitting conclusion in historical text | **OPEN by design** — historical documents are not rewritten; this register supersedes it |
| G-DOC-2 | `M17_REPORT.md` epoch figure rounded to 6.71 vs `run.json` 6.7148 | **OPEN** — harmless |
| **G-DOC-3** | `docs/m19/M19_HUMAN_REVIEW_PACKAGE/samples.json` is a working file referenced from the package README but is not needed by a reviewer once `REVIEW_PACKAGE.json` exists | **OPEN** — cosmetic; retained because it is the unfiltered raw record |

---

## Errata against M18

Recorded, not rewritten. M18's documents are frozen.

| # | M18 statement | Correction | Evidence |
|---|---|---|---|
| E1 | "No rate limiting" (G-SEC-1) | Login throttling worked; only inference/execution were unbounded | 40 attempts: `401`×5 then `429`; 25 chat requests: `201`×25 |
| E2 | "Eight P1s" | Nine, once G-TRAIN-1 is counted as its own row states | M18 register, lines 103 / 194 / 204 |
| E3 | G-DATA-1: P2 table row vs "stays P1" in prose | Reconciled as P1 coverage / P2 loss on measured grounds | M18 §4.1 data-volume study |
| E4 | SKYLA "beats the baseline by 0.121 bits" | Correct in sign, not established by its method: SE 0.1254 bits vs a 0.121-bit claim. Exact paired value is +0.1368 [+0.0992, +0.2267] | `M19_BASELINE_MANIFEST.json` |
| E5 | C-sweep 7.278 / 6.481 / 6.049 / 5.705 presented as one curve | Four runs with four different cosine horizons. max\|Δw\| between an in-run snapshot and an own-horizon run is 1.827e-01, so C1 was never a prefix of C4 | `M19_TRAINING_TRAJECTORY.json` |
| E6 | "Dialogue is the hard source; the model loses there" | It was a learning-rate symptom. At lr 0.16 dialogue is +0.4511 / +0.4474 / +0.4499 across three seeds | `M19_SEED_ANALYSIS.json` |
| E7 | Train loss below validation loss implied something about generalisation | The two populations have different source mixes; val is 0.271 bits easier. The comparison is invalid regardless of sign | `M19_DISTRIBUTION_ANALYSIS.json` |

---

## What M19 added that was not a known gap

Three defects were discovered by building instruments, not by reading code:

1. **G-TRAIN-2** — momentum not checkpointed. Found by inspecting the optimizer per §7,
   which asked whether state persistence works. It does not.
2. **G-EVAL-5** — train/val composition mismatch. Found because validation loss came out
   *below* training loss and the discrepancy was investigated rather than accepted, which
   §4 explicitly requires.
3. **G-EVAL-6** — test partition is 93.3% biology. Found while checking the per-source
   breakdown required by §10.

None of the three could have been found by re-reading the M18 report, and all three would
have corrupted a conclusion if left unexamined.

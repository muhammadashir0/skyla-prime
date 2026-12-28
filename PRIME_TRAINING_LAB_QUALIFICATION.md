# PRIME TRAINING LAB — FINAL QUALIFICATION AND MILESTONE CLOSURE

**Date:** 2026-11-21
**Milestone:** 4, PRIME TRAINING LAB
**Status:** **QUALIFIED WITH TWO FAILURES.** Every process criterion passes. The
two substantive ones do not, and they are recorded first because they decide
what any of the rest is worth.

---

## 0. The two failures, up front

**1. v0.2 does not improve on v0.1.** At 80 steps on the frozen corpus, both
v0.2 arms are statistically indistinguishable from the baseline. The milestone's
previously claimed win (0.0022 bits/byte, t = −37.7) was an artifact of a
training-schedule bug and has been **withdrawn**. Reproducible held-out
improvement: **none**.

**2. The canonical evaluation is not held out.** The scored tail regions are
99%+ present verbatim in v0.1's training corpus. `3.8242` is reproducible and
internally comparable, but it is not a generalisation estimate. Measured on a
leak-free retrain, the honest figure is **4.0346**.

Both are documented, quantified and left standing. Neither is a bookkeeping
error; both are the kind of error that makes every downstream number mean
something other than what it appears to.

---

## 1. Corrected optimizer schedule

**The defect.** The cosine decay was denominated by `steps - warmup`:

```python
frac = (step - warmup) / max(1, steps - warmup)
lr   = base_lr * 0.5 * (1.0 + math.cos(math.pi * min(1.0, frac)))
```

At `step == steps`, `frac == 1.0`, `cos(pi) == -1`, so **`lr == 0` exactly**.
The final step ran a full forward and backward pass and changed no parameter.

**The fix**, in both `skyla/prime/train.py` and `skyla/prime/trace_training.py`:

```python
frac = (step - warmup) / max(1, steps + 1 - warmup)
```

The schedule now reaches zero *after* the last update rather than on it.

**How it was found.** Not by reading the code. The trace recorded all 40
per-parameter update ratios as `0.0` at its final checkpoint and non-zero
everywhere else. The file was correct; the schedule was not.

**Regression tests:** `test_the_last_step_still_takes_a_real_update`,
`test_trace_training_last_step_also_updates`. Both fail against the old schedule.

---

## 2. Actual updates per run

Measured by counting **parameter changes**, not loop iterations
(`experiments/verify_updates.py`). A step whose fingerprint is unchanged is not
an update, whatever the loop counter says.

| Schedule | Steps | Updates | Last three steps |
|---|---|---|---|
| old (`steps - warmup`) | 60 | **59** | `U U .` |
| old (`steps - warmup`) | 80 | **79** | `U U .` |
| fixed (`steps + 1 - warmup`) | 60 | **60** | `U U U` |
| fixed (`steps + 1 - warmup`) | 80 | **80** | `U U U` |

`U` = parameters changed, `.` = no change.

Per-run confirmation from the artifacts themselves:

| Run | Steps | Updates |
|---|---|---|
| residual trace | 60 | 60/60 |
| stability sweep, 6 arms | 60 each | 60/60 each |
| multiseed, 9 runs | 80 each | 80/80 each |
| v0.2-sanitized retrain | 500 | 500/500 |

The v0.1 checkpoint itself recorded 500 steps but took **499** updates, because
it was trained under the buggy schedule.

---

## 3. Individual multiseed results

3 arms × 3 seeds, 80 steps, corpus `v2-65079d9e8791`, paired by seed.

| Arm | seed 1337 | seed 2024 | seed 7 | Mean | SD | Range |
|---|---|---|---|---|---|---|
| v0.1-baseline | 4.0873 | 4.0918 | 4.0774 | **4.0855** | 0.0060 | 0.0144 |
| v0.2-init-clip5 | 4.0777 | 4.0911 | 4.0783 | **4.0824** | 0.0061 | 0.0133 |
| v0.2-lr1e-2 | 4.0792 | 4.0969 | 4.0588 | **4.0783** | 0.0155 | 0.0380 |

All nine runs `status: ok`. No arm failed.

## 4. Mean and standard deviation

| Arm | Mean bits/byte | SD | Paired Δ vs baseline | SD of Δ | Sign consistent | Established? |
|---|---|---|---|---|---|---|
| v0.1-baseline | 4.0855 | 0.0060 | — | — | — | reference |
| v0.2-init-clip5 | 4.0824 | 0.0061 | −0.0031 | 0.0056 | **no** | **no** |
| v0.2-lr1e-2 | 4.0783 | 0.0155 | −0.0072 | 0.0118 | **no** | **no** |

Paired deltas: init-clip5 `[−0.0096, −0.0007, +0.0009]`;
lr1e-2 `[−0.0081, +0.0050, −0.0186]`.

**Selection rule, fixed before the run and applied without modification:** a
difference counts only if its sign is consistent across every seed **and** the
paired mean exceeds the paired SD. Neither arm passes either test.

### 4.1 The withdrawn claim

An earlier revision reported init-clip5 as established: deltas
`[−0.0023, −0.0021, −0.0022]`, paired SD **0.0001**, **t = −37.7**.

The corrected runs give the same arm a paired SD of **0.0056** — 56× larger —
and the sign flips on seed 7.

The bug was identical across arms, and it was assumed to cancel in a paired
comparison. It does not: pinning the last step's learning rate to zero pins each
run's endpoint to the previous step's parameters, and how much that matters
depends on local curvature at the endpoint — which differs per run. The effect
was to suppress between-seed variation *in the differences*, manufacturing a
consistency the training did not have.

The number that should have stopped the claim was not 0.0022. It was that a
paired SD three orders of magnitude below the marginal SD is not precision; it
is a broken measurement.

---

## 5. Residual and gradient measurements

Corpus `v2-65079d9e8791`, seed 1337, lr 3e-3, clip 1.0, 60 steps.

| Step | Train | Val | Grad norm | Clipped | Resid RMS | Growth | Logit RMS |
|---|---|---|---|---|---|---|---|
| 0 | — | 6.2318 | — | — | 0.0462 | 1.62× | 0.139 |
| 1 | 6.2662 | 6.2216 | 1.943 | yes | 0.0482 | 1.69× | 0.139 |
| 5 | 6.1441 | 6.0956 | 0.983 | no | 0.1861 | 6.51× | 0.223 |
| 10 | 5.8913 | 5.8182 | 0.867 | no | 0.6452 | 21.25× | 0.644 |
| 25 | 5.4920 | 5.5717 | 0.715 | no | 1.4988 | 39.58× | 1.667 |
| 60 | 5.4521 | 5.5311 | 0.713 | no | 1.4607 | 36.53× | 1.902 |

**The residual peaks at step 25 and recedes** (1.4988 → 1.4607, 0.97× over the
last interval). Loss falls monotonically. Gradient norm falls 1.94 → 0.71.

### 5.1 Activation-scale growth versus genuine divergence

This distinction is the milestone's central technical question, and the sweep
answers it by locating the boundary rather than arguing about it.

| Arm | Resid RMS final | Growth | Logit RMS | Grad norm | Val loss | Diverged |
|---|---|---|---|---|---|---|
| lr 3e-3, clip 1.0 | 1.461 | 36.5× | 1.902 | 0.713 | 5.5711 | no |
| lr 1e-2 | 16.095 | 209× | 2.501 | 0.623 | 5.5390 | no |
| lr 3e-2 | 114.382 | 616× | 2.529 | 0.403 | 5.5422 | no |
| **lr 1e-1** | **2,089.6** | **3,723×** | 2.510 | 0.280 | 5.5765 | **YES** |
| no clipping | 1.492 | 37.3× | 1.973 | 0.717 | 5.5533 | no |
| no weight decay | 1.476 | 36.9× | 1.901 | 0.713 | 5.5712 | no |

**A 1,430× spread in residual magnitude produced a 0.68% spread in validation
loss.** The arm that genuinely diverged — layer-0 amplification of 2,480× — was
only 0.10% worse than the baseline *on the loss*:

- **Activation-scale growth** (what the operating point shows): decelerating
  then turning over, logits bounded at 1.9, loss falling, gradient norm falling.
- **Genuine divergence** (lr 1e-1 only): four orders of magnitude, a single
  layer blowing up, and still nearly invisible in the metric.

Residual magnitude is the wrong instrument. LayerNorm governs what the readout
sees, and the readout is what the loss measures.

**Fixed-point hypothesis: rejected.** A 25× larger initialisation ends at 15.62
(still rising) rather than settling back; the same holds when only the input
embeddings are scaled (13.20). There is no attracting equilibrium.

**LayerNorm invariance, measured honestly.** Scaling the residual input 0.5× to
10× moves the final normalised state by 0.7% while moving raw logits 17×. It is
*not* perfect invariance — the residual RMS falls 11% at 10× scale and the logits
scale super-linearly, because `wte` is tied to the unembedding. The claim is
stated at the width the measurement supports.

---

## 6. Canonical evaluation results

| Region | v0.1 `14ee6821` | v0.2-sanitized `eef73dd9` | Difference |
|---|---|---|---|
| `val_tail_10pct` (60,910 tok / 121,350 B) | **3.8242** | **4.0346** | +0.2104 |
| `test_tail_5pct` (30,455 tok / 60,265 B) | **3.8716** | **4.0722** | +0.2006 |

v0.1: CE 5.2811 nats/token, perplexity 196.58, total NLL 321,670.3 nats.
Reproducible across independent runs, identical to the last digit.

**But see §7: v0.1's figure is leaked and the sanitized figure is not.**

### 6.1 Against n-gram baselines

5 held-out documents, 4,214 bytes, identical documents per model:

| Model | bits/byte |
|---|---|
| trigram | **2.9564** |
| bigram | 3.8519 |
| **skyla v0.1** | **4.0192** |
| unigram | 4.9280 |
| uniform | 7.0768 |

v0.1 loses to a trigram by **1.06 bits/byte**. All 5 documents are present
verbatim in v0.1's training text while the trigram has no prior exposure, so
**this gap is a lower bound**.

---

## 7. Dataset and checkpoint fingerprints

All values below are re-derived from the artifacts by
`experiments/verify_fingerprints.py`, which exits non-zero on any mismatch.

### 7.1 Corpus

| Field | Value |
|---|---|
| Version | `v2-65079d9e8791` |
| Documents | 132 (135 chunks; 3 empty after marker split) |
| Characters | 1,212,331 |
| Bytes | 1,215,162 |
| Text SHA-256 | `a4351d92f78fb32566d3544e1b9c87508e82adb86a4edb2f8835dc317ad56e31` |
| Corpus fingerprint | `65079d9e879187ac3dde8d35a00fdc5d4d9ee30f4d8f3b28e86a7ac1692a8a6c` |
| Tokens (512-merge BPE) | 609,102 |

### 7.2 Tokenizer

| Field | Value |
|---|---|
| Merge table | 512 merges, 256 base vocab |
| Determinism | identical fingerprint across independent builds |
| Fingerprint | `3b255a0cf423c86e…` |

### 7.3 Checkpoints

| Checkpoint | SHA-256 of `params.json` | Parameter fingerprint | Steps | Updates |
|---|---|---|---|---|
| v0.1 | `1ab02ffbf1b1dbfb7c2dce111f71a634673018f1db595648c40f06ee07907577` | `14ee6821204c5162b92dc7ac62d8e35d9198d7ff2a3ccb26e1777a05cfec0ff5` | 500 | 499 |
| v0.2-sanitized | `008ef4cb3ce13612178ba16d7295887bf25e1cea24343e6f28d840e629b7674d` | `eef73dd9b48fe5847dadc887d98723d868bdb6f98deea9b13d7b72ec05fb9fd6` | 500 | 500 |

Both fingerprints are recomputed from the weights, not read from metadata.

### 7.4 Evaluation manifests

| Region | identity_sha256 |
|---|---|
| v0.1 `val_tail_10pct` | `c17d2eec8d675d04…` |
| v0.1 `test_tail_5pct` | `801f8736311a3903…` |

`scoring_commit` is **excluded** from the identity and recorded as provenance.
Including it made two bit-identical evaluations incomparable purely because a
documentation commit landed between them.

### 7.5 Holdout validity — measured, not assumed

| Text | 500-char windows present verbatim in v0.1's training corpus |
|---|---|
| `val_tail_10pct` | **241 / 242 = 99.6%** |
| `test_tail_5pct` | **119 / 120 = 99.2%** |
| baseline-comparison documents (4,214 B) | **7 / 7 = 100%** |
| *sanitized retrain, own train vs val region* | **0 / 121 = 0.0%** |

Producer: `experiments/verify_holdout.py` → `experiments/holdout_check.json`.

**The leak is worth ~0.21 bits/byte** — 5.5% of measured loss, and 8× the effect
the milestone once claimed as real.

---

## 8. Credential remediation status

**Rotation status: NOT ROTATED.** The value requires the owning administrator
and remains live until someone with staging access acts.

| Question | Answer |
|---|---|
| Was the value in v0.1's training corpus? | **Yes**, once, at 29.83% |
| Did v0.1 memorise it? | **Weakly** — P=0.01442 vs 0.00195 uniform (7.38×), rank 12/512, not reproduced by sampling |
| Is it in the v0.2 corpus? | **No** — verified by exact-value scan against the literal recovered from git history |
| Is it still in git history? | **Yes**, in `STAGING_ACCEPTANCE_REPORT.md` |
| Is the historical checkpoint marked? | **Yes** — `checkpoints/v0.1/DO_NOT_DISTRIBUTE.json` |
| Is there a clean replacement? | **Yes** — `checkpoints/v0.2-sanitized-500steps-s1337/` |

### 8.1 The marker, and why it is a separate file

`skyla/prime/artifacts/checkpoint/params.json` is pinned by SHA-256 in every
recorded evaluation. Editing it to embed a warning would change that hash and
invalidate the results. So the bytes are frozen and the warning lives in a
tracked sidecar beside them — and deliberately **not** inside
`skyla/prime/artifacts/`, which is gitignored, so a notice placed there would
not survive a fresh clone.

The value itself appears nowhere: not in the marker, not in this report, not in
any commit. `known_secret_scan` reports line numbers only.

---

## 9. Sanitized checkpoint

`checkpoints/v0.2-sanitized-500steps-s1337/`, produced by
`experiments/retrain_sanitized.py`, which:

1. loads the frozen snapshot, not the live tree;
2. scans it for the known credential value and **aborts** if present (0 hits);
3. splits 90/95/100 exactly as `canonical_eval.py` does, verified disjoint;
4. refuses to overwrite an existing checkpoint directory;
5. writes a `PROVENANCE.json` naming corpus version, text hash, split, seed,
   update count and file hash.

**It is not a performance claim.** Trained at ~0.12 epochs, it scores 4.03 and
is worse than the leaked v0.1 figure. Its purpose is to give the next campaign a
clean starting point and to make "sanitized" a claim with evidence behind it.

### 9.1 Two withdrawn attempts, kept on disk

My first two sanitized retrains used a 92/8 split. Canonical uses 90/95/100, so
they trained on the first 2% of the canonical val region and validated on the
whole canonical test region — **the exact defect the script existed to remove**.
Both are marked `WITHDRAWN` with their reasons in
`checkpoints/WITHDRAWN-leaked-split-*/PROVENANCE.json`; their leaked evaluations
were deleted. The overwrite guard added afterwards is what caught the third
attempt.

---

## 10. Full test results

```
1039 passed, 85 skipped, 1 warning in 88.41s
```

New this milestone:

| Test | What it pins |
|---|---|
| `test_the_last_step_still_takes_a_real_update` | cosine schedule reaches 0 after the last update |
| `test_trace_training_last_step_also_updates` | same, in the trace path |
| `test_val_bpb_is_bits_per_token_not_bits_per_byte` | the misnamed field that already caused one wrong citation |
| `test_flat_norm_is_not_zero_for_a_dict` | the silent 0.0 gradient norm |
| `test_known_secret_scan_finds_a_value_in_prose` | scanner does not report values, only lines |
| `test_the_scanner_cannot_detect_a_bare_secret_in_prose` | records a scanner limitation instead of hiding it |
| 4 canonical-manifest tests | `scoring_commit` is provenance, not identity |

---

## 11. Commits and preservation evidence

```
6508430  Quantify the holdout leak: 0.21 bits/byte, measured on a leak-free retrain
ccb676e  The canonical evaluation is not held out; measure it and read the direction
c8f18da  Re-run every training experiment on the corrected schedule; retract the v0.2 win
b0eb563  Add the producer scripts three stability tables never had
7ed560e  Fix the zero-length final training step and pin it with tests
f2e4315  Milestone 4: finalize canonical dataset, baseline calibration, lab report
63b984e  Milestone 4: canonical reproducibility verified, baseline calibration
```

The schedule fix and the producer scripts were committed **separately from the
results they change**, so the correction is auditable independently of its
consequences.

### 11.1 Preservation bundle

`/home/user/v040-m4-preserved/` contains a full git bundle, per-commit patches,
both checkpoints, every result JSON and a `SHA256SUMS`. Verified by cloning the
bundle into a scratch directory and comparing the tree hash to the repository,
and by recomputing each checkpoint fingerprint from the preserved bytes.

`git push` remains unavailable from this sandbox (exit 124, timeout). The bundle
is the transport.

---

## 12. What this milestone actually established

**Established:**

1. The residual growth is real, decelerating, and functionally inert — bounded by
   a located stability envelope rather than an argument.
2. Activation-scale growth is distinguishable from genuine divergence, and the
   metric that matters barely sees either.
3. The evaluation arithmetic is canonical and reproducible to the last digit.
4. Its *split* was not held out, worth ~0.21 bits/byte.
5. Two silent training bugs that corrupted recorded results, both found by
   checking numbers rather than trusting them.
6. No configuration change tested here closes a measurable fraction of the
   trigram gap.

**Not established:**

1. Any improvement in v0.2 over v0.1. There is none.
2. Generalisation performance of v0.1 at all — the leaked figure is the only
   number we have, and it is a lower bound on the error.
3. Anything at a training budget above ~0.12 epochs.

**Milestone 4 is closed. Model scaling and expensive training are not started,
and should not be, until there is a held-out evaluation and a corpus where the
training and evaluation documents are genuinely disjoint.** The one thing this
milestone proved beyond argument is that both were previously assumed.

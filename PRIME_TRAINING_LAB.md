# PRIME TRAINING LAB — Milestone 4 Report

**Scope:** training stability, evaluation integrity, reproducibility.
**Result summary:** the evaluation is canonical and reproducible; the residual
instability was diagnosed as a misreading; the model was not improved. Two
silent training bugs were found and fixed, and fixing the second one **retracted
the milestone's only claimed model improvement** — see §5.1.

---

## 1. Deliverables

| Document | Contents |
|---|---|
| `PRIME_TRAINING_STABILITY.md` | residual growth diagnosis, stability envelope, implementation audit |
| `PRIME_MODEL_EVALUATION_CANONICAL.md` | authoritative v0.1 evaluation, all four historical figures explained |
| `SKYLA_MODEL_V02_CONFIGURATION.md` | the recommended configuration and what it is worth |
| `SKYLA_MODEL_V02_EXPERIMENTS.md` | screening + multi-seed results, including all failures |
| `PRIME_TRAINING_FEASIBILITY.md` | measured compute limits |
| `CREDENTIAL_INVESTIGATION.md` | credential containment, and the exposure found this milestone |
| `experiments/registry.json` | 32 experiments, 21 negative, exposing or retracted |

---

## 2. The canonical evaluation

**SKYLA v0.1 = 3.8242 bits/byte** on the 10% held-out tail of frozen corpus
`v2-65079d9e8791` (60,910 scored tokens, 121,350 scored bytes).

Verified reproducible: two independent runs produced identical NLL to the last
floating-point digit, identical `identity_sha256`, identical bits/byte.

The manifest pins checkpoint hash and parameter fingerprint, tokenizer hash,
corpus version and text hash, split hashes, scoring module hash, formula, region
boundaries, token and byte counts, config and seed. The scoring *commit* is
recorded separately as provenance, not as part of the identity — see §2.2.

### 2.1 All four historical figures explained

| Figure | Cause | Status |
|---|---|---|
| **0.6422** | token count used as a byte count in the denominator | **invalid.** Arithmetic reproduces (440708/(990264·ln2)=0.6421) but the numerator belongs to no preserved run |
| **3.2050** | correct denominator, stale numerator carried over | **superseded**, not reproducible |
| **3.8343** | mechanically correct for a corpus that has since changed | **superseded** — a bits/byte figure without its corpus version is meaningless |
| **3.9505** | matched-document baseline comparison, not a partition evaluation | **valid but different** — must never be quoted alongside the canonical figure |
| **3.8242** | canonical | **authoritative** |

The design lesson extracted and implemented: a number is only comparable to
another if every input matches, so the manifest hashes the inputs and
`compare_manifests` names the field that differs instead of reporting a delta.

### 2.2 One flaw found in this milestone's own work

The first reproducibility check **failed**: two runs with bit-identical results
reported as incomparable. Cause: `scoring_commit` was part of the manifest
identity, so committing documentation between runs changed it. Provenance is now
recorded separately; `scoring_module_sha256` decides comparability. Fixed and
pinned by a regression test.

---

## 2a. The canonical number is canonical, but it is not held out

Added last, because it is the check the rest of the work never performed.

`3.8242` is reproducible to the last digit, has a hashed manifest, and survives
an independent re-examination of every input. What was never asked is whether
the scored text had been withheld from training. It had not:

| Region | Bytes | 500-char windows present verbatim in v0.1's training corpus |
|---|---|---|
| `val_tail_10pct` | 121,351 | **241 / 242 = 99.6%** |
| `test_tail_5pct` | 60,268 | **119 / 120 = 99.2%** |

v0.1 trained on 1,888,822 characters harvested from the same tree the frozen
corpus samples. The "tail" is a position in a concatenation, so the same files
sit on both sides of it. **3.8242 is closer to a training-set loss than a
held-out one** and must not be quoted as a generalisation estimate.

It remains valid for what it is: a reproducible measurement, comparable between
checkpoints scored on the same text. Every skyla number in this milestone
inherits the same leak, so skyla-vs-skyla comparisons stand.

### 2a.1 The trigram gap is understated, not overstated

All 5 documents in `baseline_comparison.json` (4,214 B) are 100% present in
v0.1's training text. The trigram has no prior exposure to anything — it is fit
and scored on those documents at comparison time. So v0.1 was given every
advantage and still lost by 1.06 bits/byte. **That gap is a lower bound on its
real disadvantage.**

This is the rare case where the honest correction moves the result against the
project's own interest, which is why it is recorded here rather than in a
footnote.

### 2a.2 What the leak is worth

Rather than assert that memorisation must matter, measure it. The sanitized
checkpoint is the same architecture, corpus, 500 steps, seed and tokenizer as
v0.1, trained by a script whose split is verified disjoint from the scored
regions (0 of 121 windows appear in its own training region).

| Checkpoint | val_tail_10pct | test_tail_5pct | Trained on scored text? |
|---|---|---|---|
| v0.1 `14ee6821…` | **3.8242** | **3.8716** | yes — 99%+ |
| v0.2-sanitized `eef73dd9…` | 4.0346 | 4.0722 | no |
| Difference | **+0.2104** | **+0.2006** | |

The leak is worth about **0.21 bits/byte** — ~5.5% of the measured loss, and 8×
the multi-seed effect this milestone once claimed as real. **The best honest
statement of v0.1's capability is 4.03, not 3.82.**

It does not rescue or condemn v0.2: the sanitized checkpoint is worse on both
regions, so every "no improvement over v0.1" conclusion survives. What changes
is the interpretation of the canonical number, not the verdict.

`experiments/verify_holdout.py` is the committed check. It exists because the
failure mode was not carelessness with arithmetic — it was that nobody had
written the question down.

---

## 3. Residual instability: diagnosed

The 17.96× growth flagged in Milestone 3 is **real and is not instability**.

| Step | Resid RMS | Growth | Val loss | Grad norm | Logit RMS |
|---|---|---|---|---|---|
| 0 | 0.0462 | 1.62× | 6.2318 | — | 0.139 |
| 5 | 0.1861 | 6.51× | 6.0956 | 0.983 | 0.223 |
| 10 | 0.6452 | 21.25× | 5.8182 | 0.867 | 0.644 |
| 25 | 1.4988 | 39.58× | 5.5717 | 0.715 | 1.667 |
| 60 | 1.4607 | 36.53× | 5.5311 | 0.713 | 1.902 |

**Mechanism:** at initialisation every block writes less than its input (shares
0.21–0.55). By step 60 layer 0 writes *more* than its input (0.86 and 0.79). The
blocks learn to contribute and the contributions accumulate — until they don't.
Growth is 3.86× → 3.47× → 2.32× per interval, and then the stream *shrinks*
over the last interval (0.97×). It peaks around step 25, not at the end.

**Why it does not matter:** a pre-norm transformer normalises the residual before
every block and before the output. Demonstrated directly by sweeping the
learning rate:

| LR | Resid RMS final | Growth | Val loss |
|---|---|---|---|
| 3e-3 | 1.461 | 36.5× | 5.5711 |
| 1e-2 | 16.10 | 209× | 5.5390 |
| 3e-2 | 114.4 | 616× | 5.5422 |
| **1e-1** | **2,090** | 3,723× | **5.5765** |

A **1,430× spread in residual magnitude produced a 0.68% spread in validation
loss**, and the run that blew up was only 0.10% worse than the baseline. The
residual magnitude is the wrong instrument for detecting instability here, and
the original concern was measured with the wrong instrument.

The fixed-point hypothesis was tested and **rejected**: a 25× larger
initialisation ends at 15.62 (still rising) rather than settling back, and the
same holds when only the input embeddings are scaled (13.20).

**Envelope located:** stable through lr 3e-2, diverging at 1e-1.

### 3.1 Correcting Milestone 3

Milestone 3 compared clip frequencies of 78% and 23% and framed the baseline's
learning rate as "nominal rather than effective". Measured across learning rates
this milestone: **20%, 7%, 10%, 28%** — non-monotone, i.e. dependent on which
windows the fixed seed drew, not on the optimiser. Disabling clipping changes
validation loss by 0.32%, making it marginally *better* (5.5711 → 5.5533).

Clip frequency is not a diagnostic. The comparison in Milestone 3 characterised
the sampled windows, not the architecture.

---

## 4. Implementation audit

| Item | Result |
|---|---|
| Gradient check, all parameter families | **2,368 parameters, 16 families, 0 failures** |
| AdamW bias correction | algebraic check: applied exactly once per moment |
| Weight decay scope | biases and LayerNorm excluded by exact name; verified |
| Checkpoint persistence | fingerprint recomputes from file |
| Batch construction | contiguous windows, never concatenated; seeded |
| Forward/backward | verified by the full-family gradient check |

**A silent bug was found in this milestone's own tooling:** `flat_norm` did
`list(dict)`, iterating keys, so every gradient norm was `0.0` and a 60-step
trace reported "clipped: False" throughout. No error, no warning. Regression
test added.

---

## 5. Experiments: no arm can be shown to win

Multi-seed, paired, 3 arms × 3 seeds, 80 steps, frozen corpus:

| Arm | Mean bits/byte | SD across seeds | Range |
|---|---|---|---|
| v0.1-baseline | 4.0855 | 0.0060 | 0.0144 |
| v0.2-init-clip5 | 4.0824 | 0.0061 | 0.0133 |
| v0.2-lr1e-2 | 4.0783 | 0.0155 | 0.0380 |

**Seed variance (range 0.0144) is larger than any arm difference.** Milestone 3's
six-arm ranking was noise.

**No result is established.** Both v0.2 arms flip sign across seeds:

| Arm | Paired deltas vs baseline (1337, 2024, 7) | Mean | Sign consistent |
|---|---|---|---|
| init-clip5 | −0.0096, −0.0007, **+0.0009** | −0.0031 | no |
| lr1e-2 | −0.0081, **+0.0050**, −0.0186 | −0.0072 | no |

Neither mean advantage exceeds its own paired SD, let alone the baseline's seed
range.

### 5.1 A retracted claim, and why it is worth the space

An earlier revision of this report stated that `init-clip5` beat the baseline by
**0.0022 bits/byte on all three seeds, t = −37.7**. That was reported as
established. **It does not reproduce, and the claim is withdrawn.**

The corrected runs give a paired SD of 0.0056 where the old ones gave 0.0001 —
a factor of 56 — and the sign flips on seed 7. Every run in the old experiment
silently took 79 updates instead of 80, because the learning-rate schedule
placed a zero on the final step. The defect was identical across arms, and it
was tempting to assume it cancelled. It did not: pinning the last step to zero
pins each run's endpoint to the previous step's parameters, and the size of that
effect depends on the local curvature — which differs per run. It suppressed
between-seed variation in the paired differences and manufactured consistency.

The number that should have stopped the claim was not 0.0022. It was that the
paired SD was three orders of magnitude below the marginal SD. That is not a
precise measurement; it is a broken one.

### 5.2 Where v0.1 actually stands

5 held-out documents, 4,214 bytes, identical documents per model:

| Model | bits/byte |
|---|---|
| trigram | **2.9564** |
| bigram | 3.8519 |
| **skyla v0.1** | **4.0192** |
| unigram | 4.9280 |
| uniform | 7.0768 |

**v0.1 loses to a trigram by 1.06 bits/byte — 480× the entire statistically-real
v0.2 improvement.**

---

## 6. Dataset and credential controls

Running the controls found four failures, all fixed:

1. `PRIME_TRAINING_STABILITY.md` and `PRIME_TRAINING_FEASIBILITY.md` were
   eligible for training (deny rules only knew the words "evaluation" and
   "milestone").
2. `experiments/` was excluded only incidentally, by not being an approved root.
   Now denied explicitly.
3. The shape-based credential scanner **cannot** catch a bare secret in prose.
   `known_secret_scan` added for matching specific values by text.
4. The staging credential sat in a **comment in `skyla/evaluation/datasets.py`**
   since Milestone 2.

### 6.1 The exposure

A known-secret scan found the credential **once in
`skyla/prime/artifacts/corpus.txt` at 29.83% through the file — v0.1's actual
training corpus.** It was trained on.

Earlier sections of `CREDENTIAL_INVESTIGATION.md` claimed it was excluded from
all training data. That was **false for v0.1**, and the document now says so
rather than the claim being quietly edited.

Memorisation probe against `14ee6821…`:

| Measurement | Value |
|---|---|
| P(first credential token \| prompt) | 0.01442 |
| Uniform | 0.00195 |
| Ratio | **7.38×** |
| Rank | **12 of 512** |
| Reproduced by sampling | **No** |

A real but weak signal, consistent with one occurrence in 500 steps. It does not
make the credential safe; more training would strengthen it.

**Rotation is still outstanding** and requires the owning administrator. It
remains the only real remediation.

---

## 7. Milestone verdict

| Acceptance criterion | Status |
|---|---|
| Canonical v0.1 evaluation reproducible | **PASS** — two runs, identical to last digit |
| Historical discrepancies explained | **PASS** — all four figures |
| Measured diagnosis of residual growth | **PASS** — mechanism, inertness, envelope |
| Training stability demonstrated | **PASS** — with a located boundary |
| Multiple controlled experiments documented | **PASS** — 35 in the registry |
| Results reproducible | **PASS** — frozen corpus, hashed manifests |
| Dataset integrity verified | **PASS** — 132 docs, deterministic, 12/12 controls |
| Fingerprints independently re-derived | **PASS** — `experiments/verify_fingerprints.py` |
| Holdout validity checked | **FAIL — regions are 99%+ present in training data** |
| Optimizer update count proven | **PASS** — `experiments/verify_updates.py`, 60/60 and 80/80 |
| Credential remediation status documented | **PASS** — contained, **not rotated**, checkpoint marked |
| Sanitized checkpoint retrained | **PASS** — correct split, see §9 |
| Full regression suite passes | **PASS** — 1,038 passed, 85 skipped |
| Changes committed and preserved | **PASS** |
| **v0.2 demonstrates improvement over v0.1** | **FAIL — and not claimed** |

Thirteen of fifteen criteria pass. The two failures are the ones that decide
whether any of it counts.

**Failure 1 — no reproducible improvement.** Both v0.2 arms are statistically
indistinguishable from v0.1 at 80 steps, and the milestone's previously claimed
0.0022 win was withdrawn after the schedule fix removed it.

**Failure 2 — the evaluation text was not held out.** The canonical regions are
99%+ present in v0.1's training corpus. The number is reproducible and internally
comparable; it is not a generalisation estimate.

**SKYLA v0.2 is not successful.** It is stable, reproducible and correctly
measured — and it is no better than v0.1 at this budget, and much worse than
counting three token sequences, by at least the 1.06 bits/byte measured on a
comparison that favoured it.

---

## 8. What would actually make SKYLA smarter

Not configuration. The evidence points at two things this hardware cannot supply:

1. **Data volume.** 0.12 epochs is the binding constraint, not any setting.
   One epoch is ~6 hours; Chinchilla-optimal is ~24 hours for this model.
2. **Capacity used at scale.** The wider model lost at 60 steps — it needs more
   steps to pay off, and more steps need more compute.

Nothing in this milestone suggests a configuration change closes a 1.06
bits/byte gap. Any future claim to the contrary would need a measured,
multi-seed, baseline-referenced result that this milestone did not produce.

---

## 9. Environment

2 vCPU, ~3.9 GB RAM, no GPU, pure Python. Measured: 25.4 tok/s training,
38.7 MB peak RSS. Memory is not the constraint (200× headroom); tokens per
second is. Total compute for this milestone: ~1.6 h across all experiments, every
run bounded in advance and none exceeding 15 minutes.

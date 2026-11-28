# PRIME TRAINING LAB — Milestone 4 Report

**Scope:** training stability, evaluation integrity, reproducibility.
**Result summary:** the evaluation is now canonical and reproducible; the
residual instability was diagnosed as a misreading; the model was not improved.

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
| `experiments/registry.json` | 29 experiments, 12 negative or exposing a problem |

---

## 2. The canonical evaluation

**SKYLA v0.1 = 3.8242 bits/byte** on the 10% held-out tail of frozen corpus
`v2-65079d9e8791` (60,910 scored tokens, 121,350 scored bytes).

Verified reproducible: two independent runs produced identical NLL to the last
floating-point digit, identical `identity_sha256`, identical bits/byte.

The manifest pins checkpoint hash and parameter fingerprint, tokenizer hash,
corpus version and text hash, split hashes, scoring commit, scoring module hash,
formula, region boundaries, token and byte counts, config and seed.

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

## 3. Residual instability: diagnosed

The 17.96× growth flagged in Milestone 3 is **real and is not instability**.

| Step | Resid RMS | Growth | Val loss | Grad norm | Logit RMS |
|---|---|---|---|---|---|
| 0 | 0.0458 | 1.61× | 6.2262 | — | 0.139 |
| 5 | 0.2246 | 7.72× | 6.0917 | 1.005 | 0.244 |
| 10 | 0.6742 | 21.12× | 5.8245 | 0.992 | 0.681 |
| 25 | 1.5265 | 37.69× | 5.5164 | 0.782 | 1.718 |
| 60 | 1.5961 | 38.06× | 5.4828 | 0.695 | 1.895 |

**Mechanism:** at initialisation every block writes less than its input (shares
0.21–0.55). By step 60 layer 0 writes *more* than its input (0.86 and 0.77). The
blocks learn to contribute, the contributions accumulate, and the sum grows
until the writes stop growing. Per-interval growth is 4.71× → 3.00× → 2.26× →
**1.05×**: decelerating, not compounding.

**Why it does not matter:** a pre-norm transformer normalises the residual before
every block and before the output. Demonstrated directly by sweeping the
learning rate:

| LR | Resid RMS final | Growth | Val loss |
|---|---|---|---|
| 3e-3 | 1.60 | 38× | 5.4834 |
| 1e-2 | 14.26 | 165× | 5.4666 |
| 3e-2 | 97.99 | 500× | 5.4590 |
| **1e-1** | **1,922** | 3,306× | **5.4865** |

A **1,200× spread in residual magnitude produced a 0.06% spread in validation
loss.** The residual magnitude is the wrong instrument for detecting instability
here, and the original concern was measured with the wrong instrument.

The fixed-point hypothesis was tested and **rejected**: a 25× larger
initialisation ends at 11.61 (still rising) rather than settling back.

**Envelope located:** stable through lr 3e-2, diverging at 1e-1.

### 3.1 Correcting Milestone 3

Milestone 3 compared clip frequencies of 78% and 23% and framed the baseline's
learning rate as "nominal rather than effective". Measured across learning rates
this milestone: **20%, 18%, 33%, 23%** — non-monotone, i.e. dependent on which
windows the fixed seed drew, not on the optimiser. Disabling clipping changes
validation loss by −0.08%.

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

## 5. Experiments: the baseline still wins

Multi-seed, paired, 3 arms × 3 seeds, 80 steps, frozen corpus:

| Arm | Mean bits/byte | SD across seeds |
|---|---|---|
| v0.1-baseline | 4.0727 | 0.0102 |
| v0.2-init-clip5 | 4.0705 | 0.0102 |
| v0.2-lr1e-2 | 4.0670 | 0.0047 |

**Seed variance (range 0.0250) is 7–11× larger than any arm difference.**
Milestone 3's six-arm ranking was noise.

One result is statistically established: `v0.2-init-clip5` beats the baseline by
**0.0022 bits/byte** with consistent sign on all three seeds (t = −37.7, df 2).
It is **0.054%** of the metric and the arm changes two factors, so it cannot be
attributed to initialisation alone.

The `lr1e-2` arm has a better mean but flips sign on seed 7; it is **not
established**, despite looking like the winner.

### 5.1 Where v0.1 actually stands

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
| Multiple controlled experiments documented | **PASS** — 29 in the registry |
| Results reproducible | **PASS** — frozen corpus, hashed manifests |
| Dataset integrity verified | **PASS** — 132 docs, deterministic, 12/12 controls |
| Credential remediation status documented | **PASS** — contained, **not rotated** |
| Full regression suite passes | **PASS** — 1,036 passed, 85 skipped |
| Changes committed and preserved | **PASS** |
| **v0.2 demonstrates improvement over v0.1** | **FAIL — and not claimed** |

Ten of eleven criteria pass. The eleventh is the one that matters for the model,
and it fails on the milestone's own terms:

> A 0.0022 bits/byte improvement, 0.054% of the metric, against a trigram gap of
> 1.06 bits/byte, at a training budget of 0.12 epochs.

**SKYLA v0.2 is not successful.** It is stable, reproducible and correctly
measured — and it is barely better than v0.1 and much worse than counting three
token sequences.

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

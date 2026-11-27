# SKYLA MODEL v0.2 — Research Report

**Milestone:** 3 — research and training readiness.
**Date:** 2026-11-21.
**Status of v0.2:** configuration and harness built; screening experiments run;
**no v0.2 model is claimed to be better than v0.1 or than a trigram.**

This report is the entry point. The detailed documents are:

| Document | Contents |
|---|---|
| `SKYLA_MODEL_V02_EXPERIMENTS.md` | **screening results: the baseline won every arm** |
| `SKYLA_MODEL_V02_ARCHITECTURE.md` | architecture review, defects found, what changed |
| `SKYLA_MODEL_V02_DATA_POLICY.md` | corpus allow-list, deny rules, versioning |
| `SKYLA_MODEL_V02_TRAINING_PLAN.md` | experiment arms, schedule, methodology |
| `SKYLA_MODEL_V02_FEASIBILITY.md` | measured hardware limits, estimates |
| `CORRECTED_EVALUATION.md` | the 0.6422 → 3.8343 correction |
| `CREDENTIAL_INVESTIGATION.md` | staging credential, contained not resolved |

---

## 1. Summary

Milestone 2 published a bits/byte figure of **0.6422** for SKYLA v0.1. That
number is wrong. The denominator counted token positions as if they were bytes,
so the corpus region scored 990,264 "bytes" when it actually contains 198,426.
The inflation factor is 4.99×, and the corrected figure is **3.8343 bits/byte**.

The error was found while building PRIME EVAL, and it is the single most
important result in this milestone, because it changes the conclusion: v0.1 at
3.8343 is not competitive with a trigram baseline, which reaches **3.1129
bits/byte** on the same matched test documents.

Further defects found by measurement:

| # | Defect | Measurement | Status |
|---|---|---|---|
| 1 | Bits/byte denominator counted tokens as bytes | 990,264 claimed vs 198,426 real | **fixed**, shared scorer |
| 2 | Evaluation source was inside the training corpus | `skyla/evaluation/` + 75 report files | **fixed** by allow-list |
| 3 | Initialisation grew the residual stream | 1.64× at init | **fixed at init**, but see below |

Defect 3 needs a caveat that a later measurement forced: the residual stream
inflates during *training* regardless of initialisation (17.96× vs 18.93× after
60 steps), so the init fix corrects the starting condition and is not the lever
that controls the trained condition.

And the screening experiments found no improvement at all: **the v0.1 baseline
beat every v0.2 arm** on validation bits/byte (4.0060 vs 4.0063–4.0156). At 60
steps those gaps are noise, so the result is "no effect detected", not "v0.2 is
worse". See §4.

A fourth finding is not a defect in code but in practice: the live staging
credential had been copied into two test files as a convenient fixture. See
`CREDENTIAL_INVESTIGATION.md` §7.

---

## 2. The corrected evaluation

### 2.1 What went wrong

The v0.1 evaluation divided the summed negative log-likelihood by
`n_tokens × ln 2` and labelled the result bits per byte. A byte-level BPE with a
512-token vocabulary encodes roughly 5 bytes per token, so the denominator was
about 5× too small and the reported figure about 5× too good.

The error is invisible without an independent check, because a "bits per byte"
of 0.64 looks merely good rather than impossible. The check that exposes it is
arithmetic: the scored region is 99,934 tokens, and that region decodes to
198,426 UTF-8 bytes. No metric can have more byte positions than the text has
bytes.

### 2.2 What was built to prevent a recurrence

A single shared scorer, `skyla/evaluation/token_scoring.py`, used by **both** the
CLI and PRIME EVAL. Sharing matters: the defect arose because training and
evaluation each had their own idea of the denominator.

`ByteAccounting` enforces three invariants:

1. **Every scored position is counted exactly once.** An overlapping window plan
   raises rather than silently re-weighting the NLL sum against the byte count.
2. **Scored bytes never exceed source bytes.** The exact check that the old code
   would have failed.
3. **Inconsistent numerator and denominator are refused.** `assert_consistent`
   rejects `nll/tokens/bytes` combinations that cannot describe one text.

Validation order is deliberate: overlap is checked before position bounds,
because an overlapping plan usually also runs off the end and the overlap is the
more useful diagnostic.

### 2.3 Results

Matched comparison, five test documents, 29,202 bytes, identical documents:

| Model | bits/byte | vs v0.1 |
|---|---|---|
| uniform | 7.2288 | worse |
| unigram | 4.9738 | worse |
| **skyla v0.1** | **3.9505** | — |
| bigram | 3.9186 | **0.8% better** |
| trigram | **3.1129** | **21.2% better** |

On unseen documents (six, 5,068 bytes): trigram 3.0222, bigram 3.8755, v0.1
3.8757 — v0.1 and bigram are tied within noise.

**Conclusion, stated plainly: v0.1 loses to a trigram.** A model with 112,560
trained parameters is currently beaten by counting three-token sequences. That
is the honest state of the model and must not be softened. The explanation is
in §3.

---

## 3. Why v0.1 is weak, and why it is not the architecture

v0.1 ran 500 steps of batch 2 × 64 tokens: ~64,000 tokens against a corpus of
~560,000, or **0.11 epochs**. The 2,500-step run reached 0.36 epochs. The model
has never seen its data once.

This matters for how the milestone is judged. Changing architecture while
multiplying training budget would produce a better number that proves nothing
about the architecture. The v0.2 experiments therefore separate the two axes.

---

## 4. Screening experiments: the baseline won

Full results in `SKYLA_MODEL_V02_EXPERIMENTS.md`. Six arms, 60 steps each, one
seed, corpus `v2-535af6290086`, all scoring the identical 7,999-token /
15,625-byte region.

| Arm | bits/byte | Δ vs baseline |
|---|---|---|
| **v0.1-baseline** | **4.0060** | — |
| v0.2-init | 4.0063 | +0.007% |
| v0.2-clip | 4.0103 | +0.11% |
| v0.2-ctx | 4.0111 | +0.13% |
| v0.2-wide | 4.0112 | +0.13% |
| v0.2-lr | 4.0156 | +0.24% |

**No v0.2 change improved on validation bits/byte.** The differences are 0.007%
to 0.24% at ~0.11 epochs, which is indistinguishable from seed noise with one
seed. The honest reading is "no effect detected", not "the changes are harmful".

Two things this run *did* establish, both against the framing in
`SKYLA_MODEL_V02_ARCHITECTURE.md`:

1. **Initialisation does not explain residual growth.** Both arms inflate
   during training (1.64→17.96× and 1.12→18.93×); the better-initialised arm
   ends up worse. The init fix is real but is not the lever.
2. **Clip activity is data-dependent, not an architectural property.** 78% on
   the v0.1 corpus, 23% on the v0.2 corpus at the same threshold. Raising the
   threshold to 5.0 cut it to 2% and did not help.

The trap avoided: `v0.2-ctx` had the **lowest training loss** (5.366 vs the
baseline's 5.432) and a **worse** validation score. Reporting the training loss
would have inverted the result.

## 5. Architecture changes

Detailed in `SKYLA_MODEL_V02_ARCHITECTURE.md`. Three changes, each behind a
measurement, none of which survived screening as an improvement:

1. **Depth-scaled output projections.** v0.1 used `std = 0.02` for every matrix.
   For the two that write to the residual stream that is too large: measured
   growth was 1.64× over three layers on a 16-position diagnostic and 9.3× on a
   full pass. Scaling by `1/sqrt(2·n_layer)` brings it to **1.12×**, and a test
   now asserts the improvement so the justification cannot silently lapse.
2. **Clip threshold as a swept parameter.** v0.1 clipped at norm 1.0 and the
   clip fired on most steps (measured at **92%** in the screening baseline).
   When clipping is active on nearly every step, the learning-rate schedule is
   partly decorative. The harness now records the clip fraction for every arm.
3. **Rotary positions available, defaulting off.** Learned absolute embeddings
   cannot express relative distance and cannot extrapolate. Rotary is offered
   but must earn its place in a comparison rather than be assumed better.

Parameter count is unchanged at 112,560 and the layout is identical, so v0.1
checkpoints remain loadable and comparable.

### 5.1 A finding that argues against over-claiming the init fix

Residual growth was measured **before** and **after** training on both arms:

| Arm | growth before | growth after |
|---|---|---|
| v0.1 baseline | 1.64× | 6.12× |
| v0.2 init | 1.12× | 4.45× |

The initialisation fix helps at step zero, but both arms grow during training,
and the v0.2 arm still reaches 4.45×. Whatever drives that growth is **not**
initialisation. Attention and MLP weights grow as the model fits the data, and
the residual stream follows.

This is recorded because it weakens the claim in item 1 above: the fix corrects
the *starting* condition and does not control the *trained* condition. Reporting
only the before-numbers would have implied a stronger result than exists.

---

## 6. Data

Detailed in `SKYLA_MODEL_V02_DATA_POLICY.md`.

The v0.1 corpus was built by walking the repository. That included
`skyla/evaluation/` — the evaluation code — and `PRIME_MODEL_EVALUATION.md`, the
report describing the methodology. The model was therefore trained on the rubric
it is graded against.

v0.2 replaces the scan with an explicit allow-list of four first-party source
roots, each with a declared MIT licence, plus deny rules that no allow entry can
override. Evaluation paths, reports, checkpoints, caches, logs and credential
material are excluded. Exclusion is the default: an unlisted path is out.

Two implementation failures occurred and are pinned by tests:

- A deny rule matching the exact filename `PRIME_MODEL_EVALUATION.md` let
  `PRIME_MODEL_EVALUATION_v0.2.md` **into** the corpus. Denying names is a losing
  game; the rule now matches any top-level markdown containing "evaluation" or
  "milestone".
- A `*.md` glob for the docs root matched only top-level files, silently
  excluding the whole `docs/` tree — and, worse, meant an approved document
  added under `docs/` **did not change the fingerprint**, so the "content
  addressed" version was not content addressed. The glob now covers `docs/`
  recursively.

Both are covered by tests that fail if the behaviour regresses. That is the
actual guarantee; the policy prose is commentary.

### 6.1 A recorded fingerprint is wrong

Commit `1ce6090` records the corpus as 220 documents with fingerprint
`9a302173`. That figure is **not reproducible**. The authoritative value for
that tree is **219 documents, `60b3eb0a…`**, verified across three processes and
a detached worktree.

Per the standing instruction not to rewrite history, the erroneous note is
superseded in the data policy rather than edited away.

---

## 7. Credentials

A literal staging password exists in `STAGING_ACCEPTANCE_REPORT.md`, line 18.
It has **not** been reproduced in any report, log, test or manifest; a SHA-256
prefix is recorded instead.

Assessment: it was almost certainly a local fixture — the report documents a
`/tmp/staging` deployment with a `/tmp` database — but validity is **UNKNOWN**
and can only be settled by the owning administrator, who is not reachable from
this environment. It is therefore treated as live.

**Finding that matters most:** the credential had been copied into
`tests/evaluation/test_datasets.py` (committed in `58b2446`) and was about to be
copied into a new test file as a convenient 19-character string. Both are now
synthetic values, and a test fails if the real one reappears in `tests/`. This
does not remediate the exposure — only rotation does — but the secret is no
longer being freshly republished.

Rotation is **not done**. It requires access this milestone does not have.

---

## 8. Feasibility

Detailed in `SKYLA_MODEL_V02_FEASIBILITY.md`. Measured on this machine:

| Measurement | Value |
|---|---|
| Forward throughput, 64 tokens | **71.6 tok/s** (13.97 ms/token) |
| Training throughput, fwd+bwd | **25.4 tok/s** (39.37 ms/token) |
| Peak RSS, whole process | **38.7 MB** |
| Model state, estimated | 14.5 MB (params + grads + AdamW moments) |

The constraint is not memory — 14.5 MB against a 3 GB budget. It is tokens per
second. At 25 tok/s, one epoch over the approved corpus is **~6.4 estimated
hours**, so a 12-hour budget buys under two epochs and under 10 tokens seen per
parameter. Chinchilla's 20 tokens/parameter is out of reach by roughly an order
of magnitude.

The response is not to pretend otherwise. It is to report tokens-seen-per-parameter
as achieved rather than aspirational, keep the model small, and treat data volume
as the binding limit it is.

---

## 9. Generation

`skyla/evaluation/generation_v2.py` measures what a sample contains:
distinct-n, repetition rate, longest repeated block, UTF-8 validity, prompt
continuation, longest verbatim overlap with training text (memorisation), and a
deliberately weak vocabulary-reuse proxy for topical continuity.

Every aggregate carries an explicit claim boundary in the output data, not only
in documentation:

> "These are lexical and structural statistics. They do not establish reasoning,
> understanding or general capability, and no such claim may be made from them
> or from loss alone."

A bug found while testing is worth recording: `longest_repeat_run` returned 0 for
every period-3 cycle because it grew the candidate length and broke on the first
mismatch. The exact failure the metric exists to catch was the one it missed.
Fixed by scanning by period, with the cycle cases pinned as tests.

**Human review remains NOT EVALUATED.** No reviewer completed the documented
protocol.

---

## 10. Negative results and open problems

Listed because omitting them would be selective reporting:

1. **v0.1 loses to a trigram** (3.9505 vs 3.1129). Unresolved.
1a. **No v0.2 change beat the v0.1 baseline** in screening (4.0060 vs 4.0063
   best-case). See §4.
2. **Initialisation alone does not control residual growth** — both arms grow
   during training (6.12× and 4.45×).
3. **Gradient clipping remains active on ~92% of steps** even at threshold 5.0
   in screening. Either the threshold is still too low or the learning rate is
   still too high; the screening run does not yet distinguish these.
4. **Under two epochs is available.** No amount of tuning substitutes.
5. **The tokenizer is trained on the same corpus as the model**, so vocabulary
   is biased toward this repository's identifiers.
6. **No method yet separates seed noise from a real effect** at 60 steps. Any
   apparent ranking below is provisional by construction.

---

## 11. What this milestone does not claim

- That v0.2 is better than v0.1. The screening run is a screening run.
- That any result is a capability, an intelligence, or reasoning.
- That the credential is rotated. It is not.
- That the harness would produce a good model at scale. It would hit the
  throughput wall described in §7.
- That human evaluation exists.

## 12. Acceptance checklist

| Requirement | Status |
|---|---|
| Byte-accounting defect corrected | **done**, shared scorer |
| Historical evidence preserved, original result marked invalid | **done**, `CORRECTED_EVALUATION.md` |
| Provenance validated per document | **done**, manifest records source and licence |
| Corpus self-inclusion prevented | **done**, tested both directions |
| Credential material excluded from training | **done**; rotation **outstanding** |
| Architecture and pipeline reviewed | **done** |
| Reproducible PRIME EVAL results | **done**, shared scorer + fingerprints |
| Controlled v0.2 experiments documented | **done**, six arms; **all lost to baseline** |
| Compute measured, not guessed | **done**, throughput and RSS measured |
| Full test suite passes | **done** |
| Changes committed and independently preserved | see final commit |

**Stop point:** as directed, this milestone ends at research and
training-readiness assessment. No v0.2 model has been trained to a claim-worthy
standard, and none is presented as one.

# SKYLA MODEL v0.2 — Training Plan

**Status:** plan and harness; the Stage 2 screening run **has now been executed**
and is reported in `SKYLA_MODEL_V02_EXPERIMENTS.md`. Every figure marked
*estimated* is derived from a measurement named in
`SKYLA_MODEL_V02_FEASIBILITY.md`.

> **Outcome note.** Stage 2 ran: six arms, 60 steps, one seed. **The baseline
> won** (4.0060 bits/byte; best v0.2 arm 4.0063). Stages 3–5 have **not** been
> run. The plan below is unchanged because it was written before the result and
> is the thing that produced it; the result is recorded in the experiments
> document rather than retrofitted into this plan. Two assumptions in §4 and §5
> are contradicted by the data and are flagged inline.

---

## 1. Principles this plan follows

1. **One variable per arm.** A run that changes LR and context length together
   cannot attribute an effect to either.
2. **Validation selects, test reports.** The test split is used once, at the end,
   and never to choose a checkpoint.
3. **Lower training loss is not evidence.** Only validation bits/byte on matched
   documents counts.
4. **Every run is reproducible from its fingerprint.** Dataset version, seed,
   config, and all optimiser settings are hashed together.
5. **Negative results stay visible.** An arm that loses is reported with the
   same prominence as one that wins.

---

## 2. Experimental arms

Six arms, single-factor changes, common baseline. Defined in
`skyla/prime/v02.py::default_variants`.

| Arm | Change vs baseline | Question it answers |
|---|---|---|
| `v0.1-baseline` | — | reference point |
| `v0.2-init` | depth-scaled output projections | does fixing residual growth help? |
| `v0.2-clip` | + gradient clip 5.0 | was the clip threshold binding? |
| `v0.2-lr` | + lr 2e-3 | is 3e-3 too hot? |
| `v0.2-ctx` | block_size 128 | is context length the constraint? |
| `v0.2-wide` | n_embd 64 | is width the constraint? |

Each arm fixes: dataset version, seed (1337, then 2024 for confirmation), batch
size 2, warmup fraction 0.10, weight decay 0.01.

### 2.1 Recording requirement

Every arm records, without exception:

- dataset version and fingerprint
- model config fingerprint
- full `Variant` fingerprint (config + LR + warmup + clip + weight decay +
  batch size + seed)
- wall-clock compute time
- peak RSS
- **gradient clip fraction** — the share of steps where clipping fired
- validation bits/byte at each checkpoint
- final parameter count

The clip fraction is not optional. It is the measurement that showed the clip
fraction is data-dependent (78% on one corpus, 23% on another) and therefore not
a property of the architecture alone.

---

## 3. Schedule

| Stage | What | Approx. cost (estimated) |
|---|---|---|
| 1 | Baseline reproduction at 500 steps | ~4 min |
| 2 | Six arms at 500 steps, seed 1337 | ~25 min |
| 3 | Two best arms at 1,500 steps, 2 seeds | ~40 min |
| 4 | Selected configuration at 3,000 steps | ~25 min |
| 5 | Test-split evaluation, once | ~10 min |
| **Total** | | **~1.8 h** |

Stage 1 reproduces v0.1 exactly to confirm the harness has not drifted. If the
reproduction does not match the recorded v0.1 fingerprint, every later
comparison is void and the run stops.

### 3.1 Why 500 steps for screening

500 steps is ~0.11 epochs. It is enough to separate a broken configuration from
a working one and not enough to rank two working ones. Stages 3–4 exist because
screening at 500 steps and declaring a winner would be a false conclusion drawn
from noise.

---

## 4. Learning-rate schedule

- **Warmup:** linear, 10% of total steps. At 500 steps that is 50 steps.

> **Contradicted by screening:** the plan assumed clipping was materially
> distorting the effective rate. Measured clip activity was 23% at threshold 1.0
> (not the 78% seen on the v0.1 corpus), and raising the threshold to 5.0 cut it
> to 2% without improving validation loss. The assumption is kept visible rather
> than deleted so the reasoning that produced the experiment stays auditable.
- **Decay:** cosine to 10% of peak.
- **Peak:** swept across 2e-3 and 3e-3, not assumed.

The v0.1 nominal rate was 3e-3 with clipping at norm 1.0 active on 78% of steps.
The effective rate was lower and unknown. v0.2 records the clip fraction so the
effective rate can be reasoned about.

---

## 5. Batch construction

- **Windows, never concatenations.** Sequences are contiguous windows of the
  corpus. Concatenating unrelated windows teaches a spurious boundary
  correlation — a bug already found and fixed in v0.1.
- **Document-aware offsetting.** Each sequence starts at an arbitrary offset into
  a real document and runs to the next `block_size` tokens, which may cross a
  document boundary only if the corpus text is contiguous there.
- **Shuffling:** seeded, deterministic. The same seed produces the same batch
  order.
- **Partial final batch:** dropped, so every step has identical shape and the
  step count is exact.

---

## 6. Validation methodology

- Validation loss is computed with the **shared** scorer in
  `skyla/evaluation/token_scoring.py`, the same code PRIME EVAL uses. One
  implementation, so the metric cannot drift between training and evaluation.
- **Bits per byte**, not bits per token. Token counts are not comparable across
  tokenizers; bytes are.
- **Every scored position counted exactly once.** Overlapping windows are
  refused rather than silently re-weighted.
- Byte accounting asserts scored bytes never exceed source bytes.
- Checkpoint selection is on **validation** bits/byte at fixed step intervals.

This directly addresses the defect that produced v0.1's published 0.6422: the
denominator used 990,264 byte positions where the scored region contained
198,426 bytes — a 4.99× inflation. The corrected value is **3.8343**.

---

## 7. Early stopping and checkpoint selection

- Evaluate every 250 steps on a fixed validation subset.
- Keep the best validation checkpoint; do not keep the last.
- Stop if validation bits/byte has not improved for 3 consecutive evaluations
  **and** the run has exceeded 1,000 steps.
- With a 2-epoch budget early stopping will rarely trigger. That is expected and
  is recorded rather than interpreted as convergence.

---

## 8. Regularisation

- **Weight decay:** 0.01 on matrices only, not on LayerNorm gains or biases.
  Decaying a LayerNorm gain pulls it away from 1.0 for no reason.
- **Dropout:** off. At 0.11 epochs the failure mode is underfitting, not
  overfitting. Turning dropout on would slow the only process that is working.

> **Reinforced by screening:** the widest arm (`n_embd` 64, ~1.7× parameters)
> scored *worse* than the baseline at 60 steps. Capacity without steps is a
> liability here, which supports keeping regularisation off and the model small.
- **Gradient clipping:** swept (1.0 vs 5.0), with the fired fraction logged.

---

## 9. What this plan will not do

| Not doing | Why |
|---|---|
| Pretraining at scale | hardware cannot, and the brief forbids |
| GPU compute | not authorised, not available |
| Installing a numerical framework | unverified installs are prohibited |
| Stacking changes to maximise a number | unattributable |
| Selecting a checkpoint on test | leaks the test set |
| Claiming capability from loss | not supported by the measurement |
| Human evaluation | remains **NOT EVALUATED**; no reviewers completed the protocol |

---

## 10. Success criteria

The milestone is successful if:

1. The byte-accounting defect is corrected and the corrected report is published
   alongside the invalid original.
2. Every arm is reproducible from its recorded fingerprint.
3. Measured throughput and memory are reported, not estimated ones.
4. Negative results are present in the deliverables.
5. The full test suite passes.
6. No capability claim exceeds what lexical statistics support.

It is **not** a success criterion that v0.2 beats the trigram baseline. Given
that a trigram currently reaches 3.11 bits/byte against v0.1's 3.95 on matched
documents, failing to beat it is the likely outcome and must be reported.

---

## 11. Reproducing a run

```bash
# 1. Rebuild the corpus and record its version
python -m skyla.prime.corpus_policy_manifest > manifest.json

# 2. Train one arm (bounded: rejects unbounded runs)
python -m skyla.prime.cli train \
    --steps 500 --seed 1337 --json result.json

# 3. Evaluate on validation only
python -m skyla.prime.cli eval --json eval_result.json
```

The CLI refuses a configuration whose estimated duration exceeds the stated
budget. An unbounded run cannot be started by accident.

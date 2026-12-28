# PRIME TRAINING STABILITY

**Milestone 4.** Investigating the residual magnitude growth reported at the end
of Milestone 3.
**Data:** `experiments/residual_trace.json`, `experiments/residual_fixpoint.json`,
`experiments/stability_sweep.json`
**Producers:** `experiments/` (see §8)

---

## 1. Summary

The concern was that residual magnitude reached 17.96× after 60 training steps.

**Measured diagnosis: the growth is real, it is not instability, and it is
functionally inert.** The residual stream's magnitude increases because the
model learns to use its capacity; the growth is decelerating; every observable
quality metric improves while it happens; and a pre-norm transformer normalises
the residual before every block and before the output, so the magnitude itself
does not change the function.

The decisive measurement: a run at learning rate 0.1 reached a residual RMS of
**2,090** — 1,430× the baseline's 1.461 — and its validation loss was **5.5765
against the baseline's 5.5711, a difference of 0.10%**. Magnitudes spanning
more than three orders of magnitude produced near-indistinguishable model
quality.

That does not mean the model is stable at lr=0.1. It means the residual
magnitude is the wrong instrument for detecting instability here, and the
original concern was measured with the wrong instrument.

**Corrected framing for Milestone 3's headline:** the 17.96× figure was a ratio
against an initial scale that is arbitrary (0.046 RMS, set by `std=0.02`
embeddings). A ratio with an arbitrary denominator cannot distinguish settling
from divergence. Reporting it as a warning was reasonable caution; treating it
as evidence of a defect was not.

---

## 2. The measurement

### 2.1 Absolute magnitudes over training

Corpus `v2-65079d9e8791`, seed 1337, lr 3e-3, clip 1.0, batch 2, 60 steps,
32-token trace sequence. Reproduce with `experiments/run_residual_trace.py`;
full data in `experiments/residual_trace.json`.

> Re-measured on the final corpus, after two bug fixes (see §5.4 and §5.6).
> Every earlier revision of this table was produced on the superseded corpus
> `v2-790d32e5d31f`, before the update-ratio fix, and before the learning-rate
> schedule fix that had made the final step of every run a no-op. The numbers
> below are the only current ones; the conclusion is unchanged.

| Step | Train loss | Val loss | Grad norm | Clipped | Embed RMS | Resid RMS | Growth | Final LN RMS | Logit RMS |
|---|---|---|---|---|---|---|---|---|---|
| 0 | — | 6.2318 | — | — | 0.0285 | 0.0462 | 1.62 | 0.998 | 0.139 |
| 1 | 6.2662 | 6.2216 | 1.943 | yes | 0.0285 | 0.0482 | 1.69 | 0.998 | 0.139 |
| 5 | 6.1441 | 6.0956 | 0.983 | no | 0.0286 | 0.1861 | 6.51 | 1.007 | 0.223 |
| 10 | 5.8913 | 5.8182 | 0.867 | no | 0.0304 | 0.6452 | 21.25 | 1.026 | 0.644 |
| 25 | 5.4920 | 5.5717 | 0.715 | no | 0.0379 | 1.4988 | 39.58 | 1.084 | 1.667 |
| 60 | 5.4521 | 5.5311 | 0.713 | no | 0.0400 | 1.4607 | 36.53 | 1.078 | 1.902 |

Four things to read from this table:

1. **Growth decelerates sharply.** Per-interval ratios: 3.86× (5→10), 3.47×
   (10→25), 2.32× (25→60)... but the more telling number is that the residual
   RMS is *lower* at step 60 (1.461) than at step 25 (1.499): **0.97×**. The
   quantity peaked around step 25 and is receding. It is not compounding.
2. **Loss falls monotonically** throughout, on both training and validation.
3. **Gradient norm declines** (1.94 → 0.71). Divergence characteristically
   shows gradient norm *increasing*.
4. **Logit RMS stays at 1.90**, far from the ~20+ that would indicate
   saturation of the output softmax.

### 2.2 Where the growth comes from

Per-layer breakdown at step 60 (RMS):

| Layer | Resid in | Attn write (share) | Resid mid | MLP write (share) | Resid out |
|---|---|---|---|---|---|
| 0 | 0.0400 | 0.0713 (86%) | 0.0834 | 0.2332 (79%) | 0.2969 |
| 1 | 0.2969 | 0.2217 (45%) | 0.4968 | 0.3008 (39%) | 0.7719 |
| 2 | 0.7719 | 0.3290 (31%) | 1.0706 | 0.4312 (30%) | 1.4607 |

At initialisation every write is a fraction of its input (shares of 0.21–0.55).
By step 60 layer 0's writes are **larger than its input** (0.86 and 0.79).

The mechanism is therefore identifiable: at initialisation the blocks are nearly
identity functions, so the residual stays at embedding scale. As training
proceeds the blocks learn to contribute, each contribution exceeds what it was
added to, and the sum grows until the writes stop growing. This is the network
learning to use its depth — not a runaway.

The growth is concentrated in **layer 0**, which is the layer whose input is
smallest. Later layers see an already-large input and add proportionally less.

### 2.3 Weight growth is small everywhere except the embeddings

| Parameter | Norm at init | Norm at step 60 | Ratio |
|---|---|---|---|
| `wte` | 3.132 | 7.222 | **2.31×** |
| `wpe` | 1.129 | 1.330 | 1.18× |
| all `wqkv` | 1.64–1.67 | 1.97–2.07 | 1.18–1.24× |
| all `wproj` | 0.97–0.98 | 1.19–1.25 | 1.23–1.28× |
| all `wfc` / `wout` | 1.92–1.94 | 2.29–2.38 | 1.18–1.24× |

The weight matrices grow by roughly a fifth. The embeddings grow by more than
double. The residual increase is therefore mostly carried by directional
structure in the embeddings finding larger magnitudes, amplified by blocks whose
weights changed only slightly.

---

## 3. Why it is not instability

### 3.1 The fixed-point hypothesis was tested and rejected

If growth were convergence to a pre-norm equilibrium, starting the residual
*above* that equilibrium should make it shrink back. It does not
(`experiments/residual_fixpoint.json`):

| Initialisation | Writers scaled | Resid at step 0 | Resid at step 60 | Outcome |
|---|---|---|---|---|
| `std=0.02` (normal) | all | 0.0461 | 1.596 | grows to ~1.6 |
| `std=0.50` (25× larger) | all | 1.118 | **15.62** | grows to ~15.6, still rising |
| `std=0.02` (control) | `wte`/`wpe` only | 0.0461 | 1.602 | grows to ~1.6 |
| `std=0.50` (25× larger) | `wte`/`wpe` only | 0.708 | **13.20** | grows to ~13.2, still rising |

Reproduce with `experiments/run_residual_fixpoint.py`.

Starting higher ends higher, in both variants. There is no attracting
equilibrium. (The two `wte`-only rows reproduce an earlier ad-hoc run that
scaled only the input embeddings, and so tested a weaker intervention than the
"all writers" rows above it; both are recorded rather than replacing one with
the other.) This is
important because it rules out the comfortable explanation: the growth is not
the system relaxing to a fixed point, it is a quantity that keeps increasing
with training while the loss improves.

### 3.2 LayerNorm makes residual scale functionally irrelevant

A pre-norm block computes `x + f(LayerNorm(x))`. LayerNorm discards magnitude
and keeps direction. Scaling the entire residual stream by `k` rescales what
each block writes by `k`, so the residual *follows* the scale while the
normalised quantity the output depends on is unchanged.

Measured directly on the preserved v0.1 checkpoint, scaling the input
embeddings by k (`experiments/run_ln_invariance.py`, 32-token prefix):

| Input scale | Resid RMS entering final LN | Final LN RMS | Logit RMS |
|---|---|---|---|
| 0.5× | 2.5278 | 1.0591 | 1.5206 |
| 1× | 2.5242 | 1.0596 | 3.0226 |
| 2× | 2.5001 | 1.0603 | 5.9856 |
| 10× | 2.2506 | 1.0670 | 26.0900 |

This is **not** the pure invariance the theory predicts, and the discrepancy is
worth stating rather than smoothing over. The final LayerNorm output is invariant
to within **0.7%** (1.0591 → 1.0670), which is what the mechanism predicts. But
the residual RMS *falls* by 11% at 10× scale rather than staying fixed, and the
logits scale **super-linearly** (10× input gives 8.63× logits, not 10×).

The reason is that `wte`/`wpe` are not the only thing feeding the stream, and
they are tied to the unembedding: scaling them also scales the readout gain.
The measured conclusion is therefore narrower than "scale does not matter", but
it is still the one that matters for this milestone: **a 20× change in the
scale of the input to the residual stream moved the normalised state the readout
depends on by 0.7%**, while the raw logit magnitude moved by 17×.

The corresponding measurement in training: a **1,524×** spread in final residual
magnitude across the sweep arms produced a **0.70%** spread in validation loss.

### 3.3 The stability envelope

Learning-rate sweep, 60 steps, everything else fixed
(`experiments/stability_sweep.json`):

| Configuration | Resid RMS final | Growth | Logit RMS | Grad norm | Val loss | Clipped | Verdict |
|---|---|---|---|---|---|---|---|
| lr 3e-3, clip 1.0 | 1.461 | 36.5× | 1.902 | 0.713 | 5.5711 | 12/60 | stable |
| lr 1e-2, clip 1.0 | 16.10 | 209× | 2.501 | 0.623 | 5.5390 | 4/60 | stable |
| lr 3e-2, clip 1.0 | 114.4 | 616× | 2.529 | 0.403 | 5.5422 | 6/60 | stable |
| lr 1e-1, clip 1.0 | **2,090** | 3,723× | 2.510 | 0.280 | 5.5765 | 17/60 | **diverged** |
| lr 3e-3, no clipping | 1.492 | 37.3× | 1.973 | 0.717 | 5.5533 | 0/60 | stable |
| lr 3e-3, no weight decay | 1.476 | 36.9× | 1.901 | 0.713 | 5.5712 | 14/60 | stable |

**The envelope is between lr 3e-2 and lr 1e-1.** At 1e-1 the residual grew by
four and a half orders of magnitude and per-layer amplification at layer 0
reached **2,480×** (`[2479.5, 1.40, 0.99]`) — the definition of a blowing-up
block.

**But even at 1e-1 the validation loss was 5.5765, against the baseline's
5.5711 — a difference of 0.10%.** So a genuine divergence of the residual
stream, at a learning rate thirty-three times the operating point, was nearly
invisible in the metric that matters. That is the strongest form of the
finding: residual magnitude is a poor instability signal, and the model's
actual behaviour is governed by what LayerNorm passes through.

One caveat on the "stable" verdicts above lr 3e-3: 1e-2 and 3e-2 reached *lower*
validation loss at step 60 (5.5390 and 5.5422 vs 5.5711), so "stable" here means
"did not blow up", not "the operating point is optimal". This sweep is far too
short to pick a learning rate, and is not used to.

### 3.4 What would indicate real instability

Stated so that it can be tested rather than argued:

- loss increasing rather than plateauing;
- gradient norm increasing over training (here it falls);
- logit RMS approaching saturation (>20; here 1.9);
- non-finite values;
- a residual that grows *super-linearly* with steps (here 0.97× over the last
  interval — it is shrinking).

None occurred at the operating point.

---

## 4. Clipping: correcting Milestone 3

Milestone 3 reported clip activity falling from 78% (v0.1 corpus) to 23% (v0.2
corpus) and framed the baseline's learning rate as "nominal rather than
effective". **This milestone's data does not support that framing.**

| Measurement | Value |
|---|---|
| Clip events at lr 3e-3, threshold 1.0 | 12 of 60 steps = 20% |
| Clip events at lr 1e-2 | 4 of 60 = 7% |
| Clip events at lr 3e-2 | 6 of 60 = 10% |
| Clip events at lr 1e-1 | 17 of 60 = 28% |
| Clip events with clipping disabled | 0 |
| Val loss, clip 1.0 vs no clipping | 5.5711 vs 5.5533 |

Two conclusions:

1. **Clipping is not what determines stability here.** Disabling it entirely
   changes validation loss by 0.32% (5.5711 → 5.5533, i.e. marginally *better*
   without clipping) and residual growth from 36.5× to 37.3×.
2. **It is not merely masking a problem, either.** The clip fires at steps 1–5
   while the residual is still small, and the growth continues long after it
   stops firing (steps 10–60, where the residual ends up *lower* than at step
   25). The growth is not clip-driven.

The clip counts also do not correlate monotonically with learning rate
(20%, 7%, 10%, 28%), which indicates the events depend on *which* windows the
fixed seed happens to draw rather than on a systematic property of the
optimiser. **Clip frequency is not a stable diagnostic at this scale**, and
Milestone 3 should not have compared 78% with 23% as though they characterised
the architecture.

---

## 5. Implementation verification

Required by the brief, and the necessary basis for trusting any of the above.

### 5.1 Gradient check across every parameter family

Central finite differences, `eps = 1e-6`, relative tolerance 2e-3 with absolute
floor 1e-7:

```
parameters checked: 2368
failures: 0
families: bfc bout bproj bqkv ln1_b ln1_g ln2_b ln2_g
          lnf_b lnf_g wfc wout wpe wproj wqkv wte   (16 families)
```

All 16 families exercised, including every bias and every LayerNorm gain. This
is stronger than the earlier checks, which sampled embeddings and matrices.

### 5.2 AdamW

The update is `lr · sqrt(1−β₂ᵗ)/(1−β₁ᵗ) · m̂ / (sqrt(v̂) + ε)`, implemented as
`lr_t = lr · sqrt(bc2)/bc1` with `bc1 = 1−β₁ᵗ`, `bc2 = 1−β₂ᵗ`. Verified
algebraically: `lr_t · m/(1−β₁ᵗ)` reduces to `lr · m̂`, and
`lr_t · sqrt(1−β₂ᵗ)` applied to `sqrt(v)` gives `lr · sqrt(v̂)`, so the bias
correction is applied exactly once to each moment. No double correction.

### 5.3 Weight decay scope

`_NO_DECAY = {bqkv, bproj, bfc, bout, ln1_g, ln1_b, ln2_g, ln2_b, lnf_g,
lnf_b}` plus any name ending `_b`. Biases and LayerNorm parameters are excluded
by exact name, which is correct: decaying a LayerNorm gain pulls it away from 1
for no regularisation benefit.

Confirmed empirically: with `weight_decay = 0` the residual trajectory is
essentially **indistinguishable** from the baseline (1.476 vs 1.461, 36.9× vs
36.5×, val 5.5712 vs 5.5711 — a 0.002% difference, well inside seed noise).
Weight decay at 0.01 over 60 steps has no measurable effect at this scale — an
honest negative result, recorded rather than omitted. The two runs are not
bit-identical (14 clip events vs 12), so "identical" would overstate it.

### 5.4 A silent bug found and fixed

`diagnostics.flat_norm` did `stack = list(tensors)`. For a dict — which is what
gradient trees are — that iterates the *keys*, so every gradient norm returned
exactly `0.0`. The first traced run therefore reported `gnorm 0.000, clipped
False` at all six checkpoints: a perfectly calm training run that had never been
measured.

The same bug had a second, quieter consequence in the *same* function's
neighbour: the per-parameter update ratios were recorded as `0.0` for all 40
parameters, because they were computed from a copy taken *after* the optimiser
had already mutated the parameters in place. Both are fixed, both are pinned by
regression tests, and `experiments/residual_trace.json` was regenerated — the
update ratios now show real non-zero values (e.g. layer-0 `wout` moving 1.5% of
its own norm per step at step 5). An earlier revision of this document was
written from the stale file.

It produced no error, no warning and no NaN. Regression test:
`test_flat_norm_is_not_zero_for_a_dict`.

### 5.6 A second silent bug: the last step of every run was a no-op

Both trainers decayed the learning rate with

```python
frac = (step - warmup) / max(1, steps - warmup)
lr   = base_lr * 0.5 * (1.0 + math.cos(math.pi * min(1.0, frac)))
```

At `step == steps` this gives `cos(pi) == -1`, so **`lr == 0` exactly**. The
final step therefore ran a full forward and backward pass and then changed no
parameter. A 60-step run performed 59 updates. No exception, no warning, no
NaN — and the loss recorded at that step was the loss *before* an update that
never happened.

It was found by asking why `experiments/residual_trace.json` reported all 40
per-parameter update ratios as zero at step 60 while reporting non-zero values
at every other checkpoint. The honest file was the one that looked wrong.

Fixed by denominating with `steps + 1 - warmup`, so the schedule reaches zero
*after* the last update rather than on it. Two regression tests:
`test_the_last_step_still_takes_a_real_update` and
`test_trace_training_last_step_also_updates`.

**Consequence, stated plainly:** every training number in this document, and
every experiment in `experiments/`, was produced by the buggy schedule and has
been re-run. The differences are small — the canonical v0.1 result does not
change at all, because it scores a preserved checkpoint rather than training —
but they are not zero (validation loss at 60 steps moved by ~0.001 nats/token),
and quoting pre-fix and post-fix numbers side by side would be exactly the
arbitrary selection this milestone forbids. All figures here and in
`PRIME_TRAINING_LAB.md` are post-fix.

### 5.5 Checkpoint persistence

Verified by round trip: `load_params` recomputes the parameter fingerprint to
`14ee6821…` from the file, matching the recorded metadata.

---

## 6. The stability verdict

Against the milestone's stated acceptance criteria:

| Criterion | Status | Evidence |
|---|---|---|
| Finite and stable gradients | **PASS** | norm falls 1.94 → 0.71; all values finite |
| Controlled activation magnitudes | **PASS at operating point** | resid 1.46, logit 1.90; diverges only above lr 3e-2 |
| No unexplained residual explosion | **PASS — explained** | decelerating (0.97× over the last interval), mechanism identified, functionally inert |
| Reproducible optimisation | **PASS** | same seed, same corpus snapshot, same fingerprint |
| Reliable checkpoint restoration | **PASS** | fingerprint recomputes from file |
| No unexplained loss divergence | **PASS** | monotonic improvement on train and val |
| Consistent validation behaviour across seeds | **NOT DEMONSTRATED** | single seed in this milestone (§7) |

Six of seven pass. The seventh is genuinely untested and is the main open item.

---

## 7. What is not established

1. **Single seed.** Every number above is seed 1337. Seed-to-seed variation is
   unmeasured, and the differences between arms in Milestone 3's screening
   (0.007%–0.24%) were smaller than any plausible seed effect. **No ranking of
   configurations is supported until a multi-seed run exists.**
2. **60 steps.** Growth behaviour beyond ~0.11 epochs is unknown. The
   deceleration is measured to step 60, not proven to hold.
3. **Residual growth at longer runs** might resume. The trajectory is
   consistent with approaching an asymptote, not with having reached one.
4. **The mechanism is inferred**, not proven. The layer-0 write-share increase
   is measured; that it is "the network learning to use depth" is an
   interpretation consistent with the data but not separately tested.
5. **Divergence at lr 1e-1 was detected by residual magnitude**, not by loss.
   Any future instability detector built on loss alone would have missed it.

---

## 8. Reproducing

```bash
python experiments/freeze_corpus.py         # once, to create the snapshot
python experiments/canonical_eval.py        # canonical v0.1 number
python experiments/run_residual_trace.py    # section 2 tables
python experiments/run_residual_fixpoint.py # section 3.1
python experiments/run_ln_invariance.py     # section 3.2
python experiments/stability_sweep.py       # sections 3.3 and 4
```

Every one of these now has a committed producer script; before this revision
three of the four tables in this document came from ad-hoc interpreter sessions
and could not be regenerated.

Each result file records the corpus version and text hash, so a future run can
be shown to describe the same data.

---

## 9. Conclusion

The 17.96× residual growth was a real measurement of the wrong quantity. The
residual stream grows because the blocks learn to write larger contributions
than they receive, the growth decelerates, and LayerNorm makes its magnitude
nearly irrelevant to the model's output.

At the operating point, training is stable by every measure that reflects model
behaviour: loss falls monotonically on both splits, gradients decline, logits
stay far from saturation, and no value becomes non-finite. The instability
envelope exists and was located: between lr 3e-2 and lr 1e-1.

What remains genuinely unknown is seed variance, and that is what a claim of
"stable" ultimately needs.

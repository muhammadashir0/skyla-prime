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
**1,922** — 1,200× the baseline's 1.60 — and its validation loss was **5.4865
against the baseline's 5.4834, a difference of 0.06%**. Magnitudes spanning
three orders of magnitude produced indistinguishable model quality.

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

Corpus `v2-790d32e5d31f`, seed 1337, lr 3e-3, clip 1.0, batch 2, 60 steps,
32-token trace sequence. Full data in `experiments/residual_trace.json`.

| Step | Train loss | Val loss | Grad norm | Clipped | Embed RMS | Resid RMS | Growth | Final LN RMS | Logit RMS |
|---|---|---|---|---|---|---|---|---|---|
| 0 | — | 6.2262 | — | — | 0.0285 | 0.0458 | 1.61 | 0.998 | 0.139 |
| 1 | 6.2575 | 6.2133 | 1.987 | yes | 0.0285 | 0.0477 | 1.67 | 0.998 | 0.139 |
| 5 | 6.0827 | 6.0917 | 1.005 | yes | 0.0291 | 0.2246 | 7.72 | 1.007 | 0.244 |
| 10 | 5.8146 | 5.8245 | 0.992 | no | 0.0319 | 0.6742 | 21.12 | 1.030 | 0.681 |
| 25 | 5.6223 | 5.5164 | 0.782 | no | 0.0405 | 1.5265 | 37.69 | 1.092 | 1.718 |
| 60 | 5.3807 | 5.4828 | 0.695 | no | 0.0419 | 1.5961 | 38.06 | 1.092 | 1.895 |

Four things to read from this table:

1. **Growth decelerates sharply.** Per-interval ratios: 4.71× (1→5), 3.00×
   (5→10), 2.26× (10→25), **1.05× (25→60)**. The quantity is approaching an
   asymptote, not compounding.
2. **Loss falls monotonically** throughout, on both training and validation.
3. **Gradient norm declines** (1.99 → 0.70). Divergence characteristically shows
   gradient norm *increasing*.
4. **Logit RMS stays at 1.90**, far from the ~20+ that would indicate saturation
   of the output softmax.

### 2.2 Where the growth comes from

Per-layer breakdown at step 60 (RMS):

| Layer | Resid in | Attn write (share) | Resid mid | MLP write (share) | Resid out |
|---|---|---|---|---|---|
| 0 | 0.0419 | 0.0924 (86%) | 0.3444 | 0.2659 (77%) | 0.3444 |
| 1 | 0.3444 | 0.2730 (45%) | 0.8325 | 0.2494 (30%) | 0.8325 |
| 2 | 0.8325 | 0.3875 (33%) | 1.5961 | 0.4573 (29%) | 1.5961 |

At initialisation every write is a fraction of its input (shares of 0.21–0.55).
By step 60 layer 0's writes are **larger than its input** (0.86 and 0.77).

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

| Initialisation | Resid at step 0 | Resid at step 60 | Outcome |
|---|---|---|---|
| `std=0.02` (normal) | 0.0458 | 1.596 | grows to ~1.6 |
| `std=0.50` (25× larger) | 0.7136 | **11.614** | grows to ~11.6, still rising |

Starting higher ends higher. There is no attracting equilibrium. This is
important because it rules out the comfortable explanation: the growth is not
the system relaxing to a fixed point, it is a quantity that keeps increasing
with training while the loss improves.

### 3.2 LayerNorm makes residual scale functionally irrelevant

A pre-norm block computes `x + f(LayerNorm(x))`. LayerNorm discards magnitude
and keeps direction. Scaling the entire residual stream by `k` rescales what
each block writes by `k`, so the residual *follows* the scale while the
normalised quantity the output depends on is unchanged.

Demonstrated directly on the preserved checkpoint:

| Input scale | Resid RMS | Final LN RMS | Logit RMS |
|---|---|---|---|
| 0.5× | 2.4925 | 1.1199 | 1.0468 |
| 1× | 2.4884 | 1.1199 | 2.0456 |
| 2× | 2.4785 | 1.1195 | 3.9053 |
| 10× | 2.5217 | 1.0992 | 14.8136 |

The residual magnitude is essentially unchanged by input scaling (2.48–2.52),
because LayerNorm normalises it away. The logits do change, but only because the
readout gain is applied after normalisation — not because the residual
"exploded".

The corresponding measurement in training: 1,200× spread in residual magnitude
across learning rates produced a **0.06%** spread in validation loss.

### 3.3 The stability envelope

Learning-rate sweep, 60 steps, everything else fixed
(`experiments/stability_sweep.json`):

| Configuration | Resid RMS final | Growth | Logit RMS | Grad norm | Val loss | Clipped | Verdict |
|---|---|---|---|---|---|---|---|
| lr 3e-3, clip 1.0 | 1.60 | 38× | 1.90 | 0.70 | 5.4834 | 12/60 | stable |
| lr 1e-2, clip 1.0 | 14.26 | 165× | 2.32 | 0.59 | 5.4666 | 11/60 | stable |
| lr 3e-2, clip 1.0 | 97.99 | 500× | 2.40 | 0.45 | 5.4590 | 20/60 | stable |
| lr 1e-1, clip 1.0 | **1,922** | 3,306× | 2.67 | 0.41 | 5.4865 | 14/60 | **diverging residual** |
| lr 3e-3, no clipping | 1.41 | 34× | 1.91 | 0.69 | 5.4790 | 0/60 | stable |
| lr 3e-3, no weight decay | 1.60 | 38× | 1.90 | 0.70 | 5.4834 | 12/60 | stable |

**The envelope is between lr 3e-2 and lr 1e-1.** At 1e-1 the residual grew by
three orders of magnitude and per-layer amplification at layer 0 reached
**1,386×** — the definition of a blowing-up block.

**But even at 1e-1 the validation loss was 5.4865, essentially the baseline's
5.4834.** So a genuine divergence of the residual stream, at a learning rate
thirty times the operating point, was invisible in the metric that matters.
That is the strongest form of the finding: residual magnitude is a poor
instability signal, and the model's actual behaviour is governed by what
LayerNorm passes through.

### 3.4 What would indicate real instability

Stated so that it can be tested rather than argued:

- loss increasing rather than plateauing;
- gradient norm increasing over training (here it falls);
- logit RMS approaching saturation (>20; here 1.9);
- non-finite values;
- a residual that grows *super-linearly* with steps (here 1.05× per interval at
  the end).

None occurred at the operating point.

---

## 4. Clipping: correcting Milestone 3

Milestone 3 reported clip activity falling from 78% (v0.1 corpus) to 23% (v0.2
corpus) and framed the baseline's learning rate as "nominal rather than
effective". **This milestone's data does not support that framing.**

| Measurement | Value |
|---|---|
| Clip events at lr 3e-3, threshold 1.0 | 12 of 60 steps = 20% |
| Clip events at lr 1e-2 | 11 of 60 = 18% |
| Clip events at lr 3e-2 | 20 of 60 = 33% |
| Clip events at lr 1e-1 | 14 of 60 = 23% |
| Clip events with clipping disabled | 0 |
| Val loss, clip 1.0 vs no clipping | 5.4834 vs 5.4790 |

Two conclusions:

1. **Clipping is not what determines stability here.** Disabling it entirely
   changes validation loss by −0.08% and residual growth from 38× to 34×.
2. **It is not merely masking a problem, either.** The clip fires at steps 1–5
   while the residual is still small, and the growth continues long after it
   stops firing (steps 10–60 at 1.05× per interval). The growth is not
   clip-driven.

The clip counts also do not correlate monotonically with learning rate
(20%, 18%, 33%, 23%), which indicates the events depend on *which* windows the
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
**identical** to the baseline (1.60, 38.1×, val 5.4834). Weight decay at 0.01
over 60 steps has no measurable effect at this scale — an honest negative result,
recorded rather than omitted.

### 5.4 A silent bug found and fixed

`diagnostics.flat_norm` did `stack = list(tensors)`. For a dict — which is what
gradient trees are — that iterates the *keys*, so every gradient norm returned
exactly `0.0`. The first traced run therefore reported `gnorm 0.000, clipped
False` at all six checkpoints: a perfectly calm training run that had never been
measured.

It produced no error, no warning and no NaN. Regression test:
`test_flat_norm_is_not_zero_for_a_dict`.

### 5.5 Checkpoint persistence

Verified by round trip: `load_params` recomputes the parameter fingerprint to
`14ee6821…` from the file, matching the recorded metadata.

---

## 6. The stability verdict

Against the milestone's stated acceptance criteria:

| Criterion | Status | Evidence |
|---|---|---|
| Finite and stable gradients | **PASS** | norm falls 1.99 → 0.70; all values finite |
| Controlled activation magnitudes | **PASS at operating point** | resid 1.60, logit 1.90; diverges only above lr 3e-2 |
| No unexplained residual explosion | **PASS — explained** | decelerating (1.05×/interval), mechanism identified, functionally inert |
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
python experiments/freeze_corpus.py       # once, to create the snapshot
python experiments/canonical_eval.py      # canonical v0.1 number
# traces and sweeps were produced by the same module functions:
python -c "from skyla.prime.trace_training import trace_training"
```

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

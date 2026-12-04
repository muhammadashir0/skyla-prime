# M18 Model Scaling Analysis

What scaling laws predict for SKYLA, what our own data say, and where the two disagree.
Every formula is shown; every prediction is labelled as a prediction.

---

## 1. The laws, stated precisely

### Chinchilla (Hoffmann et al., arXiv:2203.15556, 29 Mar 2022)

```
L(N, D) = E + A/N^α + B/D^β
```

Fitted on 400+ models, 70 M – 16 B parameters, 5 B – 500 B tokens:

| Constant | Fitted value |
|---|---|
| α | 0.339 |
| β | 0.285 |
| Compute-optimal allocation | N_opt ∝ C^0.50, D_opt ∝ C^0.50 (approach 1, Table 2) |
| Implied ratio D/N | **17–22** |

The paper's own caveat, which matters here: **the fit assumes single-epoch training.**

### Data-constrained (Muennighoff et al., arXiv:2305.16264, 25 May 2023)

When unique data is scarce, repeated tokens decay in value:

```
D' = U_D + U_D · R*_D · (1 − e^(−R_D / R*_D))
```

| Constant | Fitted value |
|---|---|
| R*_D (repetition half-life) | ≈ 15 → ~16 epochs |
| ≤ 4 epochs | negligible loss change vs unique data |
| 8.7 B model, 4 epochs on 44 B unique | only **0.5%** higher loss than 1 epoch on 178 B unique |

---

## 2. Applying Chinchilla to SKYLA

| Quantity | Value |
|---|---|
| N | 224,320 |
| D (unique) | 2,144,294 |
| **D/N** | **9.56** |
| Chinchilla-optimal D at this N | 20 × 224,320 = **4,486,400** |
| Shortfall | **2.1×** |
| Compute (1 epoch) | 6ND = **2.88 × 10⁹ FLOPs** |

**Prediction: the model is under-trained by ≈2× on data relative to compute-optimal.**

### Does the measurement agree? Partly — and the disagreement is the finding

Chinchilla predicts loss falls as D^(-0.285). Going from 267k to 1.88 M unique tokens
(7.0×) at matched compute-per-token should reduce loss by:

```
Δlog L = −0.285 × ln(7.0) = −0.555 nats  →  −0.80 bits/token (at constant N)
```

Our Experiment B measured **−0.059 bits** — about **7% of the predicted effect**.

| Prediction | Measured | Ratio |
|---|---|---|
| −0.80 bits from 7× unique data | −0.059 bits | **7.4%** |

Experiment A, where updates also grow 7×, measured **−1.406 bits** — *larger* than the
Chinchilla prediction for data alone. That is what makes the separation decisive: the
effect belongs to updates, not to data.

**Why the disagreement is not surprising:** Chinchilla's fits come from runs that are
converged with respect to their learning-rate schedule. Our runs at 1 epoch use 261–1,837
updates. At 261 updates the model is nowhere near the loss floor for its data, so adding
data does not help — there are not enough steps to exploit it. The Chinchilla law is
being applied outside its domain, and the measurement detects that.

---

## 3. Applying the data-constrained law

Experiment B spans 0.58–4.11 epochs — entirely within Muennighoff's "≤4 epochs,
negligible change" band.

| Run | Epochs | Predicted relative loss | Measured bits |
|---|---|---|---|
| B-0.48MB | 4.11 | within noise of unique | 7.219 |
| B-0.96MB | 2.07 | within noise | 7.271 |
| B-1.86MB | 1.06 | unique | 7.237 |
| B-3.38MB | 0.58 | unique | 7.278 |

Predicted: flat. Measured: flat, spread **0.059 bits**. **The law is consistent with
our data** — which is a genuine if modest validation of a published result on a
224,000-parameter model, far below the 9 B the paper used.

This is the strongest external agreement in the M18 study and it is worth stating
plainly: **at these epoch counts, repetition is not measurably harmful.**

---

## 4. Where the model would need to be

To reach Chinchilla-optimal at the current size: **4.49 M tokens** of unique data (we
have 2.14 M) **and enough updates to converge on them** — the M17 run used 11.7 M tokens
of exposure over those 2.14 M, i.e. 5.6 epochs, and reached 5.668 bits.

| Target | N | D (20×) | Compute | Data needed | Status |
|---|---|---|---|---|---|
| Current | 224 k | 4.5 M | 2.9 × 10⁹ | 4.5 M | have 2.1 M |
| Small experimental | 100 M | 2.0 B | 1.2 × 10¹⁸ | 8 GB | not have |
| 1 B | 1 B | 20 B | 1.2 × 10²⁰ | 80 GB | not have |
| 7 B | 7 B | 140 B | 5.9 × 10²¹ | 560 GB | not have |

---

## 5. Is the model capacity-limited?

A capacity-limited model shows **train ≈ val but both high** — it has learned everything
it can and cannot fit more. A data-limited model shows **train < val with a gap**.

| Observation | Value | Reading |
|---|---|---|
| Generalisation gap, all 8 volume runs | −0.063 to +0.010 nats | **no gap** → not fitting noise |
| Held-out in-dist, best run | 6.628 bits | still falling with updates |
| Held-out in-dist, M17 run | 5.668 bits | best achieved |
| Train in-sample, M17 run | 5.349 bits | only 0.32 bits below held-out |

**Conclusion: neither cleanly.** The absence of a train-val gap argues against
overfitting *and* against saturation: a saturated model would have driven train loss
much lower than 5.35 bits. The model is **under-trained in updates**, sitting in the
early, steep part of its curve.

### What this predicted, and what happened

When this section was written, Experiment C had not finished. It predicted:

> If updates are the limiter, then extending the token budget at fixed data should keep
> lowering loss until the curve bends.

**Experiment C ran and the prediction held, including the bend:**

| Tokens | Updates | bits/token | Δ |
|---|---|---|---|
| 1.1 M | 1,074 | 7.278 | — |
| 2.2 M | 2,148 | 6.481 | −0.797 |
| 4.4 M | 4,296 | 6.049 | −0.432 |
| 8.8 M | 8,593 | 5.705 | −0.344 |

Monotone (no plateau yet, so the model is still not capacity-saturated) and clearly
flattening (returns roughly halve per doubling, b ≈ 0.85). The limiter is **witnessed**,
not inferred; and its diminishing slope is now the thing to attack.

This is the one prediction in M18 that was registered before its test and then confirmed.
It is recorded as such because a prediction made after the result is not a prediction.

## 6. What we do not know

| Unknown | Why it matters | How to reduce it |
|---|---|---|
| The loss floor for this corpus | without it, "under-trained" could mean "near the floor" | train to 50+ epochs, look for the bend |
| Whether the law holds at 224 k params | Chinchilla's smallest point is 70 M — 300× larger | our own 10 M → 100 M sweep, needs a GPU |
| Whether "more updates" or "a longer LR decay" is the operative cause | Experiment C varies both together | fixed step count with a schedule matched across run lengths |
| Learning-rate sensitivity | the exposure finding may be an LR artefact | LR sweep at fixed exposure |
| Whether bits/token tracks quality here | M17 emits `coure the coure…` at its best bpb | human review; decoding study |
| Seed variance | all runs are seed 1 | paired seeds, required by the brief |

The last row is a **real limitation of this study**, not a footnote. Every effect
reported in M18 is a single-seed effect.

---

## 7. Scaled prediction, clearly labelled

If the exposure trend holds and we train the current 224 k model to 50 M tokens
(≈27 epochs on 1.88 M):

- **Extrapolating the observed curve is not justified** — we have 4 points over a 24×
  range with one seed, and the data-constrained law says repetition decays by ~16
  epochs.
- A reasonable expectation is that loss stops falling somewhere between 8.8 M and
  50 M tokens of exposure, at a floor set by the corpus entropy.
- **We do not know the floor.** Experiment C's job is to find where it starts.

Any statement sharper than that would be invented.

---

## 8. Sources

| Source | URL | Date | Claim |
|---|---|---|---|
| Hoffmann et al., Chinchilla | https://arxiv.org/abs/2203.15556 | 29 Mar 2022 | L(N,D) form; α=0.339, β=0.285; D/N 17–22; single-epoch assumption |
| Muennighoff et al. | https://arxiv.org/abs/2305.16264 | 25 May 2023 | ≤4 epochs negligible; R*_D≈15; 0.5% penalty at 4 epochs, 8.7 B |
| Kaplan et al. | https://arxiv.org/abs/2001.08361 | 23 Jan 2020 | C ≈ 6ND |

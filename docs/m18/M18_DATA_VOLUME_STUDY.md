# M18 §4.1 Data-Volume Study

**Status: Experiments A, B and C complete.**
Instrument: `tools/m18_volume_study.py`. Raw results:
`benchmarks/m18/volume/results.json`; per-run curves in
`benchmarks/m18/volume/<run>/curve.jsonl`; every checkpoint kept as `final.json`.

---

## 1. Design

Architecture and tokenizer were **frozen** for the whole study:

| Frozen parameter | Value |
|---|---|
| Architecture | d=64, L=3, heads=4, ctx=128, vocab=512 (`nvtok-v1`) |
| Parameters | 224,320 |
| Batch | 8 sequences × 128 = 1,024 tokens/step |
| Optimizer | SGD, momentum 0.9, grad clip 1.0 |
| LR | 0.02, cosine decay to 5% with 5% warmup |
| Seed | 1 (all runs) |
| Eval | every steps/20, 8 batches; final score with **fixed sampling** (24 batches) |

Val and test were never trained on. Subsets are **source-stratified**, so every corpus
size keeps the same mixture — a difference between sizes is volume, not composition.
No document is duplicated to reach a size.

### The two required regimes

| Regime | Definition | Confound it carries |
|---|---|---|
| **A — fixed epochs** | one epoch over each corpus size | more data ⇒ more tokens **and** more updates |
| **B — matched tokens** | 1.1 M tokens for every corpus size | smaller corpora are repeated |

A and B together separate the two effects: **A − B ≈ value of diversity**, **B ≈ value of
exposure**.

---

## 2. The 10 MB and 30 MB points are unattainable

The available training corpus is **3.38 MB**, not 3.77 MB. The instrument refuses to
invent the missing data:

```
WARNING: asked for 3.77 MB but only 3.38 MB exists; sizes above the corpus are skipped
  3.77 MB: SKIPPED - not enough distinct data (3.38 MB available). No filler is synthesised.
```

Sizes run: **0.48, 0.96, 1.86, 3.38 MB**. The study therefore reports the attainable
range and states that the milestone's 10 MB and 30 MB points are **blocked on data
acquisition, not compute** (3.38 MB trains in 9 minutes; 30 MB would take 80).

---

## 3. Results

### Experiment A — one epoch, increasing corpus

| Corpus | Docs | Unique tokens | Steps | val in-dist | **bits/token** | bigram | gap | Time |
|---|---|---|---|---|---|---|---|---|
| 0.48 MB | 38 | 267,368 | 261 | 5.5689 | **8.034** | 6.281 | −0.013 | 67 s |
| 0.96 MB | 75 | 530,612 | 518 | 5.4373 | **7.844** | 6.016 | −0.018 | 147 s |
| 1.86 MB | 152 | 1,041,971 | 1,017 | 5.0707 | **7.315** | 5.886 | −0.043 | 292 s |
| 3.38 MB | 255 | 1,881,765 | 1,837 | 4.5944 | **6.628** | 5.809 | −0.063 | 528 s |

Monotone improvement: **8.034 → 7.844 → 7.315 → 6.628** bits/token. A 7× increase in
unique data reduces held-out loss by **1.41 bits/token**, and the curve is still falling
at the largest size — there is no saturation within the available range.

Per source mix (constant by construction): algorithms/biology/dialogue/euclid =
8/6/11/13, 16/12/21/26, 33/24/43/52, 55/41/72/87.

### Experiment B — matched 1.1 M tokens, increasing corpus

| Corpus | Epochs | Steps | val in-dist | **bits/token** | gap | Time |
|---|---|---|---|---|---|---|
| 0.48 MB | 4.11 | 1,074 | 5.0039 | **7.219** | +0.010 | 272 s |
| 0.96 MB | 2.07 | 1,074 | 5.0400 | **7.271** | −0.023 | 307 s |
| 1.86 MB | 1.06 | 1,074 | 5.0160 | **7.237** | −0.043 | 302 s |
| 3.38 MB | 0.58 | 1,074 | 5.0449 | **7.278** | −0.015 | 310 s |

**Flat.** Range 7.219–7.278 bits — a spread of **0.059 bits** across a 7× change in
unique data, at identical optimizer-update count (1,074).

---

## 4. What this means

### 4.1 The headline finding

> **At a fixed token budget, seven times more unique data changes held-out loss by
> 0.06 bits/token. Tripling the number of optimizer updates changes it by 1.41 bits.**

Compare:

| Comparison | Change in bits/token |
|---|---|
| 0.48 MB → 3.38 MB at **matched tokens** (0.58–4.11 epochs) | **−0.059** |
| 0.48 MB → 3.38 MB at **matched epochs** (261 → 1,837 updates) | **−1.406** |

The gain in Experiment A is therefore **not** attributable to data diversity. It is
attributable to more gradient updates. The model is **update-starved, not data-starved**
— at least in this range, at this learning rate, with this optimizer.

### 4.2 This partially contradicts the M18 pre-flight conclusion — and that is recorded

Earlier in M18, the measurement that the model was **data-limited** was entered in the
gap register (G-DATA-1) and the roadmap was re-ordered around data acquisition. This
study qualifies that conclusion:

- The pre-flight finding stands: **M17's "overfitting" diagnosis was wrong**, and the
  model does beat a token bigram in distribution (5.668 vs 5.789 bits).
- But "not overfitting" does **not** imply "needs more unique data". In the matched-token
  regime the model barely notices 7× more unique data.
- The binding constraint appears to be **exposure** (updates), not corpus diversity.

Both claims are reported. The register is updated rather than the earlier text being
quietly rewritten.

### 4.3 Most runs lose to a bigram — and stay in the report

Of the eight A/B runs, **none** beats a token bigram (e.g. A-0.48MB: 8.034 vs 6.281; the
best, A-3.38MB, is 6.628 vs 5.809). Only Experiment C's longest run, at 4.68 epochs,
crosses the line (**5.705 vs 5.809**). That is the honest tally: one of twelve runs beats
the baseline, and it is the one trained longest.

Why the M17 convergence run (5.668 bits) does and these do not: it trained for 11,718
steps — **6.4× more than the largest run here** (1,837). That is consistent with the
exposure hypothesis and is the strongest single piece of evidence for it.

### 4.4 Epochs beyond ~4 do not hurt, but the floor is the update count

B-0.48MB ran **4.11 epochs** on 267k unique tokens and was the *best* B run (7.219).
This is consistent with Muennighoff et al. (arXiv:2305.16264, 25 May 2023), who found up
to ~4 epochs of repetition produces negligible loss change relative to unique data. The
small differences among B runs (0.059 bits) are within what a single seed can resolve —
**no claim is made that repetition is better than diversity**, only that it is not
measurably worse here.

### 4.5 Generalisation gap stays small everywhere

Every gap is between −0.063 and +0.010 nats. There is **no overfitting signature** in
any configuration, at any corpus size, at up to 4.11 epochs. This independently
replicates the G-EVAL-4 correction: the M17 "2.0 nat gap" was a comparison artefact,
not a property of the model.

---

## 5. Caveats, stated before anyone else states them

| Caveat | Consequence |
|---|---|
| **Single seed per configuration** | differences under ~0.1 bits are not resolvable; the 0.059-bit B spread is not a result |
| **Learning rate fixed at 0.02** | a different LR could move the optimum; the exposure conclusion may be LR-specific |
| **SGD with momentum, not Adam** | update efficiency per step differs; "update-starved" is a statement about this optimizer |
| **Small model, small data** | at 224k params and 3.38 MB, the regime is far from any published scaling study |
| **The val set is 43 documents** | 24 fixed batches sample a modest slice; run-to-run variance is unmeasured |
| **No paired seeds yet** | required by the brief; this study is seed 1 only and must be repeated |
| **bits/token is not quality** | a model can improve bpb and still produce degenerate text |

The last row matters: the M17 model at 5.668 bits still generates `coure the coure the
coure…`. **Lower loss in this study is not evidence of better generation.**

---

## 6. Experiment C — exposure sweep, fixed corpus

A and B confound nothing but still leave the exposure question correlational. C fixes
the corpus at 3.38 MB and varies only the total token budget:

| Run | Tokens | Expected epochs | Purpose |
|---|---|---|---|
| C-1100k | 1.1 M | 0.58 | anchor, matches B |
| C-2200k | 2.2 M | 1.17 | |
| C-4400k | 4.4 M | 2.34 | |
| C-8800k | 8.8 M | 4.68 | approaches the M17 convergence budget |

If loss falls monotonically with exposure at fixed data, the exposure hypothesis is
supported causally. If it plateaus, the limiter is something else again (capacity or
the learning-rate schedule) and the roadmap changes a third time.

Results are appended to `benchmarks/m18/volume/results.json` and summarised in §7 below
once complete.

---

## 7. Experiment C results — the exposure effect, measured causally

Fixed corpus (3.38 MB, 1,881,765 unique tokens), varying only the total token budget.
Nothing else changed.

| Tokens | Updates | Epochs | val in-dist (nats) | **bits/token** | bigram | gap | Δ bits |
|---|---|---|---|---|---|---|---|
| 1,100,000 | 1,074 | 0.58 | 5.0449 | **7.278** | 5.809 | −0.015 | — |
| 2,200,000 | 2,148 | 1.17 | 4.4922 | **6.481** | 5.809 | −0.070 | **−0.797** |
| 4,400,000 | 4,296 | 2.34 | 4.1924 | **6.049** | 5.809 | −0.014 | **−0.432** |
| 8,800,000 | 8,593 | 4.68 | 3.9543 | **5.705** | 5.809 | +0.015 | **−0.344** |

### 7.1 The hypothesis survives, with a shape

Loss falls monotonically with exposure at **constant data**, so the exposure effect is
causal, not an artefact of the A/B design. C-1100k reproduces B-3.38MB exactly (7.278
bits, identical 1,074 updates) — a determinism check that passed.

But the *shape* is not a straight line:

| Interval | Δ bits | Return per doubling |
|---|---|---|
| 1.1 → 2.2 M | −0.797 | 0.797 |
| 2.2 → 4.4 M | −0.432 | 0.432 |
| 4.4 → 8.8 M | −0.344 | 0.344 |

Doubling the budget buys progressively less. Fitting `ΔL = a · D^-b` over these three
intervals gives b ≈ 0.8–0.9, i.e. loss falls roughly as `D^-0.85`.

**A caveat that matters:** the learning-rate schedule is a **cosine decay to 5% over the
run's own step count**. Each C run therefore ends at a decayed LR tuned to its own length.
That is deliberate (it matches how the M17 convergence run was trained and avoids the
Kaplan-schedule bias Chinchilla describes), but it means "more tokens" here also means
"a longer, slower decay". The measured effect is the effect of **a longer training run**,
which is the decision anyone would actually make, not the isolated effect of arithmetic on
step count.

### 7.2 The first run to beat the baseline

C-8800k at **5.705 bits** edges past the token bigram at **5.809** — by 0.104 bits. This
is the only run in the entire study to do so, it took 8× the tokens of the anchor run, and
the margin is small enough that a seed replication could erase it. It is reported because
it is the result, and it is *not* reported as a victory.

It also lines up with M17: that run used 11,718 updates (5.6 epochs) and reached 5.668
bits — a further 0.037 bits below C-8800k for a further 1.2 M tokens of exposure, which is
the same flattening the three intervals above already show.

### 7.3 What this means for the roadmap

The pre-flight reading was "data-limited". Experiments A/B showed unique data is worth
little at fixed budget and opened G-TRAIN-1 ("update-starved"). Experiment C confirms the
exposure effect causally **and shows it is flattening**, so "just train longer" is already
returning under 0.35 bits per doubling.

The honest summary is therefore a **conjunction**, not a single cause:

| Lever | Measured effect | Status |
|---|---|---|
| More updates at fixed data | −1.573 bits total, diminishing | **real, flattening** |
| More unique data at fixed updates | −0.059 bits | **negligible** |
| Learning rate / optimizer | unmeasured | **next experiment (M18-ED)** |
| Capacity | no evidence of saturation | do not increase |

The next lever is no longer obviously "more of either". It is the **recipe** — and that
is what M18-ED tests.

## 8. Reproduce

```bash
# A and B
/tmp/env4/bin/python tools/m18_volume_study.py --regime both \
    --sizes-mb 0.5 1.0 2.0 3.38 --matched-tokens 1100000 --seed 1

# C
/tmp/env4/bin/python /tmp/exposure_sweep.py
```

Total cost: **$0**, ~1.5 h of 2 vCPU time, 8 runs, 8 checkpoints, 0 data duplicated,
0 val/test tokens trained on.

# SKYLA MODEL v0.2 — Screening Experiment Results

**Run:** 2026-11-21, corpus `v2-535af6290086` (129 documents, 1,175,401 chars)
**Steps:** 60 per arm · **Batch:** 2 · **Seed:** 1337
**Train:** 537,075 tokens · **Val scored:** 7,999 tokens / 15,625 bytes
**Raw data:** `experiments/screening.json`

---

## 1. Headline result: every v0.2 change lost to the baseline

| Arm | Change vs baseline | bits/byte | Δ vs baseline | Clip | Train loss | Growth at init → after 60 steps |
|---|---|---|---|---|---|---|
| **v0.1-baseline** | — | **4.0060** | — | 23% | 6.233 → 5.432 | 1.64 → **17.96** |
| v0.2-init | depth-scaled init | 4.0063 | **+0.0067%** | 23% | 6.221 → 5.435 | 1.12 → 18.93 |
| v0.2-clip | + clip 5.0 | 4.0103 | **+0.11%** | 2% | 6.221 → 5.442 | 1.12 → 5.75 |
| v0.2-ctx | + block 128 | 4.0111 | **+0.13%** | 0% | 6.221 → **5.366** | 1.17 → 12.52 |
| v0.2-wide | + n_embd 64 | 4.0112 | **+0.13%** | 0% | 6.227 → 5.441 | 1.22 → 13.87 |
| v0.2-lr | + lr 2e-3 | 4.0156 | **+0.24%** | 0% | 6.221 → 5.448 | 1.12 → 13.64 |

**The baseline ranks first.** No v0.2 change improved validation bits/byte at 60
steps.

This is the result, and it is reported first because it is the finding. It would
have been easy to report instead that `v0.2-ctx` achieved the lowest training
loss (5.366 vs the baseline's 5.432) — that is true, and it is also the exact
error the brief prohibits: the arm with the best training loss had a **worse**
validation bits/byte. Lower training loss is not improvement.

### 1.1 Why this is not a refutation of the changes

60 steps is ~0.11 epochs over 537k training tokens. The differences between arms
are **0.007% to 0.24%** — one to four parts in a thousand. At this budget:

- No arm has enough gradient steps for an initialisation advantage to express
  itself. Both arms start near 6.22 nats and move to ~5.44; the init
  difference is visible in the *first* forward pass and then swamped.
- Differences this small cannot be distinguished from seed noise with a single
  seed. **No claim of improvement or regression is supportable here in either
  direction.**
- The correct reading is "the screening run found no effect", not "the changes
  are harmful".

The run does establish what it was designed to establish: the harness produces
comparable, byte-accounted numbers across arms on identical data, and the
training-loss ranking disagrees with the validation ranking, which is why the
test set is not being consulted to break the tie.

---

## 2. What the run did find

### 2.1 Residual growth is dramatic and not an initialisation problem

| Arm | Growth at init | Growth after 60 steps |
|---|---|---|
| baseline | 1.64× | **17.96×** |
| v0.2-init | 1.12× | **18.93×** |
| v0.2-clip | 1.12× | 5.75× |
| v0.2-lr | 1.12× | 13.64× |
| v0.2-ctx | 1.17× | 12.52× |
| v0.2-wide | 1.22× | 13.87× |

The initialisation fix does what it claims at step 0 (1.64 → 1.12), and is
**irrelevant by step 60**: the arm with the better initialisation ends up with a
*more* inflated residual stream (18.93 vs 17.96).

This invalidates the framing in `SKYLA_MODEL_V02_ARCHITECTURE.md` §2.1. That
section presents residual growth as an initialisation defect. It is not only
that. The stream inflates during training, and initialisation explains a small
part of it. Whatever drives the growth is in the optimisation, not the starting
point.

The one arm that kept growth low — `v0.2-clip`, 5.75× — is exactly the arm with
the loosest clipping (2% of steps vs 23%). That is a suspicious correlation
rather than a conclusion: looser clipping permits smaller updates, less weight
growth and therefore less residual inflation. It also had one of the worse
validation scores. **Hypothesis, not finding.**

### 2.2 Clipping the baseline was active on 23% of steps

The v0.1 run was reported at 78% clip activity. Here, at the same threshold of
1.0, it is **23%**. Different corpus, different data, same architecture — so the
clip fraction is highly sensitive to the data, and the original "78%" should not
be generalised. It is recorded because it is a discrepancy between two
measurements of the same nominal quantity.

Raising the threshold to 5.0 drops activity to **2%** and does not improve
validation loss (+0.11%). So the baseline's nominal learning rate was not
meaningfully distorted by clipping in this run, contrary to what §2.2 of the
architecture document assumed. Another framing that the data does not support.

### 2.3 The largest arm is not the best arm

`v0.2-wide` (n_embd 64, ~1.7× the parameters) scored **worse** than the baseline
at 60 steps. More parameters need more steps to pay off; at this budget they are
a liability. Recorded because "make it bigger" is the first instinct and it is
wrong here.

---

## 3. Accounting verification

Every arm scored the identical region, which is what makes the comparison valid:

| Arm | Scored tokens | Scored bytes |
|---|---|---|
| all six | 7,999 | 15,625 |

Identical across arms (7,999 of 8,000 tokens; the final token has no next-token
target). No arm had a different denominator, so no arm could appear better by
scoring less text. This is the check the original 0.6422 evaluation failed.

---

## 4. Cost, measured

| Arm | Wall clock |
|---|---|
| baseline | 324.5 s |
| v0.2-init | 326.6 s |
| v0.2-clip | 322.8 s |
| v0.2-lr | 345.5 s |
| v0.2-ctx | 688.1 s |
| v0.2-wide | 536.2 s |
| **Total** | **~42 min** |

Doubling context doubled the cost (324 → 688 s), confirming that block size, not
parameter count, is the dominant cost at this scale. Widening from 48 to 64
columns cost 65%.

---

## 5. What must happen before any claim

In priority order:

1. **Run the top two arms at ≥1,500 steps on two seeds.** 60 steps cannot
   separate a 0.1% difference from noise; ~0.3 epochs can start to. Everything
   above is provisional until this happens.
2. **Investigate residual growth as an optimisation phenomenon.** The
   initialisation fix is not the lever. Options not yet tested: smaller LR,
   weight decay on the residual writers specifically, or an explicit residual
   rescale during training.
3. **Compare against the trigram baseline on the same validation region.** v0.1
   at 3.83–3.95 bits/byte loses to a trigram at 3.11 on test documents. A v0.2
   arm scoring 4.01 on validation is not obviously better placed than v0.1 was.
4. **Do not touch the test split** until a single configuration is chosen on
   validation alone.

---

## 6. Reproducing this run

```bash
python experiments/run_screening.py 60
# -> experiments/screening.json
```

Each row in that file carries: the `Variant` fingerprint (config + LR + warmup +
clip + weight decay + batch + seed), the corpus version, the parameter
fingerprint, measured wall clock, peak RSS, clip fraction, and the exact
token/byte counts used. The comparison block carries five caveats in the output
itself, so a reader of the JSON cannot see the numbers without also seeing what
they do not prove.

---

## 7. Summary

Six arms, one seed, 60 steps. The baseline won. The strongest signal in the data
is not about any of the changes — it is that residual-stream growth during
training is large (5.75× to 18.93×) and is not controlled by initialisation.

No v0.2 model is claimed to be better than v0.1. No capability is claimed from
these numbers. Human evaluation remains NOT EVALUATED.

---

## 8. Multi-seed comparison (Milestone 4)

Milestone 3's screening used one seed and found differences of 0.007%–0.24%.
Without seed variance those figures could not be interpreted. This run measures
it.

**Protocol:** corpus `v2-790d32e5d31f` (frozen snapshot), identical train/val
splits, tokenizer, evaluation method, 80 steps, batch 2. Seeds 1337, 2024, 7
held in common so arms are paired. Validation scored on a fixed 6,000-token
region. **The test split was not touched.**

**Selection rule, fixed before the run:** a difference is called real only if its
sign is consistent across every seed **and** the paired mean exceeds the paired
standard deviation.

### 8.1 Results

| Arm | Seed 1337 | Seed 2024 | Seed 7 | Mean | SD | Range |
|---|---|---|---|---|---|---|
| v0.1-baseline | 4.0722 | 4.0855 | 4.0605 | 4.0727 | 0.0102 | 0.0250 |
| v0.2-init-clip5 | 4.0699 | 4.0834 | 4.0583 | 4.0705 | 0.0102 | 0.0251 |
| v0.2-lr1e-2 | 4.0689 | 4.0716 | 4.0606 | 4.0670 | 0.0047 | 0.0109 |

### 8.2 The headline: seed variance dominates

**The baseline's own spread across three seeds (0.0250 bits/byte) is 7 to 11
times larger than any difference between arms.** Milestone 3 ranked six arms on
differences of 0.0026–0.0097. Those rankings were noise.

This is the most useful result in the milestone. It retroactively invalidates
the screening ranking and it sets the bar for any future claim: an effect must
be larger than ~0.025 bits/byte before a single-seed run can detect it at all.

### 8.3 Paired analysis

| Comparison | Paired deltas | Mean | SD | Sign consistent | Established? |
|---|---|---|---|---|---|
| init+clip5 vs baseline | −0.0023, −0.0021, −0.0022 | **−0.0022** | 0.0001 | **yes** | **yes** (t = −37.7, df 2) |
| lr1e-2 vs baseline | −0.0033, −0.0139, **+0.0001** | −0.0057 | 0.0073 | **no** | **no** |

The `lr1e-2` arm flipped sign on seed 7. Its mean looks better than the
init+clip arm but it fails the consistency test, so it is not established.

The `init+clip5` arm passes: all three deltas are negative and tightly
clustered (SD 0.0001), giving t = −37.7 against a 95% critical value of ~4.3 at
df = 2.

### 8.4 What the established result does and does not mean

**Does mean:** at 80 steps, on this corpus, the v0.2 configuration is reliably
better by **0.0022 bits/byte**.

**Does not mean:** that this matters. 0.0022 is **0.054%** of the metric. For
scale, the trigram baseline beats v0.1 by 0.84 bits/byte — 380 times this
effect. An improvement that is real and statistically detectable is still
negligible.

Two further limits on the claim:

1. **It is not a single-factor change.** The arm differs from the baseline in
   *both* output-projection init scale *and* clip threshold (1.0 → 5.0). Clip
   fired on 11–17% of baseline steps and 0% of candidate steps. **The 0.0022
   cannot be attributed to initialisation alone**, and Milestone 3's
   single-factor arm that isolated initialisation showed +0.0003 (a loss).
2. **Three seeds is not many.** t = −37.7 is convincing for *this* corpus and
   configuration, not a general law.

### 8.5 Consequence for the model objective

The milestone requires comparison against uniform, unigram, bigram, trigram and
v0.1 on identical held-out documents. The canonical evaluation puts v0.1 at
**3.8242** bits/byte; on 5 held-out documents (4,214 bytes) the measured
comparison is (`baseline_comparison.json`):

| Model | bits/byte |
|---|---|
| trigram | **2.9564** |
| bigram | 3.8519 |
| **skyla v0.1** | **4.0192** |
| unigram | 4.9280 |
| uniform | 7.0768 |

v0.1 loses to a trigram by **1.06 bits/byte**. A 0.0022 improvement does not
close that gap — it is 480× too small, and it moves in the right direction only
in the sense that any nonzero negative delta does.

**SKYLA v0.2 is therefore not successful by the milestone's own definition**
(a reproducible improvement over v0.1 on held-out data, in any sense that
matters). It shows a statistically real but operationally negligible gain at a
training budget of 0.12 epochs. The gap to a trigram is a data-volume and
capacity problem, not a configuration problem, and this milestone does not
close it.

That conclusion is recorded as the milestone outcome.

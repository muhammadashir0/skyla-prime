# SKYLA MODEL v0.2 — Screening Experiment Results

**Run:** 2026-11-21, corpus `v2-535af6290086` (129 documents, 1,175,401 chars)
**Steps:** 60 per arm · **Batch:** 2 · **Seed:** 1337
**Train:** 537,075 tokens · **Val scored:** 7,999 tokens / 15,625 bytes
**Raw data:** `skyla/prime/artifacts/experiments/screening.json`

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
python /tmp/run_experiments.py 60
# -> skyla/prime/artifacts/experiments/screening.json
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

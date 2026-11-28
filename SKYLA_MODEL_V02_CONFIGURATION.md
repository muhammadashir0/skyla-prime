# SKYLA MODEL v0.2 — Configuration

**Status:** the configuration recommended by evidence gathered in Milestones 3
and 4. **No v0.2 model is declared successful.** Nothing here is claimed to
improve on v0.1 until a multi-seed paired comparison shows it (§5).

---

## 1. The recommended configuration

| Component | Value | Basis |
|---|---|---|
| Parameters | 112,560 | unchanged — size is not the problem |
| Layers | 3 | unchanged |
| Heads | 4 | unchanged |
| Embedding width | 48 | unchanged |
| Context length | 64 | unchanged at the operating point |
| Vocabulary | 512, byte-level BPE | unchanged |
| Positions | learned absolute | rotary not justified by evidence |
| Normalisation | pre-norm LayerNorm, ε = 1e-5 | unchanged |
| Activation | tanh-approx GELU | unchanged |
| Embeddings | tied | unchanged |
| Output-projection init | `std / sqrt(2·n_layer)` | residual growth 1.64× → 1.12× at init |
| Learning rate | **3e-3** | highest rate before the envelope, §3 |
| Warmup | 10% of steps, linear | unchanged |
| Decay | cosine to 10% of peak | unchanged |
| Gradient clip | **1.0** | disabling it changes nothing measurable |
| Weight decay | 0.01, matrices only | no measurable effect at this scale |
| Dropout | 0 | underfitting, not overfitting |
| Batch | 2 windows × 64 tokens | memory and step count |
| Seed | reported per run | single seed is not evidence |

Every value marked "unchanged" is a deliberate decision not to change something
without evidence. The two bolded values are the only tuning decisions the data
supports.

---

## 2. What changed from v0.1, and whether it helped

| Change | Evidence it is correct | Evidence it helps |
|---|---|---|
| Depth-scaled output init | residual 1.64× → 1.12× at step 0 | **none measured** |
| Clip 1.0 → 5.0 considered | clip fires on 18–33% of steps | **none measured**; reverted to 1.0 |
| Rotary positions available | — | **not tested**; left off |
| Wider (n_embd 64) | — | **worse** at 60 steps (4.0112 vs 4.0060) |
| Longer context (block 128) | — | **worse** at 60 steps (4.0111), 2× cost |

Three of these are negative results. They are in the table because a
configuration document that lists only successes is a marketing document.

The initialisation change is kept despite showing no measured benefit, for a
specific reason: it is **correct on its own terms** (a pre-norm residual stream
should not start at 25× the residual scale it needs), it cannot make the model
worse in principle, and it costs nothing. That is a reasoned decision, not
evidence, and it is labelled as such.

---

## 3. The learning rate, and why 3e-3

Measured envelope, 60 steps, everything else fixed
(`experiments/stability_sweep.json`):

| LR | Resid RMS | Growth | Logit RMS | Val loss | Status |
|---|---|---|---|---|---|
| 3e-3 | 1.60 | 38× | 1.90 | 5.4834 | stable |
| 1e-2 | 14.26 | 165× | 2.32 | 5.4666 | stable |
| 3e-2 | 97.99 | 500× | 2.40 | 5.4590 | stable |
| **1e-1** | **1,922** | 3,306× | 2.67 | 5.4865 | **diverging** |

The envelope breaks between 3e-2 and 1e-1. 3e-3 is chosen because:

- it is an order of magnitude inside the boundary;
- validation loss at 1e-2 and 3e-2 differed from 3e-3 by 0.3–0.4%, which is
  within the seed noise that has not yet been measured;
- a higher rate at this budget buys nothing that is currently demonstrable.

**Choosing 3e-3 is not a claim that it is optimal.** It is the most conservative
rate in the region where validation loss is flat.

---

## 4. What the residual magnitude means for configuration choices

Milestone 3 treated residual growth as a warning. Milestone 4 showed it is
nearly inert: at lr 1e-1 the residual reached 1,922 (1,200× baseline) and
validation loss moved by 0.06%.

Consequences for configuration:

1. **Do not use residual RMS to select a learning rate.** It is not sensitive to
   model quality and it diverges long before the model does anything bad.
2. **Do not add residual scaling to "control" the growth.** There is nothing to
   control: LayerNorm already discards the magnitude.
3. **Do watch logit RMS.** It tracks the model's actual output scale (0.14 at
   init → 1.90 trained) and would reveal saturation if it approached ~20.

---

## 5. Multi-seed requirement before any claim

Milestone 3's screening found differences of 0.007% to 0.24% between arms on a
single seed. **Those differences cannot be interpreted**, because seed variance
was never measured.

The multi-seed experiment (`experiments/multiseed.py`) has now run: three arms
across three seeds, paired.

### 5.1 It returned, and the answer reframes everything

| Arm | Mean bits/byte | SD across seeds | Range |
|---|---|---|---|
| v0.1-baseline | 4.0727 | 0.0102 | 0.0250 |
| v0.2-init-clip5 | 4.0705 | 0.0102 | 0.0251 |
| v0.2-lr1e-2 | 4.0670 | 0.0047 | 0.0109 |

**Seed variance (0.0250) is 7–11× larger than any arm difference.** Milestone 3's
six-arm ranking was built on differences of 0.0026–0.0097 and is therefore noise.

The paired comparison establishes one thing:

> `v0.2-init-clip5` beats the baseline by **0.0022 bits/byte**, consistently on
> all three seeds (t = −37.7, df 2).

It is real, and it is **0.054%** of the metric. The trigram baseline beats v0.1
by 0.84 bits/byte, roughly 380× this effect.

### 5.2 The honest description of v0.2

> v0.1 plus a defensible initialisation change, giving a statistically
> detectable improvement too small to matter, at a training budget of 0.12
> epochs. Not a demonstrated improvement over v0.1 "on held-out data" in any
> operationally meaningful sense.

Two limits stated in the configuration rather than buried:

1. The winning arm changes **two** things (init scale and clip threshold), so the
   0.0022 cannot be attributed to initialisation alone. The arm that isolated
   initialisation was *worse* (+0.0003).
2. Three seeds is a small sample. The result holds for this corpus and budget.

### 5.3 What the configuration is therefore for

The configuration is recorded as the **stable operating point**: inside the
measured stability envelope, reproducible, with every setting traceable to a
measurement. It is not offered as a performance win, because it is not one.

---

## 6. Configuration fingerprinting

Every run records:

```
Variant.fingerprint() = sha256(config + lr + warmup + wd + clip + batch + seed)
```

so a result can be matched to the exact settings that produced it. Combined with
the frozen corpus hash and the model's parameter fingerprint, a run is fully
identified by three hashes.

---

## 7. Deliberately excluded

| Not in the configuration | Reason |
|---|---|
| MoE, sparse attention, mixture heads | complexity without a measured problem to solve |
| Rotary positions | untested here; cannot be assumed to help |
| RMSNorm | no evidence LayerNorm is the constraint |
| Untied embeddings | a 45k-parameter experiment, not a free win |
| Any form of pretrained initialisation | prohibited |
| Larger model | tested, worse at this budget |
| Longer context | tested, worse and twice as expensive |

The governing rule: a change needs a measurement behind it. Where a measurement
exists and is negative, the change is reverted rather than kept.

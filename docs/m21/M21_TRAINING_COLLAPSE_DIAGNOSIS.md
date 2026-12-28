# M21 — Training Collapse: Root-Cause Analysis

**Status: in progress. The headline conclusion of M20 — "training collapses the model" —
is not supported by the evidence collected so far. What the evidence shows is that the
champion was undertrained, not that training destroys it.**

Every number here came from a run in this repository. Where an earlier belief was
falsified, the falsification is recorded rather than quietly dropped.

---

## 1. What M20 concluded, and what M21 measured

M20 measured four configurations, all of which reduced holdout loss and produced broken
text. The conclusion recorded was "training memorises and degenerates instead of
generalising". That conclusion was reached from *short* continuations (20–200 steps).

Reproduced and confirmed intact first (§1 of the mission): corpus fingerprint
`1bedd64a…a52189`, split fingerprint `b37a12d1…`, champion sha256 `500c7fea…` verified
against its header, tokenizer vocab 512 == model vocab 512. 19 degenerate candidate
records still reproduce, all failing the generation gate.

Then the diagnosis measured the thing M20 never measured: **how much training the
champion had actually received relative to the data.**

| quantity | value |
|---|---|
| training corpus | 2,144,351 tokens (319 documents, 44 groups) |
| champion parameters | 224,320 |
| tokens per parameter, one epoch | 9.6 |
| M19 full run | 8,593 steps × 8 × 128 = **8.8M tokens ≈ 4.1 epochs** |
| M20 challenger runs | 20–200 steps = **0.01–0.09 epochs** |

A 200-step challenger saw about 2 % of one pass over the corpus.

---

## 2. The measurement that changes the picture

Continuing the champion for 1,600 steps and measuring held-out in-distribution loss:

| lr | steps | epochs | held-out id bits | change |
|---|---|---|---|---|
| — | 0 (champion) | — | 5.4843 | — |
| 0.02 | 1,600 | 0.76 | 5.4672 | **−0.0171** |
| 0.16 | 1,600 | 0.76 | 5.4921 | +0.0078 |

Neither moved. A 1,600-step continuation of the champion does not change held-out loss.

Then the same corpus at a longer horizon:

| setting | steps | epochs | val bits at start → end |
|---|---|---|---|
| 512k-token slice, lr 0.16 | 2,400 | 4.8 | 4.817 → **4.127** |
| 512k-token slice, lr 0.05 | 2,400 | 4.8 | 4.817 → **4.293** |
| full split, lr 0.16 | 1,600 | 0.76 | 5.803 → 5.59 (noisy, flat) |

Loss falls steadily once the model sees multiple epochs. It does not fall within one.

**Conclusion so far: the binding constraint is training duration, not learning rate and
not the optimiser.** The shortest-horizon hypothesis was also the one M20 tested hardest,
which is how the wrong conclusion was reached.

---

## 3. Hypotheses tested and falsified

Each of these was a plausible cause and each was measured rather than assumed.

### 3.1 Batch construction starves the model of distinct documents — FALSIFIED

`make_batches` picks 8 windows of 128 tokens per step. Measured over 200 steps on the real
document map:

```
distinct documents per step:  min 5   mean 7.68   max 9
steps containing only one document:  0.0 %
windows per epoch: 16,754   →  2,094 steps per epoch
```

7.68 distinct documents per optimiser step. Document diversity is not the problem, so a
document-balanced sampler would have been wasted effort.

### 3.2 Optimiser instability or excessive update magnitude — FALSIFIED

Over 1,600 steps at lr 0.16:

```
gradient norm:   min 0.404   max 0.839   mean 0.533     (clip is 1.0, never reached)
update/weight:   max 0.00399                            (no explosion)
```

Gradients are small and stable; clipping never fires. This is not divergence.

### 3.3 The model is capacity-bound — CONFOUNDED, AND PROBABLY WRONG

The first capacity sweep looked decisive:

| tokens in the slice | best bits | tokens/param |
|---|---|---|
| 2,000 | 0.02 | 0.01 |
| 8,000 | 1.01 | 0.04 |
| 32,000 | 3.31 | 0.14 |
| 128,000 | 4.59 | 0.57 |
| 512,000 | 4.36 | 2.28 |

Read as "loss rises with corpus size ⇒ capacity cliff". **That reading is invalid**, and
the reason is a defect in the experiment: every size got exactly 500 steps, i.e. one
epoch at every size. Larger corpora therefore received the same number of updates while
covering more material, so the sweep measured *undertraining* as a function of corpus
size, not capacity.

The follow-up that exposed this: the 512k slice at 4.8 epochs reached 4.13 bits, far below
the 4.36 the one-epoch sweep reported. Whether 224k parameters *ultimately* bind is still
open; it is not established, and it must not be cited as established.

### 3.4 The decoder was hiding the truth — MY MEASUREMENT WAS WRONG

An early diagnosis pass decoded greedily without stopping on special tokens. The champion's
most likely next tokens are control ids, so every sample became 40 repetitions of one
control byte and every generation metric read as total collapse:

```
step 0   '\x08\x08\x08\x08…'  (40×)
step 1600 '\x04\x04\x04…'
```

The product engine stops on ids 256/257/258. Re-measuring through `NativeEngine` gave
different samples entirely. Any M21 claim about generation must be produced through the
real decoder; a reimplemented one produced a false collapse.

### 3.5 Continued training improves generation — NOT SUPPORTED

At 48 tokens per prompt the output is word-salad at step 0 and word-salad at step 1600:

```
champion : '-cell ments and cococococococy, cocococy,'
step 1600: ', clugi me clave clave clave couni me clave clave couni me'
```

Cross-prompt bigram reuse 0.113 → 0.431 at lr 0.16 (worse: the same fragments appear
regardless of prompt). No configuration yet tried produces improvement here.

---

## 4. Two measurement defects in M20 that must be fixed before any claim

1. **Metrics computed without stopping on special tokens.** Fixed by routing all
   generation through `NativeEngine`.
2. **One aggregated val loss over a mixed split.** The val split is 43 in-distribution
   documents and 36 OOD documents (non-Latin dialogue the training split never contains).
   Aggregated, a real in-distribution gain can hide behind an OOD change. M21 reports them
   separately:

   | | in-distribution | OOD |
   |---|---|---|
   | champion | 5.4843 bits | 11.4169 bits |
   | M19 reported aggregate | ~5.50 bits | — |

   The champion is near-chance on OOD (log2(512) = 9 bits, so 11.4 bits is *worse* than
   uniform). No multilingual capability may be claimed.

---

## 5. The champion's own state

Measured on 200k-token samples of each split:

```
train bits 5.1698     val bits 5.9934     gap +0.8235
```

The champion fits its training data better than held-out data by 0.82 bits — the signature
of **underfitting**, not memorisation. A memorising model shows a small train loss and a
large val loss; this shows a moderate train loss and a *higher* val loss, with both well
above the entropy of English text.

M19's own result (val 5.5024 vs bigram 5.8051) is consistent with this: a 224k-parameter,
3-layer, d=64 model trained for ~4 epochs beats a bigram by 0.30 bits and is nowhere near
coherent.

---

## 6. Ranked diagnosis (current)

| rank | cause | evidence | confidence |
|---|---|---|---|
| 1 | **Training horizon far too short for the corpus** | 200-step challengers saw 2 % of one epoch; held-out loss falls steadily over 4.8 epochs and is flat within 0.76 | high |
| 2 | **Architecture too small for the task** | 224k params, 3 layers, d=64, ctx 128; train loss itself is 5.17 bits, i.e. the model cannot even fit its training data well | medium — bounded, not proven |
| 3 | Evaluation protocol combined in-distribution with OOD | 36 of 79 val docs are OOD; aggregate hides in-distribution movement | high (defect confirmed) |
| 4 | Generation metrics computed without special-token stopping | reproduced false collapse | high (defect confirmed) |
| 5 | Learning rate | 0.02 and 0.16 differ by +0.017 vs −0.008 bits at 1,600 steps: indistinguishable | low |
| 6 | Optimiser instability | grad norm 0.40–0.84, clip never fires | ruled out |
| 7 | Batch/document diversity | 7.68 distinct docs per step | ruled out |
| 8 | Tokenizer / boundary handling | vocab matches, corpus fingerprint matches, windows are non-overlapping | not implicated |

---

## 7. What this means for the mission

M21's brief was to find why training collapses the model. On the current evidence the
premise is partly wrong: short continuations do not *destroy* the champion, they leave it
essentially unchanged, and the "collapse" in M20's synthetic experiments was memorisation
of a corpus that was 26 copies of one paragraph.

The real limitation is that **224k parameters trained for ~4 epochs produce a model that
cannot generate coherent English**, and no learning-rate, batching or optimiser change
addressed that. The pending long-horizon run (8,000 steps) tests whether more training
closes the gap; if held-out loss is still falling steeply there, the recommendation is a
longer schedule, and if it flattens, the recommendation is a larger architecture.

Either way the answer is not another approval gate.

# M21 — Decision Report

**Question:** did M21 produce a genuinely usable native challenger?

**Answer: no.** Not by the mission's own §6 criterion, and not close. What M21 did produce
is a diagnosis that overturns M20's stated cause, three confirmed measurement/structural
defects, and a measured, reproducible account of where the real ceiling is.

---

## 1. Decision rule applied honestly

§6 requires a challenger to improve on the M20 champion on unseen in-distribution data,
beat the appropriate simple baseline across paired seeds, maintain substantially better
generation quality, avoid memorisation, and reproduce from a clean checkout.

| requirement | result | verdict |
|---|---|---|
| improves unseen in-distribution loss | 5.4843 → 5.2628 bits (−0.2215) over 8,000 steps | **met** |
| beats the bigram baseline (5.8051) | 5.2628 vs 5.8051 | **met**, but the champion already did |
| substantially better generation quality | still word-salad; EOS never fires | **NOT met** |
| no memorisation | longest copied span 3 → 6 words (worse) | **NOT met** |
| reproducible from documented config | yes — seeds, steps, lr, fingerprints recorded | met |

Two of five met, including the two that decide usability. **No challenger is registered
and nothing is submitted for approval. `n_approved` remains 0.**

Per §10, the experiment matrix is now closed rather than expanded, because the remaining
gap is architectural and more hyperparameter runs cannot close it.

---

## 2. What M20 concluded, and why it was wrong

M20 recorded: *"training memorises and degenerates instead of generalising."*

M21 measured the same code path and found something different. Short continuations of the
champion do not destroy it — they barely move it:

| lr | steps | epochs | held-out id bits | change |
|---|---|---|---|---|
| 0.02 | 1,600 | 0.76 | 5.4843 → 5.4672 | −0.017 |
| 0.16 | 1,600 | 0.76 | 5.4843 → 5.4921 | +0.008 |

The "collapse" M20 observed came from two places, both now understood:

1. **A synthetic corpus of 26 copies of one paragraph.** Memorising it and emitting one
   sentence forever is what gradient descent is *supposed* to do to that data. It was a
   valid demonstration that the generation gate was needed; it was not evidence about
   normal training.
2. **A measurement defect of my own.** Generation metrics were computed by greedy decoding
   *without stopping on special tokens*. The champion's top token is frequently a control
   id, so every sample became 40 repetitions of one byte and every metric read as collapse:

   ```
   step 0    '\x08\x08\x08…' (40×)
   step 1600 '\x04\x04\x04…'
   ```

   Routed through `NativeEngine`, the same checkpoints produce typed text. Any M21 claim
   about generation is produced through the real decoder for this reason.

---

## 3. What actually limits quality

### 3.1 It is not the optimiser

Across 1,600 steps at lr 0.16: gradient norm 0.404–0.839 (clip at 1.0 never fires),
update/weight peaking at 0.00399. This is stable, small-gradient training. Nothing diverges.

### 3.2 It is not document diversity or batching

Measured on the real document map over 200 steps:

```
distinct documents per optimiser step:  min 5   mean 7.68   max 9
steps containing a single document:     0.0 %
windows per epoch: 16,754  →  2,094 steps/epoch
```

Document-balanced sampling had nothing to fix, so it was not run. That is a saved
experiment, not a skipped one.

### 3.3 The horizon was too short, and fixing it helps — but not enough

M19 trained ~4.1 epochs (8,593 steps). M20's challengers trained 0.01–0.09 epochs, which
is why they changed nothing. Extending the horizon to 8,000 steps on the full split:

| | id bits | OOD bits |
|---|---|---|
| champion | 5.4843 | 11.4169 |
| +8,000 steps | **5.2628** | 11.2988 |

A real −0.2215 bits on held-out data. Generation improves on two axes and degrades on one:

| metric | champion | 8,000 steps | reading |
|---|---|---|---|
| max bigram repeat | 17 | **6** | better — less looping |
| distinct-2 | 0.423 | **0.657** | better — more varied |
| longest copied training span | 3 words | **6 words** | worse — more memorisation |
| EOS reached | 0/8 | **0/8** | unchanged — never terminates |
| coherence | word-salad | word-salad | **unchanged** |

So more training buys measurable loss and measurable diversity, and buys *no* coherence.

### 3.4 The boundary defect: the model was never taught to stop

`NativeTokenizer` defines `<pad>`=256, `<bos>`=257, `<eos>`=258. The corpus contains
**zero** occurrences of any of them, because `encode()` defaults `add_bos`/`add_eos` to
`False` and training never passed them.

Consequences, all measured:
- the engine stops on EOS (257/258) but target `258` occurs 0 times, so it has no gradient;
- 0/8 prompts terminated on EOS at every checkpoint, in every configuration;
- bos/pad/EOS decode to `''`, so a leaked special token is invisible — it looks like a
  short answer rather than a fault.

A boundary-aware run (BOS…EOS per document, 8,000 steps) was run to test whether that
explains the incoherence:

| | id bits | p(EOS at a document end) | EOS reached |
|---|---|---|---|
| boundary-aware, 8,000 steps | 5.2470 | **0.011** | 0/8 |

Loss improves marginally (5.2470 vs 5.2628). The model assigns **1.1 %** probability to a
real document boundary while generating. Boundaries help a little and do not solve it.

### 3.5 The actual ceiling

| quantity | value |
|---|---|
| parameters | 224,320 |
| architecture | d_model 64, 3 layers, context 128, vocab 512 |
| tokens per parameter per epoch | 9.6 (2.14M tokens) |
| champion train loss | 5.17 bits |
| champion held-out in-distribution | 5.48 bits |
| usable text needs roughly | 1–2 bits at this tokenization |

The model cannot fit even its own training data: train loss is 5.17 bits, only 0.3 bits
below held-out. Underfitting that severe in *both* directions — with stable small
gradients and adequate document diversity — points at capacity, not optimisation.

A confounded version of this measurement must be recorded as such. An early sweep showed
loss rising with corpus size (0.02 → 4.36 bits from 2k to 512k tokens), which reads like a
capacity cliff. **It is invalid:** every size was given exactly 500 steps, i.e. one epoch,
so the sweep measured *undertraining as a function of corpus size*. The 512k slice at 4.8
epochs reaches 4.13 bits, well below the 4.36 the one-epoch sweep reported. The conclusion
"capacity-bound" is therefore supported by the train-loss floor and the gradient stability,
**not** by that sweep.

---

## 4. Ranked diagnosis

| rank | cause | evidence | status |
|---|---|---|---|
| 1 | **Capacity/architecture** — 224k params, d=64, L=3 cannot represent the corpus | train 5.17 bits ≈ held-out 5.48; gradients stable; diversity adequate | **binding** |
| 2 | **Horizon too short in M20's challengers** (0.01–0.09 epochs) | 8,000 steps gains 0.22 bits where 1,600 gains ~0 | real, and now fixed |
| 3 | **No document boundaries** | zero BOS/EOS in 2.14M tokens; 0/8 EOS | real; costs ~0.02 bits and all termination |
| 4 | **OOD conflated with in-distribution in M20 evaluation** | 36 of 79 val docs are OOD; champion is *worse* than uniform on them (11.42 vs 9) | measurement defect, fixed |
| 5 | **Generation metrics without special-token stopping** | produced a false collapse | measurement defect, fixed |
| 6 | Learning rate | 0.02 vs 0.16 differ by ±0.02 bits at 1,600 steps | ruled out |
| 7 | Optimiser instability | grad norm 0.40–0.84, clip never fires | ruled out |
| 8 | Batch/document diversity | 7.68 distinct docs per step | ruled out |

---

## 5. The architecture comparison, and why it changes the recommendation

This report initially named capacity as the binding constraint and proposed a width/depth
comparison at a threshold of 4.0 bits, declared before running. That comparison was run
(`M21_ARCHITECTURE_COMPARISON.md`):

| d_model | layers | params | held-out id bits |
|---|---|---|---|
| 64 | 3 | 224,320 | 5.588 |
| 128 | 3 | 743,040 | **5.377** |
| 128 | 6 | 1,337,856 | 5.445 |

**All three fail the 4.0-bit threshold.** Six times the parameters buys 0.211 bits.
Capacity correctly describes the symptom -- both train and held-out loss sit near 5.5 bits
-- but parameter count is not the lever, because something else prevents the model from
fitting 2.1M tokens in about 3 epochs. The initial recommendation was half right, and the
experiment that tested it changed it.

Confound, stated rather than hidden: learning rate was fixed at 0.05 across shapes, so the
ranking between the two 128-wide variants is not established.

---

## 5b. Smallest technically justified next investigation

Not another learning-rate sweep, and not another gate.

**Change the context length, holding everything else fixed.** Every experiment from M19
through M21 used context 128. The corpus is code, mathematics and multi-section documents,
where 128 tokens cannot span a function signature, its body and a call site. It is the one
structural parameter never varied, and it is consistent with a model that memorises short
spans (overfit probe: 1.26 bits on 4,288 tokens) yet never predicts a real continuation.

If widening context to 256 or 512 does not bring held-out in-distribution loss below about
4.5 bits, then this machine's throughput (~6.7 tokens/ms) makes a usable model impractical
at this corpus size. That is a resource finding and belongs in the resource report rather
than being answered with more short runs.

Cost: one 8,000-step run per context length at the d=128 L=3 shape, roughly 70 minutes each
on the existing 2-core box. No new hardware, no paid resources.

**What must not be concluded from M21:** that SKYLA's native model is competitive, that
continued training improves it usefully, or that the improvement pipeline has produced a
deployable candidate. It has not, and the number of approved checkpoints is still zero.

---

## 6. Integrity statement

- Protected holdout: `test` split (53 documents, 563 KB) untouched. Every measurement in
  this report uses `train` for training and `val` for evaluation.
- No hyperparameter was selected on holdout feedback. The horizon extension was chosen
  because M20's challengers ran 0.01 epochs, a documented fact about those runs.
- Negative results retained: all 19 M20 candidate records still reproduce and still fail
  the generation gate.
- Confounded experiments are recorded as confounded rather than deleted (§3.5).
- No approval gate was weakened. `stage_approve` still refuses when no generation check
  has run.
- Nine regression tests in `tests/m21/` pin the corpus fingerprint, split sizes, the
  boundary defect and the current parameter count.

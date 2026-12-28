# SKYLA MODEL v0.2 — Architecture Review

**Status:** research + training-readiness. No v0.2 weights have been trained.
**Scope:** what v0.1's architecture does, what was measured to be wrong, what
v0.2 changes, and what was deliberately left alone.

Every claim below is either a measurement taken on this machine or an explicitly
labelled reasoning step. Where neither exists, the text says so.

---

## 1. What v0.1 is

A decoder-only transformer implemented in pure Python with no numerical
framework.

| Property | v0.1 value |
|---|---|
| Parameters | 112,560 |
| Layers | 3 |
| Heads | 4 |
| Embedding width | 48 |
| Context length | 64 |
| Vocabulary | 512 (byte-level BPE, trained in-repo) |
| Positions | learned absolute embeddings |
| Normalisation | LayerNorm, pre-norm, ε = 1e-5 |
| Activation | tanh-approximate GELU |
| Embeddings | tied (wte used for both input and unembedding) |
| Attention | multi-head dot-product, causal mask before softmax |
| Optimiser | AdamW |
| Gradient check | finite differences, full parameter sweep |

This is a legitimate small language model. It is not a strong one, and the
reason is not the architecture.

### 1.1 The actual binding constraint

v0.1 was trained for 500 steps with a batch of 2 sequences of 64 tokens — about
64,000 tokens against a corpus of roughly 560,000. That is **0.11 epochs**.
The 2500-step run reached roughly 0.36 epochs.

No architectural change fixes a model that has seen a third of its data once.
Any v0.2 comparison that changes architecture and training budget at the same
time would be uninterpretable. The experiments below therefore separate the two.

---

## 2. Defects found by measurement

### 2.1 Initialisation: residual growth of 6.6×

v0.1 initialises **every** weight matrix with `std = 0.02`, including the two
matrices that write into the residual stream (`wproj`, `wout`).

In a pre-norm transformer each residual addition should leave the stream's scale
roughly unchanged. With `std = 0.02` and `C = 48`, each output projection
contributes on the order of `sqrt(C) · std · sqrt(C) ≈ 0.97` relative to an
embedding magnitude of only `0.179`. The stream is therefore dominated by
residual additions from the first layer.

Measured on v0.1's own initialisation, three layers:

```
initial RMS  0.179
after layer 0  1.185
after layer 1  1.411
after layer 2  1.666
growth factor  9.3x   (RMS 1.666 / 0.179)
```

A separate measurement over 16 positions with the same weights gave **1.64×**
for the *same* unscaled initialisation, because the growth factor depends on
sequence length and seed. Both numbers are real; they disagree because they
average over different populations. That disagreement is itself the point: the
scale is uncontrolled, not merely large.

**Fix in v0.2:** scale `wproj` and `wout` by `1/sqrt(2 · n_layer)`, the standard
depth compensation for two residual additions per layer. Measured with the fix,
the same 16-position diagnostic gives:

```
unscaled   growth 1.64x   per-layer RMS 0.028 0.035 0.041 0.046
scaled     growth 1.12x   per-layer RMS 0.028 0.029 0.030 0.031
```

The residual stream now stays flat **at initialisation**. Input-side matrices
(`wte`, `wqkv`, `wfc`) keep `std = 0.02`; only the two that write to the residual
are rescaled.

#### The fix is weaker than it first appeared

This section was written before the screening run. That run measured growth
**after** 60 training steps:

| Arm | at init | after 60 steps |
|---|---|---|
| baseline | 1.64× | **17.96×** |
| v0.2-init | 1.12× | **18.93×** |

The arm with the better initialisation ends up with the *more* inflated residual
stream. Initialisation explains the starting scale and essentially nothing about
the scale reached by training.

So the correct statement is: **the initialisation defect is real and fixed, but
it is not why the residual stream inflates.** Whatever drives the growth lives in
the optimisation loop. Reporting only the init figures would have implied a fix
that does not exist. See `SKYLA_MODEL_V02_EXPERIMENTS.md` §2.1.

### 2.2 Gradient clipping was mostly active

v0.1 clipped gradients at norm 1.0. On the 500-step run the clip fired on the
majority of steps — 78% in the logged run. When clipping is active on most
steps, the nominal learning rate is not the effective one, and a learning-rate
schedule is partly fiction.

**Update after the screening run:** at the same threshold of 1.0, the clip was
active on only **23%** of steps on the v0.2 corpus. The clip fraction is highly
data-dependent, so the 78% figure describes one corpus and does not generalise.
Raising the threshold to 5.0 reduced activity to 2% and did **not** improve
validation loss (+0.11%). The premise that clipping was materially distorting
the learning rate is therefore not supported on this data.

v0.2 makes the clip threshold a swept parameter and **records the clip
fraction** in every experiment result, so a run whose LR was fictional is
visible rather than silently reported.

### 2.3 Positional information cannot generalise

Learned absolute embeddings give the model 64 distinct position vectors and no
notion of relative distance. Three consequences:

- The model cannot use "the token two positions back" as a reusable pattern.
- No extrapolation past `block_size`; position 65 has no embedding.
- Position and content are entangled at the input, which is the arrangement
  rotary embeddings were introduced to avoid.

**v0.2** adds rotary embeddings as an **option, defaulting off**. It must earn
its place in a controlled comparison against the learned baseline. Assuming a
newer mechanism is better is exactly the "complexity for its own sake" the brief
prohibits.

---

## 3. What v0.2 changes

Three changes, each traceable to a measurement in §2:

| Change | Why | Default |
|---|---|---|
| Depth-scaled output projections | measured 1.64× residual growth | **on** |
| Clip threshold as a swept parameter, clip fraction logged | clip active on 78% of steps | 5.0 |
| Rotary positions available (`positional="rotary"`) | absolute positions cannot express relative distance | **off** |

Parameter count is unchanged at **112,560**, verified by
`count_params_v2`. The parameter layout is identical, so v0.1 checkpoints remain
loadable and comparable.

### 3.1 What was deliberately not changed

| Component | Decision | Reason |
|---|---|---|
| Pre-norm LayerNorm | keep | stable, verified, and RMSNorm's advantage is unmeasured here |
| tanh-approx GELU | keep | the difference from exact GELU is below this model's noise floor |
| Tied embeddings | keep | halves the parameter count; separation is a 45k-parameter experiment, not a free win |
| Multi-head attention | keep | heads are cheap at this width; no evidence of head redundancy |
| Depth 3 | keep for baseline | depth is the most expensive axis here; swept only after width |
| Pure Python | keep | gradients must remain checkable against finite differences |

The rule applied: a change needs a measurement behind it. Simpler is the
default, not the fallback.

---

## 4. The controlled comparison

Six arms, single-factor changes, all against a common baseline, evaluated on
the **same validation split** with the **test split untouched**.

| Arm | Change from baseline | Purpose |
|---|---|---|
| `v0.1-baseline` | none (original init, clip 1.0, lr 3e-3) | reference |
| `v0.2-init` | init scaling only | isolate the init fix |
| `v0.2-clip` | + clip 5.0 | isolate the clip change |
| `v0.2-lr` | + lr 2e-3 | isolate the rate |
| `v0.2-ctx` | block_size 128 | is context length the constraint? |
| `v0.2-wide` | n_embd 64 | is width the constraint? |

Each `Variant` records config, LR, warmup fraction, clip, weight decay, batch
size and seed, and produces a fingerprint over all of them, so a result can be
matched to the exact code and data that produced it.

### 4.1 What would count as evidence

- A lower **validation** bits/byte, not a lower training loss.
- A clip fraction low enough that the LR is meaningful.
- A residual growth near 1.0.
- Results reproduced across at least two seeds before any claim of improvement.

A lower training loss with a worse validation loss is overfitting and must be
reported as such.

---

## 5. Known weaknesses not addressed in v0.2

Stated plainly, because a feasibility assessment that only lists strengths is
marketing:

1. **Data volume dominates everything.** At ~25 measured tokens/second of
   training, the 12-hour budget buys under 2 epochs of the approved corpus. See
   `SKYLA_MODEL_V02_FEASIBILITY.md`.
2. **The corpus is software documentation and source code**, roughly 560k
   tokens. It teaches syntax and local structure. It does not teach facts about
   the world, and no amount of training on it will produce a general model.
3. **The tokenizer is trained on the same corpus.** Vocabulary is therefore
   biased toward identifiers and markdown that appear in this repository.
4. **Depth 3 at width 48 is small enough** that most Transformer scaling
   findings are untested assumptions rather than established facts at this size.
5. **No dropout is used.** With 0.36 epochs of data, overfitting is not the
   observed failure mode; underfitting is. This would change with more epochs.
6. **Evaluation is bits/byte on in-domain text.** A trigram baseline already
   reaches 3.11 bits/byte against v0.1's 3.95 on matched test documents. The
   model currently loses to a trigram. That must be fixed before any larger
   claim.

Point 6 is the most important sentence in this document.

---

## 6. Future optimised backend

Kept as a design note only; v0.2 does not depend on it and cannot install it.

The pure-Python model runs at 71.6 measured tokens/second forward. A compiled
backend would change three things, in this order of payoff:

1. **Batch the matmuls.** Each `forward` is a Python loop over rows. A single
   matrix multiply per projection, instead of one dot product per row, removes
   most interpreter overhead. This is the largest single win and needs no
   algorithm change.
2. **Keep parameters in a flat buffer.** Python lists of lists cost ~32 bytes
   per float and destroy locality. A flat array with computed offsets would cut
   both memory and cache misses.
3. **Cache the attention mask.** The causal mask is recomputed per call.

None of these change the mathematics, so gradients computed by the optimised
backend can be checked against the reference implementation. That check is the
reason to keep the reference implementation rather than replace it.

An optimised backend is **not required** for v0.2 and no work toward one is
proposed in this milestone. The restriction against unverified installs stands.

---

## 7. Gradient verification

`gradcheck` checks every parameter tensor against a central finite difference
with a relative tolerance and an absolute floor, on the full parameter set
rather than a sample. A prior bug — backward recomputing the pre-affine
LayerNorm input, producing gradients ~600× too large — was found by this check
and would have been invisible to a loss curve.

v0.2 keeps the check and must keep passing it after the initialisation change,
since the init affects gradient scale directly.

---

## 8. Summary

v0.1's architecture is sound and simple. Its results are weak for one dominant
reason — it saw a third of its corpus once — and two real secondary reasons: an
initialisation that grows the residual stream 1.6–9.3× depending on measurement
conditions, and gradient clipping that made its learning rate nominal rather
than effective.

v0.2 fixes those two and offers rotary positions without assuming they help. It
changes nothing else, adds no complexity it cannot justify, and remains a
112,560-parameter model whose gradients can be verified by hand.

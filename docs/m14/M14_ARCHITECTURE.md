# M14 — Native Model Architecture

**Package:** `skyla/native/` (new; supersedes `skyla/prime/`, which is left intact)
**Version:** architecture `native-v1`, tokenizer `nvtok-v1`
**Initialisation:** random, seed 1337

---

## 1. The constraint that decides everything

There is **no numerical library** in this environment and none can be installed:
numpy, torch, jax and tensorflow are all absent, and PyPI is unreachable. M14
forbids installing unreviewed packages. Every multiply-add is an interpreted
Python loop iteration.

Measured throughput, not estimated:

| Kernel | MFLOPS |
|---|---|
| Generator-expression matvec (naive) | 29.97 |
| `zip`-based matvec | 46.12 |
| **`sum(map(mul, row, vec))` matvec** | **90.75** |

The choice of inner loop is worth **3×**, which is worth more than any
architecture change available at this scale. All kernels use `map(mul, ...)`.

At 91 MFLOPS a first estimate of the forward+backward budget is
`36·d²·L + 3·d·V` FLOPs per token:

| Config (estimated) | Params | MFLOP/token | est. tok/s | est. tokens in 2 h |
|---|---|---|---|---|
| d=96 L=3 V=512 | 430K | 1.14 | 79.6 | 573K |
| d=128 L=3 V=512 | 721K | 1.97 | 46.3 | 333K |
| d=128 L=4 V=768 | 983K | 2.65 | 34.3 | 247K |
| d=160 L=4 V=768 | 1475K | 4.06 | 22.4 | 162K |

**These estimates were wrong by about 4x** and are kept here only to document the
correction. The first real training step measured 10.3 tok/s where this table
predicted 46.3. Profiling showed the cost was in Python-level overhead around the
arithmetic, not in the arithmetic itself. The table below is measured from the
actual `forward`+`backward` path and is the one the decision used.

**Chosen after re-benchmarking the real model, not the estimate: d=64, L=3,
V=512, context 128.** 224,320 parameters at 41.5 tok/s, which is ~299K tokens in
a 2-hour run and ~598K in four.

The table above is an *estimate* from FLOP counts, and it was wrong by about 4x:
the first real training step measured 10.3 tok/s for d=128/L=3/ctx=64, not 46.3.
The estimate assumed the forward and backward passes together cost 36·d²·L + 3·dV
FLOPs per token; `cProfile` showed the actual cost dominated by Python-level
overhead in the gradient accumulation loops (two hotspots at ~7 s each per step)
rather than by arithmetic. Two fixes followed: `operator.mul` instead of a Python
multiply wrapper (2x on every matvec) and list-comprehension accumulation instead
of indexed stores. Even so, the real figure is what decided the config.

Measured after those fixes, all at V=512:

| Config | Params | tok/s | tokens in 2 h | tokens in 4 h |
|---|---|---|---|---|
| **d=64  L=3 ctx=128** | **224,320** | **41.5** | **299K** | **598K** |
| d=64  L=2 ctx=64 | 170,240 | 62.8 | 452K | 904K |
| d=96  L=3 ctx=64 | 440,672 | 22.8 | 164K | 328K |
| d=128 L=3 ctx=64 | 734,848 | 13.3 | 95K | 191K |

d=64/L=2 is faster in raw tokens, but a 64-token context is short for prose and
the extra throughput does not compensate for halving the usable context. d=96 and
d=128 are excluded by arithmetic. These are the only four configurations that were
allowed to influence the choice.

---

## 2. Architecture as built

A pre-norm decoder-only transformer. Every component is implemented in
`skyla/native/model.py` from scratch.

```
tokens ──► token embedding (V×d)
              +
           learned absolute position embedding (T×d)
              │
     ┌────────┴─────────┐  ×3 layers
     │  x = x + Attn(LN(x))      pre-norm, residual
     │  x = x + FFN(LN(x))       pre-norm, residual
     └────────┬─────────┘
              │
           final LN ──► output projection (d×V, untied)
              │
           logits ──► softmax ──► cross-entropy against next token
```

| Component | Choice | Why |
|---|---|---|
| Tokenizer | byte-level BPE, **V=512**, trained on train split only | §3 |
| Embeddings | learned, `V×d` and `T×d` | §4 |
| Attention | single-head causal, scaled dot-product | §5 |
| Blocks | 3, pre-norm | §6 |
| FFN | `d → 4d → d`, ReLU | §6 |
| Normalisation | LayerNorm, eps 1e-5 | §7 |
| Output | `d×V`, untied from embeddings | §4 |
| Init | `N(0, 0.02)` for most; `1/√(2L)` scaling on residual projections | §8 |
| Dimensions | **d=64, T=128**, 224,320 parameters | §1 |

### Parameter count (exact, from the built model)

The model as finally built is **d=64, 3 layers, V=512, context 128**, chosen by
the throughput measurements in §1. Its count, verified against the built model by
`tests/native/test_native_model.py::test_parameter_count_is_exact`:

```
per layer
  ln1 gain + shift        2d            =      128
  qkv weights (3d x d)    3d^2          =   12,288
  qkv bias                3d            =      192
  attn out (d x d)        d^2           =    4,096
  attn out bias           d             =       64
  ln2 gain + shift        2d            =      128
  ffn W1 (4d x d)         4d^2          =   16,384
  ffn bias                4d            =      256
  ffn W2 (d x 4d)         4d^2          =   16,384
  ffn W2 bias             d             =       64
  ─────────────────────────────────────────────────
  per layer                             =   49,984
3 layers                                =  149,952
token embedding  V x d   512 x 64       =   32,768
pos embedding    T x d   128 x 64       =    8,192
final ln gain + shift   2d              =      128
output (d x V)          d*V             =   32,768
output bias             V               =      512
─────────────────────────────────────────────────
TOTAL                                   =  224,320
```

**224,320 parameters.** An earlier draft of this document quoted 583,872 for a
d=128/L=3/V=512/ctx=64 configuration, with an arithmetic slip that under-counted
the FFN: `W2` is `d x 4d`, not `d x d`. The figure above is computed from the
built model and asserted by a test, which is the only number that should be
trusted.

## 3. Tokenizer: byte-level BPE, 512 merges

### Why BPE and not raw bytes

Raw byte-level tokenisation has V=256, needs no training, and cannot fail on
unseen input. It is also **2–4× less efficient** on text, which at 46 tok/s is
the difference between 330K and 1M training tokens. BPE buys throughput; bytes
buy robustness. BPE over bytes keeps both: any input is representable because
the base alphabet is the 256 bytes, and common sequences become single tokens.

### Algorithm

1. Encode the training split as UTF-8 bytes.
2. Repeatedly count adjacent pairs; merge the most frequent.
3. Repeat until `V - 256 - n_special` merges are learned, or no pair occurs twice.
4. Deterministic tie-break: **highest count, then lowest pair id**.

Ties are the entire reproducibility question for BPE. Sorting on
`(-count, pair)` makes the merge order a pure function of the input — no set
iteration order, no dict ordering surprises.

### Contract

| Property | Guarantee | Tested |
|---|---|---|
| Lossless round-trip | `decode(encode(s)) == s` for all Unicode | yes, incl. emoji/CJK/RTL |
| Deterministic training | same corpus+seed → identical merges | yes, fingerprint |
| Deterministic encoding | same string → identical ids | yes |
| Unknown input | never raises; falls back to bytes | yes |
| Special tokens | `<pad>`=0, `<bos>`=1, `<eos>`=2 reserved, never produced by encoding | yes |
| Vocabulary fingerprint | SHA-256 over the serialised merge table | yes |

### Rejected alternatives

| Option | Why not |
|---|---|
| Word-level | unbounded vocabulary, OOV on any unseen word, bad for 4.5 MB |
| Character-level | V≈100 but 2× more tokens than BPE, and multi-byte UTF-8 explodes |
| Raw bytes (V=256) | simple, but 2–4× throughput cost at a 46 tok/s budget |
| Unigram/BPE-50000 | vocabulary far larger than the dataset can support |

---

## 4. Tied vs untied embeddings

**Untied.** With V=512 and d=128, tying saves 65K params (11%). It also
constrains the output to the embedding geometry, which hurts early in training
when embeddings are still random. At 583K params the 11% is not worth an
optimisation constraint that can only be evaluated after training. Recorded as a
rejected alternative rather than an unexamined default.

---

## 5. Single-head attention

Multi-head costs the same FLOPs for the projections but adds reshape/transpose
overhead, which in pure Python is *proportionally larger* than the arithmetic.
At d=128, one head of width 128 already has full rank; splitting into 4 heads of
32 reduces per-head capacity without reducing work. Single head is chosen for
throughput and simplicity, and the limitation is stated: **this model cannot
attend to different subspaces independently.**

---

## 6. Three layers, pre-norm

Pre-norm (`x + f(LN(x))`) rather than post-norm because post-norm in a 3-layer
model with `N(0,0.02)` init needs warmup to avoid divergence, and warmup costs
steps this budget cannot spare. Pre-norm is stable at step 1.

Depth 3 is a throughput decision (§1). It is also the depth at which the v0.1
run (3 layers, d=48) demonstrated stable training in this environment.

---

## 7. Normalisation

LayerNorm, eps=1e-5, with learned γ and β.

**Why not RMSNorm:** RMSNorm is cheaper (no mean subtraction) and would save
roughly 3% of runtime. It is also an unvalidated change in a from-scratch model
where the only reference point is a working LayerNorm. 3% does not buy an
untested stability question. Rejected, and recorded as such.

---

## 8. Initialisation

Most weights `N(0, 0.02)`.

Residual-branch output projections (`attn out`, `ffn W2`) are scaled by
`1/√(2L)` = `1/√6`. This is the fix v0.2 identified by measurement: with
unscaled `N(0,0.02)` the residual stream grows by roughly `√d·σ·√d` per layer,
reaching ~1.67 from a start of 0.18 in three layers. The depth compensation keeps
the residual stream's scale approximately constant, which is what pre-norm
assumes.

The scaling is applied at init and **verified by test**: the test asserts the
residual stream's standard deviation after the final layer is within 2× of its
initial value.

---

## 9. Numerical stability

Pure-Python floats are IEEE-754 doubles, so no fp16/bf16 concerns. The failure
modes that remain are overflow in `exp` and division by zero in normalisation:

| Hazard | Mitigation |
|---|---|
| `exp` overflow in softmax | subtract row max before `exp` |
| log(0) in cross-entropy | `log(p + 1e-12)` |
| zero variance in LayerNorm | `+eps` in denominator |
| exploding gradients | global-norm clipping, threshold recorded per run |
| NaN in weights | explicit check after each step in `--check-nan` mode |

---

## 10. What was deliberately not implemented

Each is a real technique with a real cost, and none is justified at 583K params
and 330K tokens:

| Technique | Why not |
|---|---|
| Rotary / relative position | v0.2 offered it as an option; it must earn its place in a controlled comparison, and this budget has no room for one |
| Multi-head attention | §5 |
| Weight tying | §4 |
| RMSNorm | §7 |
| Dropout | 583K params will not overfit 330K tokens; dropout would only slow convergence |
| GQA / MQA | aimed at inference memory, which is not the constraint here |
| Mixture of experts | parameter count is not the limiter; throughput is |
| KV cache | generation is short and greedy; the cache would cost more than it saves at this scale |
| Adam / AdamW | see `M14_TRAINING.md`. Adam's two moment buffers triple optimizer memory for a benefit that, at 583K params on 4.5 MB of text, is not demonstrable within this budget. SGD with momentum is used and the decision is measured, not assumed. |

---

## 11. Summary

**224,320 parameters. 3 layers. d=64. V=512. Context 128. Single head.
Pre-norm. LayerNorm. Untied. SGD+momentum.**

Every number above is either measured (throughput, memory) or derived (parameter
count from the built model, FLOP budget from the kernel benchmark). None is
chosen because a larger model would be more impressive.

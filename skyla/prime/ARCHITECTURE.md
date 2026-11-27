# SKYLA Prime — Model Architecture

**Status:** Stage 2 milestone, first model. Trained from random initialisation.
**Code:** `skyla/prime/{tokenizer,model,train,corpus,cli}.py`
**Tests:** `tests/prime/` (34 tests, all passing)
**Measured results:** `RESULTS.md` — read it before quoting any number here.

This document describes exactly what has been built, not what is planned. Every
number in it is measured on this machine unless it is explicitly labelled as a
projection. Where something is not yet proven, it says so.

---

## 1. What this is

A complete, from-scratch training stack for a small language model:

| Component | State | Notes |
|---|---|---|
| Byte-level BPE tokenizer | Built, trained, verified | 256-byte base vocabulary, no UNK token possible |
| Transformer architecture | Built, gradient-checked | Pre-norm decoder-only, 112,560 parameters |
| Backward pass | Hand-written, verified | Checked against finite differences on all 16 tensor kinds |
| AdamW optimiser | Built, reference-verified | Decoupled decay, biases/layernorms exempt |
| Training loop | Built, deterministic | Bit-identical rerun with the same seed |
| Evaluation | Built | nats/token, perplexity, bits-per-byte |
| Corpus + provenance | Built | MIT-licensed repository text only |
| Checkpointing | Built | JSON, with parameter fingerprint |
| CLI | Built | `corpus` → `tokenize` → `train` → `eval` → `sample` |

Everything is pure Python standard library. No numpy, no PyTorch, no external
inference service. `numpy` is not installed and cannot be installed here
(PyPI is unreachable), so the tensor operations are explicit loops. That is
slow, but it means the entire computation is auditable line by line, which is
worth something for a model we describe as our own.

What this is **not**: it is not a competitive language model, and no result here
should be presented as one. See `FEASIBILITY.md` for the arithmetic.

---

## 2. Tokenizer

Byte-level BPE, trained from scratch on the corpus.

- **Base vocabulary**: the 256 byte values. Because every possible input byte
  has an id, encoding can never produce an unknown token. This matters for a
  model that must read arbitrary source code, malformed text, or binary-ish
  output without silently degrading.
- **Merges**: learned greedily by frequency, ties broken lexicographically so
  training is deterministic.
- **Determinism**: retraining on identical input produces an identical
  fingerprint. Verified by test.
- **Losslessness**: `decode(encode(s)) == s` for arbitrary Unicode, including
  strings where a character is split across token boundaries.

Configuration used for the run: `vocab_size = 512` (256 merges), which gives
**1.89 characters/token** on this corpus.

### Encoder performance

The first implementation merged one pair per pass, rescanning the whole
sequence each time: O(n·m). Encoding a 50k-character document took **83 seconds**,
making tokenisation slower than model training. It was replaced with a
rank-ordered heap plus a doubly linked list, so only the neighbourhood of each
merge is revisited.

| | Before | After |
|---|---|---|
| 50k chars | 83.5 s | — |
| 200k chars | ~330 s (extrapolated) | **0.27 s** |

The fast encoder was verified to produce **byte-identical output** to the naive
reference algorithm on random samples. Speed is only acceptable because the
token stream is unchanged — BPE is defined by applying merges in ascending rank
order, and any behavioural drift would silently change the training data.

---

## 3. Architecture

Decoder-only transformer, pre-norm residual blocks, tied embeddings.

```
tokens ──► wte[token] + wpe[pos]
              │
              ├─► LayerNorm ─► MultiHeadAttention(4 heads) ─► + residual
              ├─► LayerNorm ─► Linear(4C) ─► GELU ─► Linear(C) ─► + residual
              ... × n_layer
              │
              ▼
          LayerNorm ─► logits = x @ wteᵀ   (weights tied)
```

| Hyperparameter | Value |
|---|---|
| `n_layer` | 3 |
| `n_head` | 4 |
| `n_embd` | 48 |
| `head_dim` | 12 |
| `block_size` | 64 |
| `vocab_size` | 512 |
| **Parameters** | **112,560** |

Design choices and why:

- **Pre-norm** rather than post-norm. Post-norm requires a learning-rate warmup
  to avoid divergence; pre-norm is stable from step one, which matters when a
  run is short enough that a failed warmup wastes a large fraction of it.
- **Tied embeddings** (input embedding and output projection share one matrix).
  At this parameter count, the embedding table is a large fraction of the model.
  Tying saves 512 × 48 = 24,576 parameters and acts as a useful regulariser on
  a small corpus.
- **Causal mask applied before softmax.** Attention scores are computed only
  against positions `s ≤ t`. Computing the full row and masking the
  probabilities afterwards is a common bug: the softmax denominator would still
  include future positions, so past logits would change when future tokens
  change. There is a test that fails if this ever regresses.
- **No dropout.** With a run this short, dropout mostly slows convergence
  without providing regularisation that the data volume could justify.

---

## 4. Correctness: the backward pass

The backward pass is hand-written. That makes it the highest-risk component in
the system, because **a wrong gradient does not crash — it just produces a model
that trains worse than it should.** Loss curves alone cannot detect it.

So the gradients are checked against central finite differences:

```
∂L/∂θ ≈ (L(θ + ε) − L(θ − ε)) / 2ε
```

Every parameter tensor is sampled — embeddings, all four layer-norm gains and
biases, every weight matrix, every bias. **84 checks** across **16 distinct
tensor kinds**, worst relative error **2.2 × 10⁻⁵**.

### A bug this caught

The first version was wrong, and a spot check would have missed it. It
reconstructed the pre-affine layernorm value as `(out − μ) · σ⁻¹`, using the
layer-norm *output* where it needed the layer-norm *input*. Because the affine
transform had already been applied, this was only correct when the gain was
exactly 1. The analytic gradients came out **~600× too large**.

An isolated unit test of the layer-norm backward passed — because it was handed
the correct value. Only checking the whole network end to end exposed it. Fixed
by having `layer_norm` return the pre-affine value explicitly and caching it.

This is the argument for broad gradient checking over spot checking, and there
is now a regression test for it.

---

## 5. Optimiser

AdamW with decoupled weight decay.

- **Bias correction is folded into the step size**, computed once as
  `lr · √(1−β₂ᵗ) / (1−β₁ᵗ)`.
- **Weight decay is not applied to biases or layernorm parameters.** Decaying a
  layernorm gain toward zero directly shrinks the model's expressive range for
  no regularisation benefit. The exclusion set is matched by exact name, not by
  suffix — an earlier suffix-based test silently decayed `bqkv`, `bfc`,
  `bproj` and `bout`. A test caught that too.
- **Gradient clipping** at global norm 1.0, with the pre-clip norm recorded so
  clipping can be observed rather than assumed.
- **Schedule**: linear warmup over the first 5% of steps, then cosine decay.

Verified against an independently written scalar reference implementation: the
two agree to **1 × 10⁻¹²** after five steps.

---

## 6. Determinism and reproducibility

Requirement 7 of the Prime directive is that training and evaluation are
reproducible and version-controlled. Concretely:

- The data order comes from a seeded `random.Random`, never the global `random`.
- No threads, no set iteration over unordered values, no wall-clock decisions in
  the training path.
- Float64 throughout.
- Checkpoints carry a **parameter fingerprint**: a SHA-256 over the config, the
  seed, and every weight rounded to 8 decimal places.
- The corpus manifest records file paths, sizes, per-file SHA-256, the corpus
  SHA-256, and the git commit.

A test asserts that two runs with the same seed produce the **same fingerprint
and the same final loss**. Anything nondeterministic breaks it immediately.

Rounding to 8 decimal places in the fingerprint is deliberate: hashing raw
reprs would make an accidental reordering flip the hash for no reason, while
`f"{v:.8f}"` still exposes any real divergence in the accumulated floats.

---

## 7. Data

Source: **this repository's own source and documentation.**

- **Licence**: MIT, Copyright (c) 2026 Muhammad Ashir. Authorised by
  construction — no third-party terms, no scraping, no licence ambiguity.
  Requirement 6 is satisfied without qualification.
- **Scale**: 220 files, 1,888,822 characters, 1,897,920 bytes → 999,334 tokens.
- **Exclusions**: `.git`, `node_modules`, `__pycache__`, virtualenvs, build
  output, lockfiles and binaries. Including vendored code would quietly import
  third-party text into a model described as trained on our own data. A test
  enforces the exclusion list.
- **Boundaries**: each file is wrapped in `<|file:path|>` / `<|endfile|>` markers
  so files do not run together and teach the model a spurious correlation across
  unrelated documents.

This is a **smoke-scale** corpus. It demonstrates that the pipeline is real and
reproducible. It cannot produce a capable model, and the loss numbers in
`FEASIBILITY.md` should be read with that firmly in mind.

---

## 8. Evaluation

Three metrics, because each alone is misleading:

| Metric | Meaning | Why it is reported |
|---|---|---|
| nats/token | Cross-entropy in natural log units | The quantity actually optimised |
| perplexity | `exp(nats/token)` | Conventional, comparable to literature |
| **bits/byte** | nats/token scaled by the raw UTF-8 byte count | **Tokenizer-independent** |

Bits-per-byte is the one worth quoting. Bits-per-token falls automatically when
the vocabulary grows, so quoting it alone would let a tokenizer change
masquerade as model progress. bits/byte is measured against the original bytes,
so it stays honest across vocabulary changes.

The validation split is a **contiguous tail** of the corpus, not a random
sample. A random split leaks near-duplicate passages across the boundary —
these documents repeat the same phrases constantly — which would flatter the
validation number.

---

## 9. Known limitations

Stated plainly, because the alternative is a claim we cannot support:

1. **The model is not useful, and is measurably worse than a bigram.** 3.2050
   bits/byte versus a train-fitted bigram's 2.9478 on document-separated
   held-out text (corrected by PRIME EVAL; an earlier `cmd_eval` bug inflated
   the separation -- see `RESULTS.md` and `PRIME_MODEL_EVALUATION.md` §9). 112,560
   parameters is roughly 1.5 million times smaller than a frontier model. It
   will not answer questions, reason, or write correct code. Its only function
   is to prove the pipeline works end to end — and it does prove that, which was
   the point.
2. **Pure-Python speed is the binding constraint.** Measured 40.7 tokens/second
   at the trained configuration. One epoch over this 1.9 MB corpus takes ~6.1
   hours; the model completed 0.36 epochs in 2h11m. Any serious scaling is
   blocked on hardware, not on code.
3. **The corpus is small and stylistically narrow** — security audit documents
   and Python source. A model trained on it will produce text in that register
   and little else.
4. **No inference optimisations.** No KV cache, no quantisation, no batching.
   Generation re-runs the full forward pass for every token.
5. **No evaluation beyond held-out loss.** There is no benchmark suite, so
   nothing here supports any claim of capability, let alone superiority.
6. **Single-machine, single-threaded.** No distributed training, no gradient
   accumulation across workers.

Items 1, 2 and 5 are the ones that matter. They are not scheduling details; they
are the difference between a pipeline and a product.

---

## 10. Path to a real model

Ordered by what actually unblocks progress, not by what sounds impressive:

1. **Fix evaluation first.** A benchmark harness that measures something other
   than loss — even a small, honest, task-specific one — has to exist before any
   scale-up, or there is no way to tell whether scaling helped.
2. **Vectorised compute.** Either a GPU with numpy/JAX/PyTorch, or substantially
   better CPU kernels. This requires infrastructure authorisation.
3. **A serious corpus**, with documented licensing for every source, and a
   deduplication pipeline. Data quality dominates at small scale.
4. **Scale the model** only once 1–3 exist. Scaling a pipeline that cannot
   measure its own output just produces a larger unmeasured artefact.

None of steps 2–4 may begin without explicit authorisation: the Prime directive
prohibits purchasing GPUs, provisioning cloud infrastructure, or incurring
training costs without it. This document does not request that authorisation; it
only records what the current environment can and cannot do.

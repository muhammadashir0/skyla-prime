# SKYLA MODEL v0.2 — Feasibility Assessment

**Budget assessed against:** 2 vCPU, ~3.9 GB RAM, no GPU, pure Python standard
library, no external packages.

**Rule applied throughout:** every number is labelled **MEASURED** (obtained by
running code on this machine) or **ESTIMATED** (derived by formula from a named
measurement). No figure is presented as one when it is the other.

Implementation: `skyla/prime/feasibility.py`. Tests:
`tests/prime/test_feasibility.py` (20 tests).

---

## 1. Machine, measured

```
implementation    CPython
python_version    3.11.2
cpu_count         2
architecture      x86_64
has_numpy         False
has_torch         False
```

**MEASURED.** Read from the OS at run time, not assumed. The absence of numpy
and torch is what makes this a pure-Python feasibility question rather than a
"why not use PyTorch" question.

---

## 2. Throughput, measured

Method: real model, real parameter shapes, 64-token sequence, 1 warm-up
discarded, median of 3 (forward) or 2 (training) runs after `gc.collect()`.

| Operation | Throughput | Per token |
|---|---|---|
| Forward pass | **71.6 tok/s** | 13.97 ms |
| Training step (fwd + bwd) | **25.4 tok/s** | 39.37 ms |

**MEASURED.** A training step costs 2.82× a forward pass at this size, consistent
with backward being roughly twice forward.

**Cross-check against Milestone 2:** PRIME EVAL measured ~21 tok/s effective
scoring for full-window evaluation, in the same range despite a different code
path. Two independent measurements agreeing within 20% is the basis for treating
25 tok/s as representative rather than a lucky run.

---

## 3. Memory, measured and estimated

| Component | Value | Kind |
|---|---|---|
| Peak RSS, whole process incl. corpus in memory | **38.7 MB** | MEASURED |
| Parameters (112,560 × ~32 bytes) | 3.6 MB | ESTIMATED |
| Gradients | 3.6 MB | ESTIMATED |
| AdamW moments (2× parameters) | 7.2 MB | ESTIMATED |
| Activations, block 64 × 3 layers × 12 floats | 0.07 MB | ESTIMATED |
| **Total model state** | **14.5 MB** | ESTIMATED |

The estimates assume 32 bytes per float — a Python float object plus list slot
overhead. The measured peak RSS of 38.7 MB includes the interpreter, the
tokenizer, and the corpus text, so it is an upper bound on model state rather
than a contradiction of the 14.5 MB figure.

**Memory is not the constraint.** 14.5 MB against a 3 GB budget is 0.5%. A model
200× larger would still fit.

---

## 4. The actual constraint: tokens, not bytes

One epoch over the approved corpus, **ESTIMATED** by linear extrapolation from
the measured 39.37 ms/token:

| Corpus size | 1 epoch | 20 epochs (Chinchilla) |
|---|---|---|
| 560k tokens (v0.1) | 6.1 h | 122 h |
| 640k tokens (v0.2, estimated) | 7.0 h | 140 h |

The linear model is a mild **under**-estimate for longer contexts, because
attention cost grows with sequence length; at block 64 the effect is small but
it is not zero.

### 4.1 What a 12-hour budget buys

**ESTIMATED:** ~1.9 epochs, ~1.2M tokens seen, or **~10.6 tokens per
parameter**.

Chinchilla's compute-optimal ratio is 20 tokens per parameter. This hardware
reaches approximately **half** of that, and reaching parity would take roughly
24 hours of continuous CPU.

### 4.2 Why this is stated as a limitation rather than worked around

The obvious workarounds are all excluded:

| Workaround | Status |
|---|---|
| More data, fewer epochs per pass | does not help; the ratio is per-token-seen |
| Larger model | makes it worse — tokens/param falls |
| GPU | not authorised, not available |
| Compiled backend | would need a framework; unverified installs prohibited |
| Longer run | the brief forbids unbounded runs |

What remains is an honest small run with the achieved ratio reported. That is
the recommendation.

---

## 5. Verdict

Policy thresholds, stated as policy rather than derived:

| One epoch | Decision |
|---|---|
| ≤ 1 h | feasible |
| 1–12 h | feasible with monitoring |
| > 12 h | not feasible in pure Python |

At 6.1–7.0 estimated hours, the approved corpus is **feasible with
monitoring**. `long_run_allowed = True`, meaning runs are permitted provided
each one is bounded and its duration predicted in advance.

Any configuration whose estimated epoch time exceeds 12 hours returns
`long_run_allowed = False` and must be refused, not merely discouraged.

---

## 6. What is feasible, concretely

| Task | Cost | Kind |
|---|---|---|
| Screening: 6 arms × 60 steps | ~10 min | ESTIMATED |
| One arm at 500 steps | ~4 min | ESTIMATED |
| Full validation pass (100k tokens) | ~25 min | MEASURED (observed) |
| Corpus rebuild + fingerprint | < 2 s | MEASURED |
| Full test suite (933 tests) | 123 s | MEASURED |
| One epoch at 560k tokens | 6.1 h | ESTIMATED |

Validated by the fact that the 500-step v0.1 run took 2,100 s (**MEASURED**,
35 min) at 39.6 ms/token — which agrees closely with the 39.37 ms/token measured
here for one step. Measuring the same quantity on the same machine through two
different code paths and getting the same answer is what makes the epoch
estimates trustworthy.

---

## 7. What is not feasible and will not be attempted

| Not attempted | Reason |
|---|---|
| Pretraining at scale | days of CPU for a model still worse than a trigram |
| Any GPU expenditure | not authorised |
| Installing numpy/torch | unverified installs prohibited |
| Unbounded or open-ended training | prohibited by the brief |
| A run whose memory could approach 3 GB | not needed: 200× headroom |
| Multi-seed sweeps across all 6 arms | ~2h per seed; budgeted for the top 2 only |

---

## 8. An honest comparison to a compiled framework

**ESTIMATED, and flagged as the weakest estimate in this document:** a compiled
float32 implementation on the same 2 CPUs would plausibly reach 50,000–200,000
tokens/second for a model this small — three to four orders of magnitude faster
than 25 tok/s.

That range is wide on purpose. It rests on no measurement here, only on the
general ratio between interpreter-loop Python and vectorised kernels. It is
included because the gap is the single fact that determines every downstream
choice: at 25 tok/s the constraint is data volume, and with a compiled backend
it would become model size. Nothing in this milestone depends on the estimate
being accurate.

---

## 9. Summary

The environment can train a 112k-parameter model for a couple of epochs over a
million tokens. That is enough for a controlled comparison of training
configurations and an honest small model. It is not enough for a model that
competes with a trigram, and no amount of scheduling changes that.

**Measured:** 71.6 tok/s forward, 25.4 tok/s training, 38.7 MB peak RSS.
**Estimated:** 6.1–7.0 hours per epoch, ~1.9 epochs in budget, ~10.6 tokens per
parameter.
**Binding constraint:** tokens per second, not memory and not model size.

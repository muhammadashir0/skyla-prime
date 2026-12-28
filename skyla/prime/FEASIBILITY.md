# SKYLA Prime — Compute Feasibility

**Verdict up front:** a small, honestly-measured, from-scratch model is
achievable in this environment. A competitive foundation model is not. The gap
is roughly six orders of magnitude in compute, and no amount of engineering
closes it. Everything below is measured on this machine.

---

## 1. The environment, measured

| Resource | Value | How measured |
|---|---|---|
| CPU cores | 2 vCPU | `nproc` |
| RAM | 3 GB | `free -h` |
| GPU | **none** | no `/dev/nvidia*`, no `/dev/kfd` |
| SIMD | AVX-512 present | `/proc/cpuinfo` |
| numpy / torch / jax / tensorflow | **absent** | import attempt |
| PyPI reachable | **no** | `pip install numpy` → `Errno 101 Network is unreachable`; TCP 443 to pypi.org blocked |
| Python | 3.11 | `/tmp/env4` |
| Kernel / init | 6.1.158, systemd, KVM guest | — |

The consequence is unavoidable: **the model must be pure-Python standard
library.** There is no numerical library, and none can be installed. No amount
of clever code changes that; every multiply-add is an interpreted loop iteration.

Baseline measurement: a naive 64×64 matrix multiply runs at **28.98 MFLOPS**.
For context, a single modern GPU core does more than that per microsecond.

---

## 2. What was actually achieved

Measured, not projected:

| Quantity | Value |
|---|---|
| Parameters | 112,560 |
| Architecture | 3 layers, 4 heads, `n_embd` 48, block 64, vocab 512 |
| Training throughput | **40.7 tokens/second** (measured over a full 2,500-step run) |
| Steps per hour | ~1,150 (2.6–3.1 s/step) |
| One epoch over this corpus | **~6.1 hours** |
| Epochs completed in 2h11m | 0.36 |
| Corpus | 1,888,822 chars → 999,334 tokens (1.89 chars/token) |
| Corpus licence | MIT, this repository |
| Tokeniser encode speed | 743k chars/s (after optimisation) |
| Gradient check | 84 checks, 16 tensor kinds, worst rel. error 2.2 × 10⁻⁵ |

Throughput scales badly with width, as expected for interpreted loops:

| Config | Parameters | s/step | tok/s |
|---|---|---|---|
| C=32, L=2 | 39,808 | 1.00 | 128 |
| **C=48, L=3** | **112,560** | **2.6** | **49** |
| C=64, L=2 | 128,768 | 2.96 | 43 |
| C=64, L=4 | 228,736 | 5.40 | 24 |

### What a full pass costs

The corpus holds 999,334 tokens. At the measured 40.7 tokens/second, one epoch
over the *training split* (899,400 tokens) is:

```
899,400 / 40.7 ≈ 22,100 seconds ≈ 6.1 hours
```

So a **single epoch** over a 1.9 MB corpus costs the better part of a working
day. Every serious language model is trained for many epochs' worth of billions
of tokens. The measured run confirmed this: 2h11m bought 0.36 of one epoch, and
the resulting model still loses to a bigram (`RESULTS.md`).

---

## 3. The gap, in two ways

### Approach A: what it would take to train a GPT-2-small-class model here

GPT-2 small is 124M parameters, trained on ~40 GB of text (~10B tokens) — about
**3 × 10¹⁸ FLOPs** by the standard 6ND estimate.

At 29 MFLOPS sustained:

```
3 × 10¹⁸ / 2.9 × 10⁷ ≈ 1.0 × 10¹¹ seconds ≈ 3,270 years
```

And that assumes 29 MFLOPS holds at scale, which it will not — memory bandwidth
becomes the limit long before then.

### Approach B: ratio to actual hardware

A single modern GPU sustains roughly 10¹⁴ effective FLOP/s on this workload
(with overhead, far below peak). This machine sustains 2.9 × 10⁷.

**Gap: ~3.5 million×.** This is not a code-quality problem. It is the wrong
category of machine.

### Why "just optimise the Python" does not close it

Realistic optimisations for pure-Python numerics:

| Technique | Realistic speedup |
|---|---|
| Cache blocking, loop reordering | 1.5–2× |
| Avoid attribute lookups, hoist locals | 1.2–1.5× |
| `array` module / `memoryview` for storage | 1.3–2× |
| Possible `ctypes` call into an existing BLAS | 10–50× *if* a BLAS exists |

Even the optimistic compound case lands around **50×**, taking the gap from 3.5
million× to 70,000×. A 3,270-year job becomes a 65-year job. Not a different
outcome.

There is a real possibility worth noting: the system may have a BLAS library
available that `ctypes` could reach without a package install. That would be
worth investigating, and it is the single largest available win. It was **not**
attempted here, because it is a change to the compute substrate rather than the
model, and the milestone asked for a small original model first.

---

## 4. What is genuinely achievable in this environment

Listed in order of what it would actually contribute:

1. **Architecture research at small scale.** Attention variants, normalisation
   placement, tokeniser design — all testable at 100k parameters on small,
   synthetic, well-understood tasks where the correct answer is known. This is
   where a small lab can do real work.
2. **A real evaluation harness.** The most valuable missing piece. A model
   without measurement cannot be improved deliberately.
3. **Pipeline completeness.** Data cleaning, deduplication, checkpointing,
   resumption, reproducible runs. All of this is CPU-cheap and carries over
   unchanged to a scaled system.
4. **Specialist models on narrow tasks.** A 100k-parameter model can learn
   something genuinely useful about a narrow, structured domain — classification,
   formatting, template filling — where the output space is small.
5. **Inference runtime work.** KV caching, quantisation, batching. Cheap to
   develop and directly reusable.

What is **not** achievable here:

- Instruction following, reasoning, or open-ended dialogue.
- Anything that would be called a foundation model.
- Any benchmark comparison against existing systems.

---

## 5. Cost model for scale-up (not authorised)

Recorded for planning only. **No purchase, provisioning, or spend is authorised**
by the Prime directive without explicit approval, and nothing here constitutes a
request.

| Stage | Hardware | Indicative cost | What it buys |
|---|---|---|---|
| Small-scale research | 1× 24 GB GPU, rented | ~$1–3/hour | Train 100M-param models in hours; real experiments |
| Serious pretraining | 8× 80 GB GPU node | ~$20–30/hour | 1–7B parameters on 100B+ tokens |
| Frontier attempt | 100s of GPUs, months | $10M+ | Not a rational target |

The honest read: **stage 1 is affordable and would transform what this project
can do.** Stages 2–3 are not justified until an evaluation harness exists that
can prove whether the spend worked.

---

## 6. The position this leaves us in

The Prime directive's final principle is that SKYLA builds its own intelligence
rather than borrowing it permanently. This milestone establishes the part that
does not depend on hardware:

- The tokenizer is ours, trained from scratch, and verified lossless.
- The architecture is ours, and its gradients are verified correct.
- The optimiser is ours, and verified against a reference.
- The training loop is ours, and reproducible bit-for-bit.
- The data is ours, under a licence we hold.
- The evaluation is ours, and honest about what it measures.

What is not established, and cannot be in this environment, is a model with
capability. Saying otherwise would be exactly the kind of unmeasured claim the
directive forbids.

**Recommended next milestone**, requiring no hardware authorisation: build the
evaluation harness. It is the cheapest step that makes every later step
measurable.

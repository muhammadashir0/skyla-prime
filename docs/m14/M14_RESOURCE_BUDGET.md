# M14 — Hardware-Aware Resource Budget

Required by §5: calculate parameter memory, optimizer-state memory, activation
memory, peak training memory, inference memory and training time **before**
training, and confirm the run cannot destabilise the environment.

All figures for the chosen configuration: d=64, L=3, V=512, context 128, batch 8,
224,320 parameters.

---

## 1. Environment

| Resource | Value | Source |
|---|---|---|
| CPU cores | 2 | `nproc` |
| RAM total | 3939 MB | `free -m` |
| RAM available | 3331 MB | `free -m` |
| GPU | none | no `/dev/nvidia*`, `/dev/kfd` |
| Swap pressure | none observed | `free -m` |
| Numeric library | **none** | numpy/torch/jax/tensorflow all absent |

## 2. Parameter memory

A Python float is 24 bytes plus an 8-byte list slot = **~32 bytes per element** in
the worst case, not 8. This is why raw FLOP estimates understated cost.

| Item | Floats | Payload | Python overhead |
|---|---|---|---|
| Parameters | 224,320 | 1.79 MB | ~8.1 MB |
| Gradients (same shape) | 224,320 | 1.79 MB | ~8.1 MB |
| Momentum buffer (same shape) | 224,320 | 1.79 MB | ~8.1 MB |
| **Weights total** | | **5.4 MB** | **~24.3 MB** |

No Adam moments, because the optimizer is SGD+momentum. Adam would add two more
full-size buffers (~16 MB), which is affordable but unnecessary — see
`M14_TRAINING.md` §1.

## 3. Activation memory

Per sequence, per layer, the backward pass keeps: the pre-LN input, LN cache,
qkv, q, k, v, attention weights, attention output, post-attention residual, LN2
cache, FFN pre-activation, ReLU output — roughly 10 tensors of `T·d`.

| Item | Floats | Bytes |
|---|---|---|
| Activations, one batch (B=8, L=3, T=128, 10 tensors/layer) | 1,966,080 | ~70.8 MB |
| Logits + softmax cache (B·T·V = 8·128·512) | 524,288 | ~18.9 MB |
| **Activations total** | | **~90 MB** |

## 4. Peak training memory

| Component | Estimate |
|---|---|
| Interpreter + imports | ~40 MB |
| Weights, gradients, momentum | ~27 MB |
| Activations + logits | ~90 MB |
| Tokenised corpus (2.14M ints) | ~80 MB |
| **Peak** | **~240 MB** |

Measured during the smoke run: **~310 MB RSS**, consistent with the estimate once
the tokenizer and document text are resident.

**Headroom: ~3000 MB, i.e. roughly 12x.** The run cannot approach the RAM limit.
This is the one part of the plan with comfortable margin; the binding constraint
is wall clock, not memory.

## 5. Inference memory

| Component | Estimate |
|---|---|
| Interpreter | ~40 MB |
| Parameters | ~8 MB |
| Activations for one sequence (L=3, T≤128) | ~2 MB |
| **Peak** | **~50 MB** |

Generation is one sequence at a time, so inference is two orders of magnitude
below training. There is no KV cache: with 128 tokens and a 3-layer model the cache
would save recomputation worth less than the code needed to maintain it.

## 6. Training time

Measured forward+backward throughput: **41.5 tokens/s** at d=64/L=3/ctx=128.

| Budget | Tokens | Percent of the 2.14M-token train split |
|---|---|---|
| 1 hour | 149K | 7.0% |
| 4 hours | 598K | 27.9% |
| 5 hours (cap) | 747K | 34.9% |

The pre-registered plan is **600 steps × 1,024 tokens = 614,400 tokens ≈ 4.1
hours**, i.e. about 28% of one epoch over the train split.

**Stated plainly: the model will see less than a third of the training data once.**
This is not a deliberate under-training — it is the maximum that fits in a bounded
CPU budget. The consequence is that the model cannot be expected to fit the corpus
well, and the report does not claim otherwise.

## 7. Destabilisation check

| Risk | Assessment |
|---|---|
| RAM exhaustion | ~240–310 MB peak against 3331 MB available. No risk. |
| CPU starvation of other processes | 2 cores; training is single-threaded, leaving one core free. |
| Disk | Checkpoint ~12 MB JSON; tokenizer ~2 KB. Negligible. |
| Thermal / swap | No swap activity observed in the smoke run. |

## 8. Stop conditions tied to resources

Training aborts on any of: non-finite loss; gradient norm > 1e3 for 5 consecutive
steps; wall clock > 5 h; RSS > 2.5 GB. A partial run is reported, not extended.

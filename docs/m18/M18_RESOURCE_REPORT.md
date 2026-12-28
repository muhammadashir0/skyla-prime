# M18 Resource Report

Everything M18 consumed, measured rather than estimated.

---

## 1. Machine

| Resource | Value | How measured |
|---|---|---|
| CPU | Intel Xeon @ 2.60 GHz, **2 vCPU** | `/proc/cpuinfo` |
| RAM | **3,939.9 MB** | `/proc/meminfo` |
| GPU | **none** | no device present |
| Kernel | 6.1.158+ | `uname -r` |
| Compiler | gcc 12.2 with OpenMP | `gcc --version` |
| Python | 3.11.2 at `/tmp/env4/bin/python` | `python -V` |
| numpy | **absent** | not installable — no PyPI egress |
| torch | **absent** | same |
| Disk (repo) | shallow clone, 1 graft | `.git/shallow` |

The absence of numpy/torch is not incidental: every numerical routine in this project —
forward and backward passes, the optimizer, the tokenizer, Bradley–Terry fitting — is
implemented against the Python standard library. That is why 3,950 tokens/s is a
meaningful number here and why it must not be compared to GPU throughput.

---

## 2. Compute consumed

| Activity | Wall time | Notes |
|---|---|---|
| Full test suite, preflight | **2,921.6 s** (48.7 min) | 2,082 passed, 86 skipped, 0 failed |
| Full test suite, at close | **1,165.3 s** (19.4 min) | 2,107 passed (2,082 + 25 new), 86 skipped, 0 failed |
| Test collection | 21.1 s | 2,168 tests collected |
| L4 re-scoring | 1.1 s | uses the stored checkpoint |
| Decomposition measurement | 735.9 s | 4 populations × fixed sampling |
| Verification re-measurement | 1,559.2 s | independent second measurement |
| Volume study A+B | ~12,900 s (3.6 h) | 8 runs, 8 checkpoints |
| Exposure sweep C | 10,016 s (2.8 h) | 4 runs at fixed corpus |
| **Total** | **~9.5 h wall** | 2 vCPU |

### Throughput

| Measure | Value |
|---|---|
| Training throughput | **3,950–4,270 tokens/s** |
| Peak RSS during training | **140.85 MB** (flat across all runs) |
| Tokens per second per vCPU | ~2,000 |
| Epoch over 3.38 MB | ~9 min |

Peak RSS being flat at 140.85 MB across corpus sizes from 0.48 to 3.38 MB is a useful
sanity check: memory is dominated by the model and activation buffers, not the corpus.
The corpus would have to grow by orders of magnitude before holding it in memory
became an issue.

---

## 3. Storage

| Item | Size |
|---|---|
| Repository (shallow clone) | ~100 MB with `.git` |
| M17 recovery bundle | ~104 MB |
| M16 recovery bundle | present, verified |
| M14 / M14.1 bundles | present, verified |
| M18 checkpoints (12 × `final.json`) | small — 224 k params ≈ 1.8 MB each at fp32 text |
| M18 curves (12 × `curve.jsonl`) | a few KB each |

All checkpoints are retained. No prior artifact was deleted.

---

## 4. Cost

| Item | Cost |
|---|---|
| Compute | **$0** — sandbox, no rental |
| Data | **$0** — public domain / first-party |
| Software | **$0** — standard library only |
| **Total** | **$0** |

---

## 5. What this hardware cannot do

Stated so the constraint is explicit rather than implied:

| Cannot | Consequence |
|---|---|
| Train anything above ~1 GB of corpus in reasonable time | 1 GB = 44 h per epoch |
| Use bf16/fp16 tensor cores | no GPU, no vectorised kernels |
| Run a 100 M-parameter model | 141 MB is for 224 k; a 100 M model needs ~4 GB |
| Parallelise across devices | 2 vCPU |
| Run a scaling study beyond ~10 M params | memory |

The M18 study lives inside these limits rather than pretending they are not there.

---

## 6. Reproducibility of the environment

| Property | Value |
|---|---|
| Environment fingerprint | `18224d78…4657ce` |
| Frozen since | M16 |
| Package changes during M18 | **none** |
| System configuration changes | **none** |
| Firewall / security policy changes | **none** |
| Reboots | **none** |

No guardrail was relaxed to complete this milestone.

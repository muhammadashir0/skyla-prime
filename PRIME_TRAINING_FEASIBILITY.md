# PRIME TRAINING FEASIBILITY

**Milestone 4.** What this environment can and cannot do, measured.
Every figure is labelled **MEASURED** or **ESTIMATED**; none is presented as one
when it is the other.

---

## 1. Environment, measured

```
implementation    CPython 3.11.2
cpus              2
architecture      x86_64
numpy available   False
torch available   False
```

Read at run time by `skyla/prime/feasibility.py::machine_facts`.

---

## 2. Throughput, measured

| Operation | Throughput | Per token |
|---|---|---|
| Forward pass, 64 tokens | 71.6 tok/s | 13.97 ms |
| Training step (fwd+bwd) | 25.4 tok/s | 39.37 ms |
| Full 60-step trace with diagnostics | — | ~5 min |
| Canonical evaluation, 60,389 tokens | — | ~9 min |
| Canonical evaluation, 30,194 tokens | — | ~4 min |

**MEASURED** on this machine during this milestone. The forward and training
figures are from `skyla/prime/feasibility.py`; the evaluation timings are
wall-clock from `experiments/canonical_eval.py`.

---

## 3. Memory, measured

| Quantity | Value | Kind |
|---|---|---|
| Peak RSS, training run with full diagnostics | **38.7 MB** | MEASURED |
| Peak RSS, corpus + tokenizer held in memory | ~45 MB | MEASURED (`VmRSS` during sweep) |
| Model state (params + grads + AdamW moments) | 14.5 MB | ESTIMATED |
| Available RAM | ~3,000 MB | — |

Memory utilisation is under 2% of the budget. **Memory is not a constraint**, and
no configuration in this milestone came close to it.

---

## 4. The real constraint: tokens per second

| Workload | Cost | Kind |
|---|---|---|
| One epoch, 546k training tokens | 6.0 h | ESTIMATED from 39.37 ms/token |
| 60-step screening arm | ~5–11 min | MEASURED |
| Six-arm screening | 42 min | MEASURED |
| Stability sweep, 6 arms | ~45 min | MEASURED |
| Multi-seed, 3 arms × 3 seeds | ~20 min | MEASURED |
| Full test suite (1,020 tests) | 88 s | MEASURED |

At 25.4 tok/s, a 12-hour budget buys ~1.9 epochs and ~10 tokens per parameter.
Chinchilla's 20 tokens/parameter is out of reach by roughly 2×, and reaching it
would take ~24 hours of continuous CPU.

**Consequence for this milestone:** experiments must be short. Every experiment
reported here used 60–80 steps (0.09–0.12 epochs), which is enough to detect
gross breakage and not enough to rank two working configurations. That
limitation is stated in each result rather than papered over.

---

## 5. What was spent

| Activity | Wall clock |
|---|---|
| Residual trace, 60 steps × 6 checkpoints | 5.0 min |
| Fixed-point test, 2 × 60 steps | 7.7 min |
| Canonical evaluation, both regions | 11.2 min |
| Stability sweep, 6 configurations | ~45 min |
| Multi-seed, 9 runs | ~20 min |
| Test suite, 3 runs | 4.5 min |
| **Total compute for Milestone 4** | **~1.6 h** |

All runs were bounded in advance. No run exceeded 15 minutes, no process was
left unattended, and peak memory stayed under 50 MB.

---

## 6. What is not feasible and was not attempted

| Not attempted | Reason |
|---|---|
| Multi-epoch training (6+ h per epoch) | exceeds a bounded experiment budget |
| Model scaling beyond 200k parameters | tested at 1.7×: worse, and 65% slower |
| Context beyond 128 | tested: worse, and 2× cost |
| GPU or compiled backend | not authorised; unverified installs prohibited |
| Paid compute | not authorised |
| Installing numpy/torch | prohibited without verification |
| Parallel experiment execution | 2 CPUs; concurrent runs would distort the timings that are part of the results |

---

## 7. Estimation honesty

**ESTIMATED, and the weakest figure in this document:** a compiled float32
implementation on the same 2 CPUs would plausibly reach 50,000–200,000
tokens/second for a model this size — three to four orders of magnitude faster
than 25.4 tok/s.

That range rests on no measurement here. It is included only because the gap is
what determines every downstream choice: at 25 tok/s the constraint is data
volume; with a compiled backend it would be model size. Nothing in this
milestone depends on the estimate.

---

## 8. Summary

The environment trains a 112k-parameter model for a couple of epochs over
~550k tokens, at ~38 MB peak RSS. That is sufficient for controlled diagnostics
and short comparative runs. It is not sufficient for a model that beats a
trigram, and no scheduling change makes it so.

**MEASURED:** 71.6 tok/s forward, 25.4 tok/s training, 38.7 MB peak RSS,
~1.6 h total compute for this milestone.
**ESTIMATED:** 6.0 h per epoch, ~1.9 epochs in a 12-hour budget.
**Binding constraint:** tokens per second. Memory has 200× headroom.

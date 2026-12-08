# M14 — Training, Validation, and the Optimizer Decision

---

## 1. Why SGD with momentum, not Adam

Adam is the default for transformers, so using something else requires an argument
rather than a precedent.

**The argument for Adam** is that it adapts per-parameter step sizes, which matters
when gradients have wildly different scales — which is the normal case in a
transformer, where embedding rows and LayerNorm gains see very different gradient
magnitudes. Adam also tolerates a poorly chosen learning rate far better, and the
standard transformer recipe (AdamW, β=(0.9, 0.999), eps=1e-8, lr~3e-4 with warmup)
is well tested.

**The argument against Adam here** is specific to this environment:

| Cost | SGD+momentum | Adam |
|---|---|---|
| Extra optimizer state | 1× parameters | 2× parameters |
| Extra memory | ~8 MB | ~16 MB |
| Extra float ops per parameter per step | 2 | ~6 (two moments, two bias corrections, one update) |
| Extra wall clock at 41.5 tok/s | 0 | estimated +8–12% |

At 224K parameters the memory difference is irrelevant and the arithmetic
difference is small. So the memory argument is weak and I will not lean on it.

**The honest position:** Adam would probably train faster per step, and this run
had no spare wall clock. Choosing SGD was not obviously right, and the decision
cost the run some convergence speed. It was made for three reasons that I can
defend:

1. **Verifiability.** SGD+momentum is three lines with a closed-form reference and
   no bias correction. `tests/native/test_native_train.py` compares it step by step
   against an independently written scalar implementation. An Adam implementation
   would need the same treatment, and its bias correction is a classic place for a
   silent error that still trains acceptably.
2. **Sensitivity to LR.** With SGD the learning rate matters a lot, and the loss
   curve's response to it is diagnostic. With Adam, a wrong LR is masked.
3. **Scope.** The question M14 asks is "does a from-scratch transformer learn
   *anything* measurable over a bigram". That question is answerable with a
   simpler optimizer.

**Recorded as a limitation, not a virtue.** If the model underfits, part of the
cause is this choice, and the report says so rather than blaming the data.

## 2. Hyperparameters

| Parameter | Value | Why |
|---|---|---|
| Optimizer | SGD + momentum, μ=0.9 | §1 |
| Nesterov | off | extra multiply, unmeasurable benefit at this scale |
| Weight decay | 0 | 224K params cannot overfit 600K tokens in 600 steps |
| Peak LR | 0.05 | chosen from a 20-step probe at 0.05; loss fell monotonically |
| Warmup | 100 steps | ~17% of the run; guards the first momentum updates |
| Schedule | cosine to 10% of peak | settles late instead of oscillating |
| Gradient clipping | global norm 1.0 | observed norms are 0.5–1.2, so clipping is rare but protects against a single bad batch |
| Batch | 8 × 128 = 1,024 tokens | memory is not the constraint; larger batches mean fewer optimizer steps for the same tokens |
| Steps | 600 | 614,400 tokens ≈ 28% of one epoch |

The gradient-norm log confirms clipping is doing almost nothing: norms sit between
0.48 and 1.21 across the run. That is worth stating because "gradient clipping"
appears in many configs as a ritual; here it is present, measured, and mostly
inactive.

## 3. What was validated before the real run

| Check | Result |
|---|---|
| Finite-difference gradient check, every parameter tensor | **35/35 pass** |
| LayerNorm backward, unit-level numeric check | pass |
| Single-token gradient scatter (exact-zero test) | pass |
| Causal masking (exact test, not numeric) | pass |
| Optimizer vs scalar reference, with and without Nesterov | pass |
| LR schedule shape and monotonicity | pass |
| Determinism: two runs bit-identical | pass |
| Batch generator reproducibility and shift correctness | pass |
| **Overfit a single 16-token sequence** | **loss 2.0+ → < 0.2 in 120 steps** |
| Checkpoint round-trip, bit-exact | pass |
| Checkpoint corruption detection | pass |
| Full pipeline smoke run, 20 steps | loss 6.25 → 5.79, 22.5 s/step |

The two that matter most are the gradient check and the overfit test. The first
proves the analytic gradients are right; the second proves the update loop actually
descends. A model can pass either alone and still be broken.

## 4. Two defects the checks caught

Recorded because they show what the checks were for, and because a report that
claims validation without saying what it found is not evidence.

**Missing FFN output gradients.** The first gradient run failed on `W2` and `b2`
with analytic gradient exactly zero and numeric gradient non-zero. The backward
pass computed `dact = W2ᵀ dx` and then never accumulated `dW2 = dx ⊗ act` or
`db2 = Σ dx`. The model would still have trained — the FFN output projection would
have stayed at its initialisation, and loss would have fallen because the rest of
the network was learning. Nothing but the gradient check would have caught this.

**A finite-difference test that was itself wrong.** After the fix, nine parameters
still failed at `eps=1e-5`. The analytic gradients were exact: re-measuring at
`eps=1e-6` agreed to 1e-10. The cause is that ReLU is piecewise linear, and the
random initialisation puts the smallest pre-activation at 9.9e-6 — the same order
as the perturbation. A central difference across a kink blends two slopes. The
fix was in the test: read the kink positions out of the forward cache and shrink
the step until the interval clears every kink by 10×. This is documented in the
test's docstring so nobody "fixes" it back.

## 5. Training curve

Recorded in `benchmarks/m14/train_log.json` and summarised in the final report.
Validation is computed every 50 steps on the val split; test is never touched.

## 6. Determinism

Same seed and config produce bit-identical losses and weights — asserted by
`test_two_runs_are_bit_identical`. Sources of nondeterminism were removed
deliberately:

* every random draw comes from an explicitly seeded `random.Random`
* `math.fsum` where a summation order could otherwise vary
* batch order is a pure function of `(seed, epoch)`
* no wall-clock, no concurrency, no set iteration in a numeric path

Python's float arithmetic is IEEE-754 double throughout, and the interpreter is
single-threaded, so there is no reduction-order variability to worry about.

## 7. What training does *not* establish

A falling loss shows that the model is fitting the training distribution. It does
not show that the model generalises, that its outputs are useful, that it has
knowledge, or that any component is calibrated. Those claims require the held-out
evaluation and the baseline comparison, and even then the scope is narrow — see
the limitations section of the final report.

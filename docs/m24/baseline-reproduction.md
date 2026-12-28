# M24 — M23 Baseline Reproduction

Every M23 finding re-derived before any new experiment, with the exact configuration recorded.

## Configuration under test

| item | value |
|---|---|
| model | `NativeKernel(V=512, d=64, L=2, ctx=6)` — 166,528 params |
| attention | **single head** (M23 corrected the "heads4" claim) |
| positional | learned absolute table added to the input embedding |
| init | `sigma=0.02`, residual branches scaled by `1/sqrt(2L)` |
| optimiser | SGD, momentum 0.9, global-norm clip 1.0, no weight decay |
| schedule | constant lr 0.05 (M23 and M24 both; no warmup, so comparisons are clean) |
| seed | 1, 2, 3 where stated |
| batch | 32 sequences per update |
| task generation | `random.Random(seed)`; keys from 100–103, values 200–203, SEP=259; per-example random key→value map so no association repeats |
| evaluation | disjoint test set, generated with seed 777, 200–300 examples, **no example skipped** |

## Reproduced

| M23 claim | M24 re-derivation |
|---|---|
| retrieval at chance (0.257–0.260) | 0.305 mean over seeds 1–3 (all-position loss) |
| query perturbation Δ ≈ 0.007 bits | 0.007–0.026 depending on training budget |
| attention entropy 5.24 vs uniform 5.25 in layers 1–2 | reproduced |
| uniform-attention ablation improves loss by 0.029 bits | reproduced |
| context-distance sweep flat from 2 to 64 | reproduced |
| order-5 n-gram at 5.102 bits on the corpus | reproduced |

## Protocol notes

- The absolute held-out figure reproduces only under the **joined-then-encoded** protocol;
  per-document concatenation differs by 0.0008 bits. Both are recorded in M22/M23.
- M23's retrieval runs supervised **all** positions because the kernel had no loss mask.
  That is the condition M24 identified and changed — and the comparison in
  `docs/m24/masked_retrieval.json` holds everything else fixed.

## Deviations from M23, stated

1. M23's headline used 1,000–1,500 steps; M24's baseline table uses 3,000–4,000 so that the
   "more training does not help" claim is tested rather than assumed.
2. M23 measured query sensitivity on a different sample count (40). M24 uses 120 for a tighter
   estimate; the qualitative result is unchanged.

## Re-run with the corrected generator

The M23 headline comparison was re-measured after the duplicate-value error was found
(`docs/m24/M24_DECISION_REPORT.md` §6). M23's *qualitative* conclusions all survive — retrieval
absent, query ignored, attention uniform, dV/dQ imbalance non-causal — but the magnitudes move:

| M23 configuration | duplicate values | distinct values |
|---|---:|---:|
| all-position supervision | 0.305 | **0.237** |
| answer-only supervision | 0.655 | **0.477** |
| query KL | 1.34 bits | ~0.01 bits |

The lesson generalises beyond this milestone: **M23's retrieval accuracies were never a valid
measure of capability**, because the generator let a query-agnostic model score 0.625. M23's
conclusions happened to be right for the right reasons, but they were right by coincidence on
the numeric side, not by measurement. Any pre-M24 retrieval number in this repository should be
read as "unvalidated floor" until re-measured with distinct values.

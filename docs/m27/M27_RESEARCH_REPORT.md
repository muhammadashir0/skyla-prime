# SKYLA PRIME — M27 Research Report

**Final Status:** `CONTINUATION RETRIEVAL DEMONSTRATED`
**Branch:** `arena/2a497c0e-skyla-prime`
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** None (`n_approved = 0`).

---

## A. Repository and Model Integrity
- Verified branch `arena/2a497c0e-skyla-prime`, `n_approved = 0`, champion checkpoint untouched.
- Re-ran M24, M25, and M26 regression suites: **90 passed** in 69.06s.

## B. Task C Benchmark Validation (`docs/m27/data/phaseA_audit.json`)
- Audited `n=1000` (`seed=777`): `min_len=5`, `max_len=19` (no truncation at `ctx=24`), `prev_token_hits=0`.
- Baselines on identical examples: `uniform=0.0208`, `best_fixed_slot=0.111 @6`, `copy_first=0.000`, `copy_last=0.000`, `previous_token=0.000`, `mode=0.020`, `ngram1-5 <= 0.028`.
- M26's 10k result (`0.150`, 60/400) has 95% Wilson CI `[0.1183, 0.1883]`, barely clearing `0.111`.
- **Gate 0 (Task C): PASS.**

## C. Task D Benchmark Validation (`docs/m27/data/phaseA_audit.json`)
- Audited `n=1000` (`seed=777`, `HELD` 16 bindings vs `TRAIN_B` 48 bindings): `distinct_targets = [200..207]`, `uniform=0.500`, `best_fixed_slot=0.511 @3`, `mode=0.132`, `ngram1-5=0.000`.
- Why M26 got `0.085` (< `0.500`): `0.500` is uniform over the 2 candidate value tokens, whereas full-vocab (512) argmax can predict non-value tokens (keys, SEP, other) when under-trained.
- **Gate 0 (Task D): PASS.**

## D. Memorization and Training-Path Results (`docs/m27/data/phaseB_memorize.json`)
- Fixed `n_train=8` Task C examples (4000 steps): `train_loss=7.26e-5`, `train_acc=1.000`, `heldout_acc=0.015`.
- Fixed `n_train=64` Task C examples (4000 steps): `train_loss=2.69e-4`, `train_acc=1.000`, `heldout_acc=0.010`.
- **Gate 1 (Training-path validity): PASS.** Supervision, loss mask, and optimization fit Task C to 100% training accuracy; the failure on full Task C is generalization/optimization at scale, not a broken training path.

## E. Repeated-Symbol Matching (`docs/m27/data/phaseC_ladder.json`)
- `Task2_match` (`n_sym=24, max_len=8`, 4000 steps): `train_loss=0.815`, `heldout_acc=0.500` (chance `0.500`).
- **Gate 2 (Repeated-symbol matching): FAIL** on this binary query-in-prefix formulation.

## F. Continuation Retrieval (`docs/m27/data/phaseC_ladder.json`)
- `Task3_short_induction` (`n_sym=8, max_prefix=2, max_gap=2`, 4000 steps): `train_loss=0.0005`, `heldout_acc=1.000` (chance `0.125`).
- **Gate 3 (Continuation retrieval): PASS.**

## G. Full Induction Results (`docs/m27/data/phaseD_3seed.json`)
- Full Task C (`n_sym=48, max_prefix=10, max_gap=6`), 3 seeds:
  - Seed 1: `4k=0.0175` (`loss=3.65`), `10k=0.1600` (`loss=1.90`)
  - Seed 2: `4k=0.0500` (`loss=3.42`), `10k=0.2125` (`loss=4.40`)
  - Seed 3: `4k=0.0500` (`loss=3.94`), `10k=0.2125` (`loss=3.17`)
- Mean at 4k: **0.039**; mean at 10k: **0.195** (vs best fixed-slot `0.111`).
- **Gate 4 (Generalized induction): FAIL** (partial learning above fixed-slot at 10k, but fails to generalize reliably).

## H. Learning Curves and Seed Variation
- Consistent across all 3 seeds: near-chance at 4k steps (`0.0175–0.0500`), rising modestly to `0.1600–0.2125` at 10k steps.

## I. Attention-Circuit Evidence & J. Causal Intervention Results (`docs/m27/data/phaseE_circuit.json`)
- On `Task3_short_induction` (`base_acc=1.000`, `n=400`):
  - Corrupting the earlier continuation `B -> B'` flips the model's prediction to `B'` **82.5%** of the time (`cf_continuation_flip_rate=0.825`).
  - Corrupting the repeated query `A -> A'` changes the prediction away from `B` **46.5%** of the time (`cf_query_change_rate=0.465`).

## K. Q/K Gradient Dynamics
- M26 `docs/m26/data/phaseE_gradients.json` (seeds 1–2) established `l1.Q` relative update is 15–154x smaller than `l0.Q`/`l1.V`, with seed-dependent direction cosine (`0.585` vs `-0.014`). No gradient multipliers were introduced.

## L. Conditional Architecture Comparison
- Skipped: Phase C (`Task3_short_induction = 1.000`) showed that the existing 2-layer, single-head architecture *can* represent and learn continuation retrieval when context length and vocabulary are small; the bottleneck on full Task C is scaling/optimization over longer gaps and larger vocabularies rather than absolute inability to represent the operation.

## M. Gate Decisions
- **Gate 0 (Benchmark validity):** PASS
- **Gate 1 (Training-path validity):** PASS
- **Gate 2 (Repeated-symbol matching):** FAIL
- **Gate 3 (Continuation retrieval):** PASS
- **Gate 4 (Generalized induction):** FAIL
- **Gate 5 (Contextual binding):** FAIL (M26: 0.070–0.145 vs 0.500 uniform)

## N. Recommended M28 Direction
- **M28** should isolate which single scaling axis (vocabulary size `n_sym` vs prefix/gap length) causes `Task3_short_induction` (`1.000`) to degrade to `Task C` (`0.195`), and test whether a 2-head parameter-matched prototype (M27 Phase G) resolves the long-gap/large-vocab bottleneck.

# SKYLA PRIME — M31 Research Report

**Final Status:** `FIXED-MAP MEMORIZATION ONLY`
**Branch:** `arena/2a497c0e-skyla-prime`
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** Kept local; `n_approved = 0`.

---

## A. Repository and Model Preflight
- Verified branch `arena/2a497c0e-skyla-prime`, `n_approved = 0`, champion checkpoint untouched.
- M24–M29 regression suite: 90 passed; M30 report and artifacts preserved locally.

## B. Benchmark Validity (`tests/m31/exp_m31_episode_local.py`)
- 16 keys (`[10..25]`), 16 values (`[30..45]`), 16 distractors (`[50..65]`), 2 associations per episode sampled fresh per episode.
- `n_train = 3000`, `n_test = 400`, `overlap = 0`.
- **Gate 0 (Benchmark validity): PASS.**

## C. Global-Map versus Episode-Local Mapping (`docs/m31/data/m31_results.json`)
- `global_map_baseline = 0.0575` (at `1/16 = 0.0625` chance), proving no persistent global `(K, V)` table exists.
- Other baselines on `te`: `best_fixed_slot = 0.270 @3`, `ngram5 = 0.1325`, `mode = 0.0775`, `copy_first = 0.000`, `copy_last = 0.000`, `uniform_2_cand = 0.500`.

## D. Four Controlled Training Conditions
- **Arm 1 (Single-association copying, M30 Exp 1):** `1.000` (**Gate 1: PASS**).
- **Arm 2 (Stable 2-association table, M30 Exp 2):** `1.000` unrestricted, `1.000` query-switch (**Gate 2: PASS**).
- **Arm 3 & 4 (Episode-local 2-association with randomized order & query, `docs/m31/data/m31_results.json`):** `mode1_acc = 0.4225`, `mode2_cand_acc = 0.490` (50/50 chance).

## E. Training Memorization
- On `tr[:400]`: `mode1_acc = 0.4475`, `mode2_cand_acc = 0.510` (chance `0.500`), `mode2_both_correct_switch = 0.060`.
- **Gate 3 (Episode-local training fit): FAIL.**

## F. Same-Context Query Switching
- On `te` (`n=400`): `mode1_both_correct_switch = 0.0225`, `mode2_both_correct_switch = 0.035`.
- **Gate 4 (Query-conditioned retrieval): FAIL.**

## G. Episode-Level Generalization
- On `te` (`n=400`): `mode1_acc = 0.4225`, `mode2_cand_acc = 0.490` (at 50/50 candidate chance).
- **Gate 5 (Episode-level generalization): FAIL.**

## H–K. Counterfactuals, Gradients, Mechanism & 4-Association Scaling
- **Gates 6 & 7:** FAIL / skipped per protocol (Gate 5 failed).
- The model learns to identify the 2 in-context value tokens (`mode1_acc = 0.4225` vs `0.0625` 16-way chance) but chooses between them at **50/50 chance** (`mode2_cand_acc = 0.490`) and fails query switching (`0.035`).

## L–N. Regression, Statistics & Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M31 (`n_approved = 0`).
- Champion checkpoint untouched.

## O. Final Gate Decisions
- **Gate 0 (Benchmark validity):** PASS
- **Gate 1 (Basic copying):** PASS (M30 Exp 1)
- **Gate 2 (Stable-map control):** PASS (M30 Exp 2)
- **Gate 3 (Episode-local training fit):** FAIL
- **Gate 4 (Query-conditioned retrieval):** FAIL
- **Gate 5 (Episode-level generalization):** FAIL
- **Gate 6 (Counterfactual correctness):** FAIL
- **Gate 7 (Four-association generalization):** FAIL (skipped)

## P. Recommended M32 Direction
- M31 proves that SKYLA's 2-layer, **single-head** transformer can identify the value-token subset in context (`0.4225` vs `0.0625`) and memorize fixed `(K, V)` tables (`1.000`), but **cannot** perform episode-local query-conditioned routing (`0.490` candidate accuracy, `0.035` query-switch).
- **M32** should test a **parameter-matched 2-layer, 2-head prototype** on `exp_m31_episode_local.py` to determine whether separating attention roles into 2 heads enables episode-local contextual retrieval.

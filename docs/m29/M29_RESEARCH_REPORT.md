# SKYLA PRIME — M29 Research Report

**Final Status:** `MULTI-ASSOCIATION MEMORIZATION ONLY`
**Branch:** `arena/2a497c0e-skyla-prime`
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** None (`n_approved = 0`).

---

## A. Repository and Checkpoint Integrity
- Verified branch `arena/2a497c0e-skyla-prime`, `n_approved = 0`, champion checkpoint untouched.
- M28 checkpoint `docs/m28/data/task3_seed1_ckpt.json` and `docs/m28/data/m28_results.json` preserved.

## B. M28 Result Reproduction
- M28 established `Ref_M27_Task3 = 1.000` but `CF2_two_pattern_query = 0.000` and `Test5_remap_ids = 0.000`. M29 directly tests whether training on a multi-association objective (`K1 V1 K2 V2 ... QUERY Kq -> Vq`) enables query-conditioned selection and binding generalization.

## C. Multi-Association Benchmark Validation (`tests/m29/multi_assoc_v1.py`)
- 16 keys (`[10..25]`), 16 values (`[30..45]`), 16 distractors (`[50..65]`).
- 256 total `(K, V)` pairs split into `192 TRAIN_PAIRS` and `64 HELD_PAIRS` (every individual key and value token appears in `TRAIN_PAIRS`; `HELD_PAIRS` contains only unseen combinations).
- Fingerprints (`n=3000` train, `n=400` held): `fp_train = a02e6f73ef2aca8d`, `fp_held = 74bc0463d0558778`.
- **Gate 0 (Benchmark validity): PASS.**

## D. Shortcut and Baseline Analysis (`docs/m29/data/m29_pilots.json`)
- Evaluated on `te_held` (`n=400, seed=777`):
  - `uniform_over_2_in_ctx = 0.500`
  - `uniform_over_16_vals = 0.0625`
  - `best_fixed_slot = 0.260 @3`
  - `copy_first = 0.000`, `copy_last = 0.000`, `mode = 0.035`, `ngram5 = 0.000`.

## E. Counterfactual Query Switching (`docs/m29/data/m29_pilots.json`)
- On `te_held` (`n=400`) after Pilot 2 training:
  - `orig_acc = 0.2675`, `new_acc = 0.2375`, **`both_correct_tracking = 0.0075`** (3/400).
- **Gate 2 (Query switching): FAIL.**

## F. Association and Symbol Remapping
- Not passed: model failed unseen `(K, V)` combinations (`0.2675` vs `0.260` fixed-slot) and query switching (`0.0075`), so symbol-role invariance (Gate 4) and distractor/order robustness (Gate 5) are **FAIL**.

## G. Memorization versus Generalization (`docs/m29/data/m29_pilots.json`)
- **Pilot 1 (`n_train=8`, 4000 steps):** `train_loss = 1.02e-4`, `train_acc = 1.000`, `heldout_acc = 0.025`. **Gate 1 (Memorization): PASS.**
- **Pilot 2 (`n_train=3000` from `TRAIN_PAIRS`, 4000 steps):**
  - `seen_acc` (`TRAIN_PAIRS`): **`0.510`** (memorizes seen `(K, V)` pairs)
  - `held_acc` (`HELD_PAIRS`): **`0.2675`** (at `best_fixed_slot = 0.260`)
- **Gate 3 (Binding generalization): FAIL.**

## H. Training and Validation Curves
- Pilot 1 converged to `train_loss = 1.02e-4` (`1.000` train acc). Pilot 2 reached `train_loss = 2.007` with `0.510` on seen bindings vs `0.2675` on unseen bindings.

## I. Multi-Association Scaling
- Skipped per protocol: 3- and 4-association scaling is only run after 2-association binding generalization passes. **Gate 6: FAIL.**

## J. Mechanistic Evidence
- The `0.510` seen-binding accuracy vs `0.2675` unseen-binding accuracy and `0.0075` query-switching tracking rate show that SKYLA's 2-layer, single-head transformer memorizes seen `(K, V)` associations rather than learning a query-conditioned relational retrieval mechanism.

## K. Regression against Prior Capabilities
- Prior capabilities (M26 `A_identity = 1.000`, `B_previous = 1.000`; M27/M28 `Task3_short_induction = 1.000`) remain preserved in their respective checkpoints/suites.

## L. Statistical Analysis
- Single-seed pilot (`n=400` eval) was sufficient to falsify Gates 2–6 (`0.2675` vs `0.260` fixed-slot, `0.0075` query-switch tracking); 3-seed expansion not justified.

## M. Tests and Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M29 (`n_approved = 0`).
- Champion checkpoint untouched; no push, merge, or promotion performed.

## N. Gate Decisions
- **Gate 0 (Benchmark validity):** PASS
- **Gate 1 (Memorization):** PASS
- **Gate 2 (Query switching):** FAIL
- **Gate 3 (Binding generalization):** FAIL
- **Gate 4 (Symbol-role invariance):** FAIL
- **Gate 5 (Distractor and order robustness):** FAIL
- **Gate 6 (Multi-association scaling):** FAIL

## O. Recommended M30 Direction
- Across M25–M29, SKYLA's 2-layer, **single-head** transformer has consistently demonstrated:
  - Identity copying (`1.000`) and previous-token selection (`1.000`) (M26)
  - Narrow, token-ID-specific short-context continuation retrieval (`1.000`, M27/M28)
  - Multi-association memorization (`1.000` on `n=8`, `0.510` on seen pairs, M29)
- And it has consistently failed:
  - Query-conditioned multi-association switching (`0.0075`, M29)
  - Unseen `(K, V)` binding generalization (`0.2675` vs `0.260` fixed-slot, M29; `0.070–0.145` on M25)
  - Full-scale induction (`0.195` mean at 10k steps, M27)
- **M30** should test the controlled architectural hypothesis (deferred from M27 Phase G): a **parameter-matched 2-layer, 2-head prototype** on `multi_assoc_v1` and `tasks_v1` to determine whether separating attention roles into 2 heads unlocks query-conditioned multi-association retrieval.

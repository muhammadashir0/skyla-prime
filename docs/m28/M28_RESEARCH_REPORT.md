# SKYLA PRIME — M28 Research Report

**Final Status:** `CONTINUATION RETRIEVAL DEMONSTRATED`
**Branch:** `arena/2a497c0e-skyla-prime`
**Checkpoint:** `docs/m28/data/task3_seed1_ckpt.json` (`d=64, L=2, T=24, V=512, seed=1, steps=4000`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** None (`n_approved = 0`).

---

## A. Repository and Checkpoint Integrity
- Verified branch `arena/2a497c0e-skyla-prime`, `n_approved = 0`, champion checkpoint untouched.
- Verified all M27 data artifacts (`phaseA_audit.json` through `phaseE_circuit.json`).
- Saved reproduced M27 `Task3_short_induction` checkpoint to `docs/m28/data/task3_seed1_ckpt.json`.

## B. Task 2 versus Task 3 Discrepancy
- **Task 2 (`Task2_match`):** Binary classification (`100` vs `101`) asking whether a query token `q` appears anywhere in a randomized prefix of length 3–8 over `n_sym=24` symbols. Held-out accuracy: **0.500** (chance 0.500).
- **Task 3 (`Task3_short_induction`):** Next-token prediction (`A B ... A -> B`) over `n_sym=8` symbols (`[10..17]`), `max_prefix=2`, `max_gap=2`. Held-out accuracy: **1.000** (chance 0.125).
- **Why they differ:** Task 3 has a much smaller vocabulary (`8` vs `24`), shorter prefix/gap (`max_prefix=2, max_gap=2`), and direct token-to-token continuation supervision rather than an abstract binary set-membership label (`100`/`101`).

## C. Independent M27 Reproduction (`docs/m28/data/m28_results.json`)
- `Ref_M27_Task3` (`n=400, seed=777`): **`1.000`** (`train_loss=5.00e-4`).
- **Gate 0 (Reproducibility): PASS.**

## D. Shortcut-Baseline Analysis
- On `Ref_M27_Task3` (`n=400`):
  - `model_acc = 1.000`
  - `best_fixed_slot = 0.5375 @2`
  - `ngram5 = 0.530`
  - `mode = 0.1375`
  - `copy_first = 0.000`, `copy_last = 0.000`
- **Gate 1 (Shortcut resistance): PASS.**

## E. Position and Sequence-Length Generalization
- `Test1_rand_pos` (`n_sym=8, max_prefix=4, max_gap=1`): **`0.5625`** (vs `best_fixed_slot=0.2725`).
- `Test3_long_seq` (`n_sym=16, max_prefix=6, max_gap=6`): **`0.1600`** (below `best_fixed_slot=0.1900`).

## F. Gap and Distractor Generalization
- `Test2_long_gap` (`n_sym=8, max_prefix=1, max_gap=4`): **`0.8275`** (below `best_fixed_slot=1.000 @2`).
- `CF3_distractor_prepend` (prepending 1 irrelevant token to `Ref_M27_Task3`): accuracy drops from `1.000` to **`0.545`**.
- **Gate 4 (Longer-range induction): FAIL.**

## G. Unseen-Combination & Symbol-Role Generalization
- `Test4_unseen_AB`: all 56 `(A, B)` pairs over `n_sym=8` were covered in the 3,000 training episodes.
- `Test5_remap_ids` (shifting token IDs `[10..17]` -> `[30..37]`): **`0.000`** — the learned operation is tied to the specific training token embeddings, not symbol-agnostic.
- **Gate 3 (Compositional generalization): FAIL.**

## H. Counterfactual Correctness
- `CF1_earlier_cont` (`B -> C`): `changed_rate = 1.000`, `tracked_to_C_rate = 0.825`, `stayed_at_B_rate = 0.000`.
- `CF2_two_pattern_query` (`A B C D A -> B` vs `A B C D C -> D`): **`0.000`** on both.
- **Gate 2 (Correct causal tracking): FAIL** (tracks single-pattern continuation changes, but fails two-pattern query switching).

## I. Mechanistic and Causal Evidence
- The model's `1.000` accuracy on `Ref_M27_Task3` and `0.825` continuation-tracking rate show it has learned a genuine local continuation-retrieval operation within the restricted `n_sym=8, max_prefix=2, max_gap=2` distribution, but its collapse on `Test5_remap_ids` (`0.000`), `CF2_two_pattern_query` (`0.000`), and `CF3_distractor_prepend` (`0.545`) proves it is not a general, symbol-agnostic induction head.

## J. Full Induction Transfer
- `Test6_full_TaskC` (`n_sym=48, max_prefix=10, max_gap=6`): **`0.0425`** (vs `best_fixed_slot=0.125`).
- **Gate 5 (Full induction transfer): FAIL.**

## K. M25 Contextual Binding Transfer
- `Test7_M25_TaskD` (`HELD` 16 bindings): **`0.000`** (vs `uniform=0.500`, `best_fixed_slot=0.525`).
- **Gate 6 (Contextual binding transfer): FAIL.**

## L. Statistical Analysis
- All evaluations used `n=400` (`seed=777`) on identical examples across model and baselines. Failures on Gates 2–6 are large-margin (`0.000–0.160` vs `0.500–1.000`).

## M. Tests and Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M28 (`n_approved = 0`).
- Champion checkpoint untouched; no push, merge, or promotion performed.

## N. Gate Decisions
- **Gate 0 (Reproducibility):** PASS
- **Gate 1 (Shortcut resistance):** PASS
- **Gate 2 (Correct causal tracking):** FAIL
- **Gate 3 (Compositional generalization):** FAIL
- **Gate 4 (Longer-range induction):** FAIL
- **Gate 5 (Full induction transfer):** FAIL
- **Gate 6 (Contextual binding transfer):** FAIL

## O. Recommended M29 Direction
- M28 establishes that SKYLA's 2-layer, single-head transformer learns **short-context continuation retrieval** (`1.000`) only within a narrow, token-ID-specific regime (`n_sym=8, max_prefix=2, max_gap=2`), and fails symbol-remapping (`0.000`), two-pattern query switching (`0.000`), longer gaps/sequences, full Task C (`0.0425`), and M25 binding (`0.000`).
- M29 should test whether a **parameter-matched 2-layer, 2-head prototype** (keeping `d=64`, `ctx=24`, `L=2`, and total params matched) enables symbol-agnostic, multi-pattern induction where the single-head model fails.

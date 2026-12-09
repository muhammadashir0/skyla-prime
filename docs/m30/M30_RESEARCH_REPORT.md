# SKYLA PRIME — M30 Research Report

**Final Status:** `FIXED-ASSOCIATION MEMORIZATION ONLY`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M29):** `10a4ef34f794b78ad29331b1eaf6ed0a1d0f51d4` (tree `d493331db0f7d686501a9d217450dd55c07fff67`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M30 work kept local; `n_approved = 0`.

---

## A. Repository and GitHub Synchronization
- Verified local HEAD `10a4ef34f794b78ad29331b1eaf6ed0a1d0f51d4` == remote HEAD == PR #1 head (`https://github.com/muhammadashir0/skyla-prime/pull/1`, open, base `main`).
- Working tree was clean prior to M30; all M24–M29 artifacts present remotely.

## B. Regression Results
- `pytest -q tests/m24 tests/m25 tests/m26 tests/m27 tests/m28 tests/m29`: **90 passed** in 91.48s.
- Registry JSON valid, `n_approved = 0`, champion checkpoint untouched.

## C. M29 Benchmark Validity
- Verified `tests/m29/multi_assoc_v1.py`: 16 keys, 16 values, 192 train / 64 held-out disjoint `(K, V)` bindings, `fp_train = a02e6f73ef2aca8d`, `fp_held = 74bc0463d0558778`.
- **Gate 0 (Benchmark validity): PASS.**

## D. Output-Domain and Baseline Audit (`docs/m30/data/m30_diagnostics.json`)
- Evaluated M29 Pilot 2 (`n=400`, `HELD_P`) under both decoding modes:
  - **Mode 1 (Unrestricted 512-vocab):** `acc = 0.2675`, `noncandidate_rate = 0.2325`.
  - **Mode 2 (Candidate-constrained over 2 in-context values):** `candidate_acc = 0.350`, `query_switch_both = 0.0175`, `avg_p_correct = 0.205`, `avg_p_wrong_cand = 0.385`.
- **Conclusion:** The failure is not an output-domain/calibration artifact; even when restricted to the 2 in-context candidates, the model fails to track the query.

## E. M29 Reproduction
- Exact reproduction of M29 Pilot 2 (`n_train=3000`, `4000 steps`, `seed=1`): `train_loss = 2.007`, `mode1_unrestricted_acc = 0.2675`.

## F. Complexity Ladder (`docs/m30/data/m30_diagnostics.json`)
- **Exp 1 (`n_assoc=1`, 16 keys, 16 values, held-out bindings, 4000 steps):** `train_loss = 4.64e-4`, **`heldout_acc = 1.000`** (chance `0.0625`).
- **Exp 2 (`n_assoc=2` with 2 fixed bindings `{(10,30), (11,31)}`, randomized ordering & query, 4000 steps):** `train_loss = 1.17e-5`, **`mode1_acc = 1.000`**, **`mode2_query_switch_both = 1.000`**.
- **M29 Pilot 2 (`n_assoc=2`, 192 randomized bindings):** `heldout_acc = 0.2675`, `mode2_query_switch_both = 0.0175`.

## G. Stable-Map versus Contextual Retrieval
- **Exp 1** proves the model can retrieve a single unseen `(K, V)` binding from context (`1.000`).
- **Exp 2** proves the model can switch between 2 fixed `(K, V)` bindings under randomized ordering and query (`1.000`, **Gates 1, 2, 3 PASS** for fixed bindings).
- **M29 Pilot 2** proves the model **fails** when it must perform episode-level contextual retrieval across 192 randomized bindings (**Gates 4, 5, 6 FAIL**).

## H–L. Training-Path, Query-Conditioning, Representation, Optimization & Generalization
- Training-path supervision (`mask="answer"`) is verified working (`1.000` on Exp 1 and Exp 2).
- The breakdown occurs specifically when the task requires **both** multi-association query matching and episode-level (non-memorized) value routing in a single-head 2-layer transformer.

## M. Tests and Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M30 (`n_approved = 0`).

## N. Gate Decisions
- **Gate 0 (Benchmark validity):** PASS
- **Gate 1 (Fixed association learning):** PASS
- **Gate 2 (Query switching, fixed bindings):** PASS (1.000 on 2 fixed bindings; FAIL 0.0175 on randomized bindings)
- **Gate 3 (Randomized ordering, fixed bindings):** PASS
- **Gate 4 (Episode-level contextual retrieval):** FAIL
- **Gate 5 (Held-out binding generalization):** FAIL
- **Gate 6 (Multi-association scaling):** FAIL

## O. Recommended M31 Direction
- **M31** should run the controlled architectural diagnostic: compare the existing 2-layer, **1-head** model against a **parameter-matched 2-layer, 2-head prototype** on `multi_assoc_v1` (`n_assoc=2`, 192 train / 64 held-out bindings) to test whether separating attention roles into 2 heads unlocks episode-level contextual retrieval.

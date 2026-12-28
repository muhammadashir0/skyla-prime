# SKYLA PRIME — M33 Research Report

**Final Status:** `QUERY-TO-KEY MATCHING DEMONSTRATED`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M30–M31):** `216f29ad33bb775098ed00444b8bc95b0effc865`
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M33 kept local; `n_approved = 0`.

---

## A–D. Preflight, M32 Reproduction & Benchmark Validity
- Verified branch `arena/2a497c0e-skyla-prime`, `n_approved = 0`, champion checkpoint untouched.
- M32 results preserved (`full_3000 = 0.4847`, fixed-key `{10,11}` interleaved `0.465`, grouped `0.4575`).
- **Gate 0 (Benchmark validity): PASS.**

## E. Episode-Local Copying (Task A, `docs/m33/data/m33_results.json`)
- `K1 V1 QUERY K1 -> V1` (`n_train=3000`, `n_test=400`, 16 keys, 16 values, 4000 steps):
  - `train_acc = 1.000`, **`test_acc = 1.000`**, `loss = 3.87e-4`.
- **Gate 1 (Episode-local copying): PASS.**

## F. Query-to-Key Matching (Task B, `docs/m33/data/m33_results.json`)
- `K1 V1 K2 V2 QUERY Kq -> MATCH_0/MATCH_1` (`n_train=3000`, `n_test=400`, `overlap=0`, 4000 steps):
  - `train_acc = 0.7407`, **`test_acc = 0.7925`** (chance `0.500`), **`both_correct_switch = 0.585`** (random switch `0.250`), `loss = 0.660`.
- **Gate 2 (Query-to-key matching): PASS.**

## G–N. Full Contextual Retrieval, Counterfactuals & Diagnosis
- **Task C (Full contextual value retrieval, M31/M32):** `test_acc = 0.4225`, `cand_acc = 0.490`, `both_correct_switch = 0.035`. **Gates 3–6: FAIL.**
- **Diagnosis:** SKYLA's 2-layer, single-head transformer can **both** copy a changing episode-local value (`1.000`) and match a query to one of two competing keys (`0.7925` / `0.585` paired switch), but fails to **compose** key matching with value routing in a single-head architecture.

## O. Regression and Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M33 (`n_approved = 0`).
- Champion checkpoint untouched.

## P. Gate Decisions
- **Gate 0 (Benchmark validity):** PASS
- **Gate 1 (Episode-local copying):** PASS
- **Gate 2 (Query-to-key matching):** PASS
- **Gates 3–6 (Full contextual retrieval, paired query-switch, generalization, robustness):** FAIL

## Q. Recommended M34 Direction
- **M34** should test a **parameter-matched 2-layer, 2-head prototype** on Task C (`m31` episode-local retrieval) to determine whether separating key-matching and value-routing into two attention heads resolves the composition bottleneck.

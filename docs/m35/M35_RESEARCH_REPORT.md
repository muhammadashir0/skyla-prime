# SKYLA PRIME — M35 Research Report

**Final Status:** `AUTONOMOUS POINTER-THEN-VALUE RETRIEVAL DEMONSTRATED`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M32–M33):** `359e6e1fb674660bd25d201f381129df3f280ecf`
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M35 kept local; `n_approved = 0`.

---

## A–C. Preflight, M34 Reproduction & Timeout Analysis
- Verified branch `arena/2a497c0e-skyla-prime`, `n_approved = 0`, champion checkpoint untouched.
- M34 Condition 1 (`oracle_pointer_acc = 1.000`, `oracle_both_correct_switch = 1.000`, `cf_corrupt_pointer_follows_pos = 1.000`) preserved.
- **M34 Timeout Root Cause:** `tests/m34/run_m34_cond2.py` ran ~3,200 redundant forward passes in Python after 260s of training, exceeding the 600s bash timeout. Eliminating redundant passes in `tests/m35/run_m35_cond2.py` completed training + evaluation in **293.8s**.

## D–H. Autoregressive Pointer-Then-Value Results (`docs/m35/data/m35_results.json`)
- Joint sequential objective (`QUERY -> MATCH_pos -> VALUE`, `n_train=3000` x2, `n_test=400`, `overlap=0`, `seed=1`, 4000 steps):
  - `train_loss = 0.1733`
  - `pointer_acc = 0.7925` (Gate 1: PASS)
  - `teacher_forced_value_acc = 1.000` (Gate 3: PASS)
  - **`autonomous_value_acc = 0.7925`** (Gate 5: PASS)
  - **`autonomous_given_correct_ptr = 1.000`** (Gate 4: PASS)
  - `autonomous_given_wrong_ptr = 0.000`
  - **`autonomous_both_correct_switch = 0.565`** (vs `0.035` in direct `QUERY -> VALUE` M31/M33; Gate 6: PASS on single seed)

## I–L. Counterfactuals, Failure-Mode Classification & Direct vs Joint
- **Failure-mode classification:** **100% of end-to-end errors are Matching failures** (`pointer_acc = 0.7925`). **0% are Routing failures** (`autonomous_given_correct_ptr = 1.000`) and **0% are Teacher-Forcing Gap** (`teacher_forced_value_acc = 1.000` == `autonomous_given_correct_ptr = 1.000`).
- **Direct (`QUERY -> VALUE`, M31/M33):** `0.4225` acc, `0.035` paired switch.
- **Joint Sequential (`QUERY -> MATCH_pos -> VALUE`, M35):** **`0.7925` acc, `0.565` paired switch**.

## M–O. Mechanistic, Statistical & Registry Integrity
- Single-seed (`seed=1`, `n=400`) demonstrates autonomous pointer-then-value retrieval; 3-seed expansion is recommended for generalized headline claims.
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M35 (`n_approved = 0`).

## P. Gate Decisions
- **Gate 0 (Sequence & benchmark validity):** PASS
- **Gate 1 (Pointer reproduction):** PASS (`0.7925`)
- **Gate 2 (Oracle-pointer value routing):** PASS (`1.000`, M34)
- **Gate 3 (Teacher-forced sequential learning):** PASS (`1.000`)
- **Gate 4 (Correct predicted-pointer conditioning):** PASS (`1.000`)
- **Gate 5 (Autonomous two-token generation):** PASS (`0.7925`)
- **Gate 6 (Paired query switching):** PASS (`0.565`, single seed)

## Q. Recommended M36 Direction
- **M36** should run 3-seed validation of `run_m35_cond2.py` and test whether scaling `pointer_acc` from `0.7925` toward `1.000` (e.g., via longer training or 2-head attention) brings `autonomous_value_acc` to `~1.000`.

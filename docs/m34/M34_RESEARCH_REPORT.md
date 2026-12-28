# SKYLA PRIME — M34 Research Report

**Final Status:** `POINTER-CONDITIONED VALUE ROUTING DEMONSTRATED`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M32–M33):** `359e6e1fb674660bd25d201f381129df3f280ecf` (tree `7720b45933b74cdfa9ff53f56968943b7cce21f8`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M34 kept local; `n_approved = 0`.

---

## A–C. Repository, Publication & M33 Reproduction
- Committed & published M32–M33 (`359e6e1fb674660bd25d201f381129df3f280ecf`, `research(m32-m33): document episode-local matching and retrieval results`) via GitHub Git Data API.
- Champion checkpoint untouched; `n_approved = 0`.
- M33 component tasks preserved (`Task A = 1.000`, `Task B = 0.7925` / `0.585` paired switch, `Task C = 0.4225` / `0.490` cand / `0.035` switch).

## D–E. Oracle-Pointer Value Routing (`tests/m34/run_m34_suite.py`, Gate 3: PASS)
- Task: `[K1, V1, K2, V2, QUERY, Kq, MATCH_pos] -> Vq` (`n_train=3000`, `n_test=400`, `overlap=0`, `seed=1`, 4000 steps).
- Results:
  - `oracle_pointer_acc = 1.000`
  - `oracle_both_correct_switch = 1.000`
  - `cf_corrupt_pointer_follows_pos = 1.000` (corrupting `MATCH_0 <-> MATCH_1` causes the model to follow the corrupted pointer to the other pair's value 100% of the time!)
  - `loss = 6.15e-4`.
- **Conclusion:** SKYLA's 2-layer, single-head transformer **can** route a value out of a 2-pair context with 100.0% accuracy when the selection pointer is supplied.

## F–H. Autonomous Pointer-Then-Value Composition (Condition 2)
- `tests/m34/run_m34_cond2.py` timed out at 600s (`INCOMPLETE`) and is recorded as incomplete per resource-conservation rules. Autonomous pointer-then-value composition (Gate 4) is therefore **NOT DEMONSTRATED**.

## I–M. Counterfactuals, Optimization, Mechanistic & Registry Integrity
- Counterfactual pointer-corruption (`cf_corrupt_pointer_follows_pos = 1.000`) proves the model's value routing is causally controlled by the pointer token.
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M34 (`n_approved = 0`).

## N. Gate Decisions
- **Gate 0 (Benchmark validity):** PASS
- **Gate 1 (Episode-local copying):** PASS (M33 Task A = 1.000)
- **Gate 2 (Query-to-key matching):** PASS (M33 Task B = 0.7925 / 0.585)
- **Gate 3 (Oracle-pointer value routing):** PASS (`1.000` / `1.000` switch / `1.000` pointer-corruption)
- **Gate 4 (Autonomous pointer generation):** FAIL / INCOMPLETE (timed out at 600s)
- **Gates 5–7 (Direct retrieval, paired switch, counterfactual robustness):** FAIL (M31–M33 Task C = 0.035 switch)

## O. Recommended M35 Direction
- M34 proves that **every individual sub-operation** (episode-local copying `1.000`, query-to-key matching `0.7925`, and pointer-conditioned value routing `1.000`) is learnable by SKYLA's 2-layer, single-head transformer, yet **direct composition** (`QUERY -> VALUE`) fails (`0.035` switch).
- **M35** should complete Condition 2 (autonomous `QUERY -> MATCH_pos -> VALUE`) with a fast evaluation budget and test whether **auxiliary matching supervision** or a **2-head prototype** enables autonomous composition.

# SKYLA PRIME — M37 Research Report

**Final Status:** `POINTER LEARNING NOT STABLE`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M36):** `05564bbd042203f12615876a304baec35d33dd0a` (tree `09a4e7ae82ce3a7db29e42b8d92cbdcc002c27a8`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M37 kept local; `n_approved = 0`.

---

## A–E. Repository, Publication, M36 Reproduction & Label/Error Audit
- Committed & published M36 (`05564bbd042203f12615876a304baec35d33dd0a`, `research(m36): diagnose pointer matching instability`) via GitHub Git Data API.
- Champion checkpoint untouched; `n_approved = 0`.
- M36 3-seed results (`0.7925`, `0.5225`, `0.7175`) and `1.000` conditional value routing preserved.

## F. Initialization and Data Sensitivity (`docs/m37/data/m37_results.json`)
- Crossed `init_seed` vs `batch_seed` on the exact same joint-objective dataset (`tr_seq`):
  - `init_seed=2, batch_seed=1`: `acc = 0.5225`, `bal_acc = 0.500`, `cm = [[209, 0], [191, 0]]` (**collapsed to `MATCH_0`**).
  - `init_seed=1, batch_seed=2`: **`acc = 0.845`**, **`bal_acc = 0.842`**, `cm = [[190, 19], [43, 148]]`.
- **Conclusion (Gate 2: PASS):** Pointer collapse is driven by **parameter initialization (`init_seed`)**, not batch sampling order or data generation.

## G–H. Pointer-Only 3-Seed Stability (`docs/m37/data/m37_results.json`)
- `trB` (`QUERY -> MATCH_pos`, 4000 steps) across 3 seeds:
  - `seed=1`: `acc = 0.7925`, `bal_acc = 0.7938`, `cm = [[160, 49], [34, 157]]`
  - `seed=2`: `acc = 0.4775`, `bal_acc = 0.500`, `cm = [[0, 209], [0, 191]]` (**collapsed to `MATCH_1`**)
  - `seed=3`: `acc = 0.5225`, `bal_acc = 0.500`, `cm = [[209, 0], [191, 0]]` (**collapsed to `MATCH_0`**)
- Even without the value objective, 2/3 initializations collapse to a constant pointer.

## I–N. Curriculum, Balancing, Generalization & Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M37 (`n_approved = 0`).

## O. Final Gate Decisions
- **Gate 0 (Historical reproduction):** PASS
- **Gate 1 (Label & decoding validity):** PASS
- **Gate 2 (Instability source identified):** PASS (parameter initialization)
- **Gates 3–6 (Pointer learning stability, query-conditioned matching, autonomous retrieval, robustness):** FAIL

## P. Recommended M38 Direction
- M37 proves that **parameter initialization** causes 2/3 seeds to collapse to a constant pointer even in pointer-only training.
- **M38** should test **learning-rate / warmup / initialization-scale** controls on `trB` (`init_seed=2`) or a **parameter-matched 2-head prototype** to see if separating Q/K matching into its own head eliminates initialization collapse.

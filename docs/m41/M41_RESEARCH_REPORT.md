# SKYLA PRIME — M41 Research Report

**Final Status:** `POINTER REPRESENTATION NOT SEPARABLE`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M40):** `d12e92268a7c5a909c9fe21a2af9b336e423c100` (tree `bc04f5a3ec2ab687e3b9edc36003fb987fd87e27`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M41 kept local; `n_approved = 0`.

---

## A–C. Repository, Publication & M40 Reproduction
- Committed & published M40 (`d12e92268a7c5a909c9fe21a2af9b336e423c100`, `research(m40): document pointer collapse and learning-rate sensitivity`) via GitHub Git Data API.
- Champion checkpoint untouched; `n_approved = 0`.
- Trapped `init_seed=3, lr=0.05, 4000 steps` reproduced (`train_loss = 1.2649`, `test_acc = 0.5225`, `bal_acc = 0.500`).

## D–E. Pointer-Logit Separability & Validation-Only Calibration (`docs/m41/data/m41_results.json`, `tests/m41/run_m41_suite.py`)
- Extracted `margin = logit(MATCH_0) - logit(MATCH_1)` on `val` (`n=400, seed=555`) and `test` (`n=400, seed=777`):
  - `mean_margin(MATCH_0) = +5.2726 ± 0.0756`
  - `mean_margin(MATCH_1) = +5.2574 ± 0.0925`
  - `val_auroc = 0.5377`, **`test_auroc = 0.5424`** (near-chance overlap).
- **Validation-only calibration (`val_best_thresh = +5.2102`):**
  - `test_at_argmax_0`: `acc = 0.5225`, `bal_acc = 0.5000` (`r0 = 1.000, r1 = 0.000`)
  - `test_at_val_thresh`: `acc = 0.5350`, **`bal_acc = 0.5262`** (`r0 = 0.722, r1 = 0.330`).
- **Conclusion (Gates 1 & 2: PASS; Gate 3: FAIL):** The trapped seed has a `+5.26` global output offset, **and** its underlying logit distributions completely overlap (`AUROC = 0.542`). Calibration cannot rescue it because the query-key matching representation itself is not separable.

## F–L. Representation, Causal, Optimization & Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M41 (`n_approved = 0`).

## M. Final Gate Decisions
- **Gate 0 (Historical reproduction):** PASS
- **Gate 1 (Score separability understood):** PASS (`AUROC = 0.5424`)
- **Gate 2 (Decision vs representation distinguished):** PASS (overlapping distributions -> representation failure, not mere output offset)
- **Gates 3–6 (Calibration transfer, stable 3-seed pointer learning, autonomous retrieval, counterfactuals):** FAIL

## N. Recommended M42 Direction
- M41 closes the remaining diagnostic question: trapped seeds fail to form separable query-key representations (`AUROC = 0.542`), so neither duration (`M39`), learning rate (`M40`), nor output-threshold calibration (`M41`) can rescue them in the 2-layer, single-head architecture.
- **M42** should run the controlled **parameter-matched 2-layer, 2-head prototype** on `trB` and `tr_seq` across Seeds 1, 2, 3 to test whether separating attention roles into 2 heads eliminates representation collapse.

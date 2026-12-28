# SKYLA PRIME — M40 Research Report

**Final Status:** `TRANSIENT COLLAPSE REPRODUCED`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M39):** `14a85b5faca24037c80ad3f18be31725b8be02c4` (tree `b06b8bcb93860634aec4a1d5be41538ed5efe670`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M40 kept local; `n_approved = 0`.

---

## A–D. Repository, Publication, Seed Provenance & Canonical Setup
- Committed & published M39 (`14a85b5faca24037c80ad3f18be31725b8be02c4`, `research(m39): document pointer recovery dynamics`) via GitHub Git Data API.
- Champion checkpoint untouched; `n_approved = 0`.
- **M36 vs M39 Seed 2 discrepancy reconciled:** M36 Seed 2 (`MATCH_0` collapse) trained on the joint objective (`tr_seq = trB + tr_ptr`), whereas M39 Seed 2 (`MATCH_1` collapse at 4k, `0.8325` recovery at 8k) trained on the pointer-only objective (`trB`).

## E–J. Learning-Rate Intervention on Trapped Seed 3 (`docs/m40/data/m40_results.json`, `tests/m40/run_m40_suite.py`)
- Tested `lr in {0.02, 0.10}` on trapped `init_seed=3` (`trB`, 4000 steps) alongside M39's `lr=0.05`:
  - `lr=0.02`: `acc = 0.525`, `bal_acc = 0.5055`, `cm = [[196, 13], [177, 14]]`, `loss = 0.6416` (**trapped**).
  - `lr=0.05` (M39): `acc = 0.5225`, `bal_acc = 0.500`, `cm = [[209, 0], [191, 0]]` at 4k and 8k (**trapped**).
  - `lr=0.10`: `acc = 0.5225`, `bal_acc = 0.500`, `cm = [[209, 0], [191, 0]]`, `loss = 0.8779` (**trapped**).
- **Conclusion:** Neither extending training (4k -> 8k) nor varying learning rate (`0.02`–`0.10`) rescues `init_seed=3` from the constant-class attractor.

## K–M. Autonomous Retrieval, Statistics & Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M40 (`n_approved = 0`).

## N. Final Gate Decisions
- **Gate 0 (Historical reproducibility):** PASS
- **Gate 1 (Canonical experiment integrity):** PASS
- **Gate 2 (Recovery trajectories reproduced):** PASS
- **Gate 3 (Recovery mechanism characterized):** PARTIAL (attractor & LR-invariance characterized)
- **Gates 4–6 (Stable 3-seed pointer-only learning, autonomous retrieval, robustness):** FAIL (`init_seed=3` trapped across all LRs and durations)

## O. Recommended M41 Direction
- M40 exhausts duration (`4k–8k`) and learning-rate (`0.02–0.10`) controls on SKYLA's 2-layer, **single-head** architecture: `init_seed=3` remains permanently trapped in the constant-class attractor.
- **M41** is now justified in running the controlled architectural diagnostic: compare the 2-layer, **1-head** model against a **parameter-matched 2-layer, 2-head prototype** on `trB` and `tr_seq` across Seeds 1, 2, 3.

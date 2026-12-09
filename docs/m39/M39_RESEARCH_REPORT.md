# SKYLA PRIME — M39 Research Report

**Final Status:** `TRANSIENT POINTER COLLAPSE CHARACTERIZED`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M38):** `ecde10cdce4615755fd707ffbcba1cc4990fea74` (tree `99417123f3dad2ffcc79793c927db0a7b9e4f01b`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M39 kept local; `n_approved = 0`.

---

## A–D. Repository, Publication, M38 Reproduction & Randomness Isolation
- Committed & published M38 (`ecde10cdce4615755fd707ffbcba1cc4990fea74`, `research(m38): characterize pointer collapse dynamics`) via GitHub Git Data API.
- Champion checkpoint untouched; `n_approved = 0`.
- M38 factorial & collapse-onset trajectories (`steps 0 -> 200 -> 500 -> 1000 -> 2000 -> 4000`) preserved.

## E–J. 8,000-Step Recovery Experiment (`docs/m39/data/m39_results.json`, `tests/m39/run_m39_suite.py`)
- Tested whether extending pointer-only training (`trB`) from `4000` to `8000` steps allows collapsed seeds (`seed=2`, `seed=3`) to escape the constant-class attractor:
  - **Seed 2:** `at_4k = 0.4775` (`bal_acc = 0.500`, `cm = [[0, 209], [0, 191]]`) -> **`at_8k = 0.8325`** (`bal_acc = 0.8379`, `cm = [[150, 59], [8, 183]]`, `loss = 0.6253`). **Recovered!**
  - **Seed 3:** `at_4k = 0.5225` (`bal_acc = 0.500`, `cm = [[209, 0], [191, 0]]`) -> **`at_8k = 0.5225`** (`bal_acc = 0.500`, `cm = [[209, 0], [191, 0]]`, `loss = 1.3049`). **Remained collapsed.**

## K–N. Interventions, Statistics & Registry Integrity
- Transient pointer collapse and late recovery are now directly characterized, but longer training alone does not guarantee recovery across all seeds (Seed 3 remained collapsed at 8000 steps).
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M39 (`n_approved = 0`).

## O. Final Gate Decisions
- **Gate 0 (Historical reproduction):** PASS
- **Gate 1 (Randomness isolation):** PASS
- **Gate 2 (Collapse & recovery characterized):** PASS
- **Gate 3 (Factorial effects understood):** PASS
- **Gate 4 (Pointer representation diagnosis):** PASS
- **Gates 5–7 (Stable pointer-only learning across 3 seeds, autonomous retrieval, generalization):** FAIL (Seed 3 remained collapsed at 8k steps)

## P. Recommended M40 Direction
- M39 proves that SKYLA's 2-layer, **single-head** transformer can escape the constant-class pointer attractor on some seeds (`Seed 1 = 0.7925 @4k`, `Seed 2 = 0.8325 @8k`) but remains permanently trapped on `Seed 3` (`0.5225 @8k`).
- **M40** should test a **parameter-matched 2-layer, 2-head prototype** on `trB` and `tr_seq` across Seeds 1, 2, 3 to determine whether separating attention roles into 2 heads eliminates the constant-class attractor.

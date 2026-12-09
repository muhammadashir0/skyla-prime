# SKYLA PRIME — M32 Research Report

**Final Status:** `FIXED-MAP MEMORIZATION ONLY`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M30–M31):** `216f29ad33bb775098ed00444b8bc95b0effc865` (tree `6b8a3de2204d30b541994136c3192e68a65bff4b`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M32 kept local; `n_approved = 0`.

---

## A. Repository and Publication State
- Verified branch `arena/2a497c0e-skyla-prime` at `216f29ad33bb775098ed00444b8bc95b0effc865`.

## B. M30–M31 GitHub Synchronization
- Committed M30 & M31 (`research(m30-m31): document episode-local retrieval results`, `216f29ad33bb775098ed00444b8bc95b0effc865`) and published via GitHub Git Data API (non-forced fast-forward).

## C. Regression Tests
- M24–M29 suite: 90 passed; champion untouched; `n_approved = 0`.

## D. Full M31 Training Evaluation (`docs/m32/data/m32_results.json`)
- `full_3000 = 0.4847`, `first_400 = 0.4475`, `test_400 = 0.4225`.
- Confirms `tr[:400]` was representative. **Gate 1: PASS.**

## E–G. Oracle, Serialization & Training-Path Audit
- Executable oracle achieves `1.000` on both `tr31` and `te31`. **Gate 0: PASS.**

## H–J. Minimal Episodic Task Ladder & Sequence Representation Comparison
- **Fixed-Key `{10, 11}` Episode-Local (Interleaved `K1 V1 K2 V2 QUERY K1`):** `mode1_acc = 0.410`, `mode2_cand_acc = 0.465`, `mode2_both_correct_switch = 0.005` (`train_loss = 1.605`).
- **Fixed-Key `{10, 11}` Episode-Local (Grouped `K1 K2 V1 V2 QUERY K1`):** `mode1_acc = 0.400`, `mode2_cand_acc = 0.4575`, `mode2_both_correct_switch = 0.000` (`train_loss = 1.473`).
- Even with fixed keys and no distractors, SKYLA's 2-layer, single-head transformer cannot route episode-local values. **Gates 3–7: FAIL.**

## K–N. Dynamics, Counterfactuals, Statistics & Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M32 (`n_approved = 0`).

## O. Final Gate Decisions
- **Gate 0 (Benchmark & oracle validity):** PASS
- **Gate 1 (Full training measurement):** PASS
- **Gate 2 (Single-association episodic copying):** PASS (M30 Exp 1)
- **Gates 3–7 (Two-association fit, query-switching, generalization, robustness, 4-assoc):** FAIL

## P. Recommended M33 Direction
- M32 eliminates sampling bias, oracle/supervision bugs, key-identity randomization, and serialization format as causes: the 2-layer, **single-head** transformer fails even on fixed-key `{10, 11}` episode-local routing (`0.465` candidate acc, `0.005` query-switch).
- **M33** should run the controlled **parameter-matched 2-layer, 2-head prototype** on `exp3_fixed_key_interleaved` and `m31` to test whether multi-head attention resolves the architectural bottleneck.

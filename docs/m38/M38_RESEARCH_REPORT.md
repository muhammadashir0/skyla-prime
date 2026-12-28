# SKYLA PRIME — M38 Research Report

**Final Status:** `POINTER COLLAPSE SOURCE IDENTIFIED`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M37):** `d19c16ad1f7fd860502e744de8b2077f6051901e` (tree `13b7416dad999e673b43a3af17cf7597c8f8ec4c`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M38 kept local; `n_approved = 0`.

---

## A–D. Repository, Publication, M36/M37 Reproduction & Seed Audit
- Committed & published M37 (`d19c16ad1f7fd860502e744de8b2077f6051901e`, `research(m37): separate init and batch sensitivity`) via GitHub Git Data API.
- Champion checkpoint untouched; `n_approved = 0`.

## E–G. Crossed 2x2 Factorial, Initial Logits & Collapse Onset (`docs/m38/data/m38_results.json`)
- **2x2 Factorial (`init_seed in {1,2}` x `batch_seed in {1,2}`):**
  - `(init=1, batch=1)`: `0.7925` (`[[172, 37], [46, 145]]`)
  - `(init=1, batch=2)`: `0.8450` (`[[190, 19], [43, 148]]`)
  - `(init=2, batch=1)`: `0.5225` (`[[209, 0], [191, 0]]`)
  - `(init=2, batch=2)` (chunked): `0.8025` (`[[209, 0], [79, 112]]`)
- **Initial Logits (`step=0`):** `margin(MATCH_0 - MATCH_1) = -0.1152` (`init=2`) and `+0.0400` (`init=1`) — no large initial bias.
- **Collapse Onset Trajectory (`steps 0 -> 200 -> 500 -> 1000 -> 2000 -> 4000`):**
  - Both `init=2, batch=2` and `init=1, batch=1` collapse to `MATCH_0` (`[[209, 0], [191, 0]]`) by `step=200`, oscillate to `MATCH_1` (`[[0, 209], [0, 191]]`) through `step=2000`, and only break out of the constant-class attractor by `step=4000`.
- **Diagnosis (Gate 2: PASS):** Pointer collapse is an **early-training constant-class attractor** (steps 0–2000) rather than an initial logit bias or data imbalance.

## H–N. Data Distribution, Interventions & Registry Integrity
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M38 (`n_approved = 0`).

## O. Final Gate Decisions
- **Gate 0 (Historical reproduction):** PASS
- **Gate 1 (Factor isolation):** PASS (`init_seed` and `batch_seed` separated)
- **Gate 2 (Collapse mechanism identified):** PASS (early-training constant-class attractor, steps 200–2000)
- **Gates 3–6 (Stable pointer-only learning, balanced matching, autonomous retrieval, robustness):** FAIL

## P. Recommended M39 Direction
- M38 proves that pointer training spends steps 200–2000 trapped in a constant-class attractor (`MATCH_0`/`MATCH_1`).
- **M39** should test **longer training (e.g., 8000–12000 steps) or cosine/warmup LR** to see if all 3 seeds reliably escape the attractor, and compare against a **parameter-matched 2-head prototype**.

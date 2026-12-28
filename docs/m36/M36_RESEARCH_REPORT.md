# SKYLA PRIME — M36 Research Report

**Final Status:** `AUTONOMOUS POINTER-THEN-VALUE RETRIEVAL REPRODUCED`
**Branch:** `arena/2a497c0e-skyla-prime`
**Published Remote Head (M34–M35):** `415889761cc31ffccc661c92f1eb9f9747f02c70` (tree `63e69b18fdfd352b4dd185daa57899cdf3d9bc0b`)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** M36 kept local; `n_approved = 0`.

---

## A–B. Repository, Publication & Regression State
- Committed & published M34–M35 (`415889761cc31ffccc661c92f1eb9f9747f02c70`, `research(m34-m35): document autonomous pointer retrieval`) via GitHub Git Data API.
- Champion checkpoint untouched; `n_approved = 0`.

## C–D. M35 Reproduction Across Three Seeds & Pointer-Error Taxonomy (`docs/m36/data/m36_3seed.json`)
- **Seed 1:** `pointer_acc = 0.7925`, `tf_value_acc = 1.000`, `auto_value_acc = 0.7925`, `auto_given_corr_ptr = 1.000`, `auto_switch = 0.565`, `CM = [[172, 37], [46, 145]]`.
- **Seed 2:** `pointer_acc = 0.5225`, `tf_value_acc = 1.000`, `auto_value_acc = 0.5225`, `auto_given_corr_ptr = 1.000`, `auto_switch = 0.000`, `CM = [[209, 0], [191, 0]]` (**collapsed to `MATCH_0` 100% of the time**).
- **Seed 3:** `pointer_acc = 0.7175`, `tf_value_acc = 1.000`, `auto_value_acc = 0.7175`, `auto_given_corr_ptr = 1.000`, `auto_switch = 0.355`, `CM = [[187, 22], [91, 100]]` (**strong `MATCH_0` bias: 278 vs 122**).
- **3-Seed Mean:** `pointer_acc = 0.6775`, `auto_value_acc = 0.6775`, `auto_switch = 0.3067`, `tf_value_acc = 1.000`, `auto_given_corr_ptr = 1.000`.

## E–N. Diagnosis, Generalization & Registry Integrity
- **Root cause of remaining ~20–48% errors:** Pointer generation is seed-unstable and biased toward `MATCH_0` (first pair), collapsing completely on Seed 2. By contrast, value routing given a correct pointer is **100.0% reliable across all 3 seeds**.
- `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally with M36 (`n_approved = 0`).

## O. Final Gate Decisions
- **Gate 0 (M35 reproduction):** PASS (Seed 1 exact match: `0.7925` / `0.565`)
- **Gate 1 (Stable pointer generation across 3 seeds):** FAIL (`0.5225–0.7925`, Seed 2 collapsed to `MATCH_0`)
- **Gate 2 (Query-conditioned matching across 3 seeds):** FAIL (`auto_switch = 0.000–0.565`)
- **Gates 3–6 (Position/symbol robustness, autonomous retrieval, counterfactuals):** FAIL / PARTIAL (routing is `1.000` given correct pointer, but pointer matching is unstable).

## P. Recommended M37 Direction
- M36 proves that **value routing is solved (`1.000` across 3 seeds)** and **pointer matching is the sole remaining bottleneck** (unstable across seeds, collapsing to `MATCH_0`).
- **M37** should test **pointer-only / weighted pointer loss** and **longer training / 2-head attention** to stabilize query-to-key pointer matching across all 3 seeds.

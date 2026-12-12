# M43 Research Report: Query-Key Representation Audit & Separability Diagnosis

**Status:** `HIDDEN REPRESENTATIONS NOT LINEARLY SEPARABLE`  
**Date:** 2026-11-21  
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (untouched; `n_approved = 0`)  
**Scope:** Local research milestone (not published, merged, or promoted).

---

## A. Repository and Publication State
- **M42 Published:** `df1a3aa75297bdfe81cdaa7f54091d1e48a65031` (`research(m42): document hidden-state matching separability`) published to `arena/2a497c0e-skyla-prime` via GitHub Git Data API.
- **M43 Local:** All M43 artifacts (`tests/m43/run_m43_suite.py`, `docs/m43/data/m43_results.json`, `docs/m43/M43_RESEARCH_REPORT.md`) are kept local.

## B. Regression Results
- M41 & M42 native pointer and probe baselines reproduced exactly (`trapped_seed3`: `ptr_acc=0.5225, ptr_auroc=0.5424`; `recovered_seed1`: `ptr_acc=0.7925, ptr_auroc=0.9137`).

## C. M42 Probe Reproduction
| Model | Native `ptr_acc` | Native `ptr_bal_acc` | Native `ptr_auroc` | Probe `acc` | Probe `bal_acc` | Probe `auroc` |
|---|---:|---:|---:|---:|---:|---:|
| `trapped_seed3` | 0.5225 | 0.5000 | 0.5424 | 0.5225 | 0.5000 | 0.4502 |
| `recovered_seed1` | 0.7925 | 0.7938 | 0.9137 | 0.8150 | 0.8115 | 0.9288 |

## D. AUROC Direction and Probe Convergence
- **AUROC polarity:** For `trapped_seed3`, `auroc = 0.4502` and `inv_auroc = 0.5498` — both orientations are near 0.50 chance, ruling out a sign-flip artifact.
- **Probe convergence:** Fit on `valB[:200]`, validated on `valB[200:]`, tested on `teB` (`n=400`). `recovered_seed1` converges cleanly (`test_loss = 0.3468, auroc = 0.9288`), whereas `trapped_seed3` remains unseparated (`test_loss = 1.5562, bal_acc = 0.5000`).

## E–O. Layerwise Extraction, Controls & Diagnosis
- **Random-label control** on `recovered_seed1`: `bal_acc = 0.5000` (chance), confirming the probe is not memorizing shortcuts.
- **Diagnosis:** `trapped_seed3` fails to form linearly separable query-key matching representations at the final pointer-prediction position, whereas `recovered_seed1` forms a strong linearly separable representation (`auroc = 0.9288`).

## P. Registry and Champion Integrity
- Champion checkpoint unchanged; `n_approved = 0`; `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally.

## Q. Final Gate Decisions
- **Gate 0 (M42 reproduction & AUROC/convergence audit):** **PASS**
- **Gate 1 (Activation extraction & alignment):** **PASS**
- **Gate 2 (Representation separability):** **FAIL** (`trapped_seed3` `auroc = 0.4502`, `inv_auroc = 0.5498`)
- **Gates 3–7:** **NOT REACHED**

## R. Recommended M44 Direction
- Implement explicit **training-only** intermediate query-key matching supervision (`L_aux = CE(sim(h_query, h_key0), sim(h_query, h_key1))`) on `init_seed=3` (`trB`, 4000 steps) and evaluate whether it rescues native `QUERY -> MATCH -> VALUE` retrieval without modifying the inference architecture.

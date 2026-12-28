# M44 Research Report: Position-Wise & Relational Query-Key Separability

**Status:** `NO MATCHING INFORMATION DETECTED`  
**Date:** 2026-11-21  
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (untouched; `n_approved = 0`)  
**Scope:** Local research milestone (not published, merged, or promoted).

---

## A. Repository and Publication State
- **M43 Published:** `020efeb5b1e6bb2dd5ac9bcaab859f5beaaf9b42` (`research(m43): investigate hidden pointer representations`) published to `arena/2a497c0e-skyla-prime` via GitHub Git Data API.
- **M44 Local:** `tests/m44/run_m44_suite.py`, `docs/m44/data/m44_results.json`, `docs/m44/M44_RESEARCH_REPORT.md` kept local.

## B–C. Regression & M43 Reproduction
- `trapped_seed3` `final_ptr` probe reproduces `auroc = 0.4502, bal_acc = 0.5000`; `recovered_seed1` `final_ptr` probe reproduces `auroc = 0.9288, bal_acc = 0.8115`.

## D. Architecture and Extraction Integrity
- Confirmed `NativeKernel(512, 64, 2, 24)`: 2-layer, 1-head causal transformer (`d=64, T=24, V=512`) with `ln1`, `Wqkv`, `Wout`, `ln2`, MLP (`4d`), `lnf`, and `Whead`.
- Extracted centered representations at `key0` (pos 1), `key1` (pos 4), `query` (pos -2), and `final_ptr` (pos -1) in a single forward pass per episode.

## E–G. Position-Wise Linear & Relational Separability (`docs/m44/data/m44_results.json`)
| Model | `key0` AUROC | `key1` AUROC | `query` AUROC | `final_ptr` AUROC | `relational` AUROC |
|---|---:|---:|---:|---:|---:|
| `trapped_seed3` | 0.4836 | 0.4791 | 0.4791 | 0.4502 | 0.4772 |
| `recovered_seed1` | 0.4575 | 0.4645 | 0.4645 | **0.9288** | 0.4669 |

- **Key finding:** In `trapped_seed3`, no position (`key0`, `key1`, `query`, `final_ptr`) and no relational feature (`(q-k0)^2 - (q-k1)^2`) carries matching information (`bal_acc = 0.5000` everywhere). In `recovered_seed1`, matching information emerges specifically at `final_ptr` (`auroc = 0.9288`) via causal attention over the context.

## H–O. Governance & Statistical Summary
- Champion unchanged; `n_approved = 0`; `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated locally.

## P. Final Gate Decisions
- **Gate 0 (M43 reproduction):** **PASS**
- **Gate 1 (Extraction integrity):** **PASS**
- **Gate 2 (Layerwise/position separability):** **FAIL** (`trapped_seed3` has no matching information at any position; `recovered_seed1` succeeds only at `final_ptr`).
- **Gates 3–8:** **NOT REACHED**

## Q. Recommended M45 Direction
- Because `trapped_seed3` fails to form query-key matching at `final_ptr` under `QUERY -> MATCH` cross-entropy alone, test **training-only intermediate query-key matching supervision** on `init_seed=3` (`trB`, 4000 steps) to see if it induces `final_ptr` separability and rescues native `QUERY -> MATCH -> VALUE` retrieval.

# M42 Research Report: Hidden-State Separability & Frozen-Backbone Readout

**Status:** `HIDDEN REPRESENTATIONS NOT SEPARABLE`  
**Date:** 2026-11-21  
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (untouched; `n_approved = 0`)  
**Scope:** Local research milestone (not published, merged, or promoted).

---

## A. Executive Summary
M41 showed that the trapped `init_seed=3` model (`lr=0.05`, 4000 steps on `trB`) has both a `+5.26` logit bias toward `MATCH_0` and near-chance margin AUROC (`0.5424`). M42 tests whether query-to-key matching information is still present in the trapped model's frozen representation (an **Output-Readout Failure**) or whether the representation itself failed to encode the match (**Hidden-Representation Failure**). Training a frozen-backbone 2-class linear probe on `valB` (`n=400`) and evaluating on `teB` (`n=400`) yields **`probe_bal_acc = 0.5000` (`probe_auroc = 0.4562`)** for `trapped_seed3`, compared to **`probe_bal_acc = 0.8207` (`probe_auroc = 0.9288`)** for the `recovered_seed1` positive control. The failure is therefore a **Hidden-Representation Failure**, not an output-head readout failure.

## B. Gate Outcomes
| Gate | Description | Outcome |
|---|---|---|
| Gate 0 | Historical reproduction (M41 `fe62e1e4` published & verified) | **PASS** |
| Gate 1 | Frozen representations extracted (`trapped_seed3` & `recovered_seed1`) | **PASS** |
| Gate 2 | Representation separability identified | **FAIL** (`trapped_seed3` `probe_auroc = 0.4562`) |
| Gate 3–7 | Shortcut resistance, readout vs representation, causal, native pointer, autonomous | **NOT REACHED** (halted at Gate 2) |

## C. Experimental Setup
- **Models:** `NativeKernel(512, 64, 2, 24)` trained on `trB` (`n=3000`, `seed=10`) for `4000` steps (`batch=8, lr=0.05, mask="answer"`):
  - `trapped_seed3`: `init_seed=3` (final `train_loss = 1.2649`)
  - `recovered_seed1`: `init_seed=1` (final `train_loss = 0.6599`, positive control)
- **Probe:** 2-class logistic regression (`steps=300, lr=0.05, L2=1e-4`) fit on centered 512-dim final-position logits extracted from `valB` (`n=400, seed=555`, disjoint from `trB`) and evaluated on `teB` (`n=400, seed=777`, disjoint from `trB`).

## D. Quantitative Results (`docs/m42/data/m42_results.json`)
| Model | `train_loss` | `probe_acc` | `probe_bal_acc` | `probe_auroc` | Confusion Matrix (`[[TP, FN], [FP, TN]]`) |
|---|---:|---:|---:|---:|---|
| `trapped_seed3` | 1.2649 | 0.5225 | 0.5000 | 0.4562 | `[[209, 0], [191, 0]]` |
| `recovered_seed1` | 0.6599 | 0.8225 | 0.8207 | 0.9288 | `[[180, 29], [42, 149]]` |

## E. Diagnosis: Output-Readout vs Hidden-Representation Failure
Because `logits = h @ Whead.T`, any linear readout of the 64-dim hidden state `h` is contained in the span of the 512-dim logits. The positive control (`recovered_seed1`) confirms that the linear probe cleanly recovers `MATCH_0` vs `MATCH_1` (`probe_auroc = 0.9288`). In `trapped_seed3`, the probe collapses to predicting `MATCH_0` for all 400 test episodes (`probe_bal_acc = 0.5000, probe_auroc = 0.4562`). Thus, no linearly separable query-to-key matching signal exists in `trapped_seed3`'s final representation.

## F–P. Governance, Artifacts & Next Steps
- **F. Champion & Registry:** Champion unchanged; `n_approved = 0`.
- **G. Architecture Changes:** None (not authorized).
- **H. Publication Status:** M41 (`fe62e1e4`) published to `arena/2a497c0e-skyla-prime`; M42 kept local.
- **I. Artifacts:** `tests/m42/run_m42_suite.py`, `docs/m42/data/m42_results.json`, `docs/m42/M42_RESEARCH_REPORT.md`.
- **J–P. Conclusion:** Trapped pointer collapse (`init_seed=3`) is a **hidden-representation failure** where the backbone never forms a separable query-key match representation, rather than a miscalibrated output head.

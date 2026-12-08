# SKYLA PRIME — M26 Research Report

**Final Status:** `PREVIOUS-TOKEN SELECTION DEMONSTRATED`
**Branch:** `arena/2a497c0e-skyla-prime` (local HEAD `3b91bee1`, tree `349ebfb4`, plus uncommitted M26 work)
**Champion:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (224,320 params, untouched)
**Publication / Promotion:** None (`n_approved = 0`).

---

## A. Repository and Model Preflight
- Verified branch `arena/2a497c0e-skyla-prime`, local HEAD `3b91bee1` (M25 reconciliation), remote PR head `b592863f8`, archive tag `archive/m21-pre-m25` (`0512758df`).
- Confirmed `n_approved = 0` and champion checkpoint intact (224,320 params, `d=64`, `L=3`, `T=128`).
- Re-ran M24/M25 suites after patches: 67 passed.

## B. Architecture and Training-Path Audit
- **Model:** `NativeKernel(512, 64, 2, 24)` (166,528 params for `ctx=24`; `d=64, L=2`).
- **Attention:** `Wqkv (192, 64)` fused Q/K/V, **single head** (no head axis), causal mask `s <= t` confirmed in `skyla/native/kernels/skyla_native.c` (lines 445/457/647/657/659), max-subtracted `softmax_inplace`.
- **FFN & Embeddings:** `W1 (256, 64)`, `W2 (64, 256)` (4x FFN), learned absolute `pos_emb`, `lnf` -> `Whead (512, 64)`.
- **Training path:** `episode_train.train_episodes(..., mask="answer")` supervises only the answer position (distinct from `train_kernel.train()`, which never passes `loss_weights`).
- **Kernel fix:** Added `ValueError` guards in `skyla/native/kernel.py` `forward`/`backward` when `len(tokens) > self.T` (preceding `_pending` cache check in `backward`).

## C. Benchmark Validity (Gate 0)
- `tests/m26/tasks_v1.py` + `tests/m26/test_m26_tasks.py` (23 tests passing).
- Patched `tests/m25/retrieval_v2.py` from `hash(split)` to `zlib.crc32(split.encode())` for cross-process reproducibility (`588f3fc6134c8002`).
- Measured empirical baselines (n=600, seed 777):
  - **A_identity:** uniform 0.125, best fixed slot 1.000 @1 (by construction), n-gram5 1.000.
  - **B_previous:** uniform 0.083, best fixed slot 0.303 @3, n-gram5 0.309.
  - **C_induction:** uniform 0.021, best fixed slot 0.111 @6, n-gram5 0.025.
  - **D_binding (held):** uniform 0.500, best fixed slot 0.512 @3, n-gram5 0.615.

## D. Copying Task Results (Gate 1)
- Direct training (`d=64, L=2, ctx=24, batch=8, lr=0.05, 4000 steps, seed=1`): held-out accuracy **1.000** (`train_loss = 0.000`, `prob = 1.000`).
- Counterfactual flip rate (n=400): **0.878**.
- **Gate 1: PASS.**

## E. Previous-Token Selection Results (Gate 2)
- Direct training (`4000 steps, seed=1`): held-out accuracy **1.000** (`train_loss = 0.000`, `prob = 1.000`), far above strongest baseline (n-gram5 0.309).
- Counterfactual flip rate (n=400, changing only `t_{m-1}`): **0.915**.
- Earlier-token perturbation accuracy (n=400, changing `t_0`): **1.000**.
- **Gate 2: PASS.**

## F. Induction Task Results (Gate 3)
- Direct training (`4000 steps`): held-out **0.018** (`train_loss = 3.654`, `prob = 0.024`, uniform 0.021).
- Direct training (`10000 steps`, equal-total-compute control): held-out **0.150** (barely above best fixed-slot 0.111).
- **Gate 3: FAIL.**

## G. Curriculum versus Direct Training
- Pilot (`500 steps/stage`, `docs/m26/data/phaseC_curriculum_pilot.json`): all arms under-trained (C <= 0.058, D <= 0.203).
- Primary controlled comparison (`docs/m26/data/phaseC_curriculum2.json`, `d=64, L=2, ctx=24, batch=8, lr=0.05, seed=1`):
  - `curr` (`A x2500 -> B x2500 -> C x4000 -> D x4000`):
    - After A: A=1.000, B=0.177, C=0.030, D=0.000
    - After B: A=1.000, B=1.000, C=0.037, D=0.000
    - After C (9000 total, 4000 target): A=0.735, B=0.292, **C=0.095**, D=0.000
    - After D (13000 total, 4000 target): A=0.000, B=0.000, C=0.000, **D=0.145**
  - Equal-target-exposure direct (4000 steps): C=0.018, D=0.085.
  - Equal-total-compute direct (10000 steps): **C=0.150**, D=0.070.
- **Conclusion:** Staging A->B->C->D does **not** enable induction (0.095 < best fixed-slot 0.111, and < direct 10k 0.150) or contextual binding retrieval (0.145 << uniform 0.500).

## H. Q/K Gradient Dynamics
- Measured in `docs/m26/data/phaseE_gradients.json` (seeds 1 & 2, Task D, 600 steps) using `rms(g) / rms(W)` (`relative_update`) and step-to-step gradient cosine (`dir_cos`):
  - **Seed 1:** `l1.Q` `rel_update = 5.04e-05` vs `l0.Q = 7.77e-03` and `l1.V = 2.56e-02` (154.2x smaller), but `dir_cos = 0.585` vs `0.052–0.131` -> predeclared starvation criterion **NOT SUPPORTED**.
  - **Seed 2:** `l1.Q` `rel_update = 1.43e-03` vs `l1.V = 2.19e-02` (15.3x smaller), `dir_cos = -0.014` -> **SUPPORTED**.
- **Conclusion:** Layer-1 Q/K relative updates are genuinely 15–154x smaller than layer-0 Q/K and layer-1 V even after parameter-count and scale normalization, though direction-stability varies by seed.

## I. Causal Mechanism Evidence
- `docs/m26/data/phaseD_mechanism.json`:
  - Task A: `heldout_acc = 1.000`, `counterfactual_flip_rate = 0.878`.
  - Task B: `heldout_acc = 1.000`, `counterfactual_flip_rate = 0.915`, `earlier_token_perturbation_acc = 1.000`.
- Confirms SKYLA's single-head 2-layer transformer learns a genuine local previous-token selection mechanism, invariant to earlier-context perturbations.

## J. Contextual Binding Generalization (Gate 4)
- Task D held-out accuracy: **0.085** (direct 4k), **0.070** (direct 10k), **0.145** (curriculum after D) — all far below uniform chance (0.500) and n-gram5 (0.615).
- **Gate 4: FAIL.** (3-seed expansion not justified.)

## K. Statistical Results and Limitations
- Single-seed primary comparisons (n=400 eval) were sufficient to falsify Gates 3 and 4, as performance remained at or below shortcut/chance floors.
- Limitations: single-seed on curriculum/direct; 3-seed expansion omitted per resource-conservation rule once Gate 3/4 failed clearly.

## L. Tests and Repository Integrity
- `pytest tests/m24 tests/m25 tests/m26`: **90 passed** (67 M24/M25 + 23 M26 Gate 0).
- Champion checkpoint untouched; no push, merge, or promotion performed.

## M. Gate Decisions
- **Gate 0 (Benchmark validity):** PASS
- **Gate 1 (Copying):** PASS
- **Gate 2 (Previous-token selection):** PASS
- **Gate 3 (Induction):** FAIL
- **Gate 4 (Contextual binding generalization):** FAIL

## N. Recommended M27 Direction
- SKYLA's single-head 2-layer transformer reliably learns identity copying and local previous-token selection, but fails to form longer-range induction or key-value binding retrieval even with a staged curriculum.
- M27 should test controlled architectural hypotheses (e.g., whether multi-head attention or relative positional encoding enables induction `A B ... A -> B` on this exact `tasks_v1` benchmark) one variable at a time.

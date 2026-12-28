# M63-R Research Workspace Recovery & Integrity Report

**Final Decision:** `RESEARCH_BASELINE_ONLY_RECOVERED`  
**Date:** 2026-11-21  
**Original Workspace:** `/home/user/skyla-prime` (`HEAD` at `cb4cfce02c65f7085c7e42beb40361f8d3ac1331`, preserved untouched)  
**Recovery Worktree:** `/tmp/skyla-recovery` (detached `HEAD` at `913ca45e272595bc0312b835196d28826379c1b1`)

---

## 1. Recovery Summary
- **Published Research Baseline (`913ca45e272595bc0312b835196d28826379c1b1`):** Recovered from `origin/arena/2a497c0e-skyla-prime` into `/tmp/skyla-recovery`.
- **Native Kernel Verification:** `NativeKernel(512, 64, 2, 24)` compiled and executed cleanly in `/tmp/skyla-recovery` with `PARAM_COUNT = 167680`.
- **Champion Integrity:** `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` (`1,238` bytes) verified intact; `n_approved = 0`.
- **Unpublished Local Artifacts (`M45–M62`, `docs/frontier/`):** `NOT_RECOVERED` (these were local/uncommitted in the previous sandbox and are not present in `origin/arena/2a497c0e-skyla-prime` or `/home/user/` or `/tmp/`).

## 2. Authorization Status
Per M63-R rules (*"Only `RESEARCH_WORKSPACE_RECOVERED` authorizes proceeding to M63"*), **M63 remains blocked** until the user either provides/restores the local M45–M62 artifacts or authorizes proceeding from `913ca45e272595bc0312b835196d28826379c1b1`.

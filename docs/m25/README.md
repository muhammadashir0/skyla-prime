# M25 — Recovery Bundle

Start with `M25_RESEARCH_REPORT.md`. Final status: **BASIC LEARNING ONLY**.

| file | contents |
|---|---|
| `M25_RESEARCH_REPORT.md` | all deliverables, sections A–M, gate decisions |
| `M24_HISTORICAL_CORRECTION.md` | what M24's retrieval numbers were, and why they are invalid |
| `benchmark_spec.md` | generator invariants, splits, baselines, counterfactual requirement |
| `RESULTS_LEDGER.md` | every result with split/config/seed/checkpoint/evaluator + validity class |

## Code

| path | role |
|---|---|
| `skyla/native/episode_train.py` | production-path episode trainer with the M24 mask; per-group gradient norms with Q/K/V split |
| `tests/m25/retrieval_v2.py` | generator + invariant checker + 5 splits + 6 baselines |
| `tests/m25/tasks.py` | graduated tasks T1a, T1b, T1c, T2 |
| `tests/m25/exp_phase_c.py` | mask × map pilot |
| `tests/m25/exp_phase_d.py` | counterfactual / permutation / distractor / corruption probes |
| `tests/m25/exp_final.py` | 12-run 3-seed paired confirmation |
| `tests/m25/test_benchmark_invariants.py` | 32 Gate 0 assertions |
| `tests/m25/test_production_path.py` | 8 tests: update-rule equivalence, mask liveness, Q/K/V split |

## Data

`data/phaseC_pilot.json`, `data/phaseC_3seed.json`, `data/phaseD_longrun.json`,
`data/phaseD_heldout_probe.json`.

**Note on the long run:** `phaseD_longrun.json` was produced before defect D4 was found, i.e. on
a split with binding overlap. Its 0.31→0.47 trajectory is therefore *not* a held-out result and
must not be cited as one. It is kept because it documents why more training was tried.

## Reconciliation pass

The final pass corrected three statements in the report (query sensitivity is a range, not a
single value; the table-fallback mechanism belongs to the fixed-map model, not the random-map one
that produced 0.047; every headline now carries its configuration). It also reproduced the
headline on a different architecture and seed (0.012 vs 0.047, both far below the 0.51–0.52
floor) and added the missing production-path test coverage. The decision is unchanged.

## Caveats

- Gate 2 **failed**; no candidate is approved; `n_approved` remains 0.
- Gate 3 (language capability) is out of scope and was not attempted.
- Nothing was published, staged or deployed in this milestone.

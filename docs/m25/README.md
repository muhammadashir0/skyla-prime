# M25 — Recovery Bundle

Start with `M25_RESEARCH_REPORT.md`. Final status: **BASIC LEARNING ONLY**.

| file | contents |
|---|---|
| `M25_RESEARCH_REPORT.md` | all deliverables, sections A–M, gate decisions |
| `M24_HISTORICAL_CORRECTION.md` | what M24's retrieval numbers were, and why they are invalid |
| `benchmark_spec.md` | generator invariants, splits, baselines, counterfactual requirement |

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

## Data

`data/phaseC_pilot.json`, `data/phaseC_3seed.json`, `data/phaseD_longrun.json`,
`data/phaseD_heldout_probe.json`.

**Note on the long run:** `phaseD_longrun.json` was produced before defect D4 was found, i.e. on
a split with binding overlap. Its 0.31→0.47 trajectory is therefore *not* a held-out result and
must not be cited as one. It is kept because it documents why more training was tried.

## Caveats

- Gate 2 **failed**; no candidate is approved; `n_approved` remains 0.
- Gate 3 (language capability) is out of scope and was not attempted.
- Nothing was published, staged or deployed in this milestone.

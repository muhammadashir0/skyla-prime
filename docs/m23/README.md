# M23 — Recovery Bundle

Everything needed to reproduce M23's conclusions from a clean checkout plus the M19 champion
checkpoint. Written to be usable by someone who has no memory of this milestone.

## Documents

| file | what it establishes |
|---|---|
| `M23_DECISION_REPORT.md` | **start here** — all twelve deliverables, verdict, provenance |
| `preflight-and-publication.md` | repo state, and exactly why publication is blocked |
| `implementation-audit.md` | the transformer audit, section by section, with numbers |
| `synthetic-benchmark.md` | the contextual tasks, results, and two of my own errors |
| `architecture-decision.md` | verdict: correct implementation, insufficient architecture; M24 proposal |

## Reproducible tests (in the repo, not here)

| path | covers |
|---|---|
| `tests/m23/test_math_correctness.py` | 7 correctness tests (stability, causality by perturbation, gradients vs finite differences, kernel vs reference) |
| `tests/m23/test_synthetic_benchmark.py` | 6 tests pinning the controls at 1.000 and the retrieval failure at chance |
| `tests/m23/synthetic_benchmark.py` | the reusable harness — **run a redesign against this** |

`python -m pytest tests/m23 -q` (about 80 s) and
`python tests/m23/synthetic_benchmark.py` (full sweep, writes a JSON).

## Measurement JSONs

`attn_ablate.json` (the decisive ablation), `query_influence.json`, `position_key.json`,
`imbalance_cause.json`, `gradcheck.json`, `gradcheck2.json`, `deep_diag.json`,
`distance.json`, `mh_run.json`, `controls.json`, `synth2.json`, `retrieval.json`,
`synthetic_benchmark_rerun.json`, and others. `scripts/` holds the 20 analysis scripts that
produced them.

## The three numbers that matter

1. **−0.0293 bits** — replacing attention with uniform averaging *improves* the champion.
2. **0.00729 bits / 0 of 40** — switching only the query key does not change the prediction.
3. **1.000 vs 0.113–0.153** — a one-line lookup rule solves the task; the network stays at
   chance from distance 2 to 64.

## Caveats a reader must carry

- Human evaluation was **not performed**. No automated number here is human evaluation.
- A synthetic task passing would establish only the tested capability; nothing passed.
- Real-corpus evaluation was **not run**, because §8 makes it conditional on synthetic success.
- The M23 branch is **unpublished**; see `preflight-and-publication.md`.

# M24 — Recovery Bundle

Start with `M24_DECISION_REPORT.md`.

| file | contents |
|---|---|
| `M24_DECISION_REPORT.md` | all deliverables, gate verdict, provenance |
| `preflight-and-publication.md` | repo state and why publication is impossible here |
| `baseline-reproduction.md` | M23 re-derived, with configuration and deviations |

## Tests (in-repo, reproducible)

| path | covers |
|---|---|
| `tests/m24/retrieval_benchmark.py` | **the permanent benchmark** — run it to score any redesign |
| `tests/m24/test_kernel_mask.py` | loss mask: uniform ⇒ bit-identical, masked ⇒ exact, gradient vs FD |
| `tests/m24/test_positional_schemes.py` | all four schemes: gradient correctness, offset agreement, RoPE invariance |
| `tests/m24/test_retrieval_regression.py` | pins the M24 findings so a future change is measured against them |

## Scripts

`mask_verify.py`, `verify_c_schemes.py`, `verify_variants.py`, `pos_compare_kernel.py`,
`masked_retrieval.py`, `seeds.py`, `trajectory.py`, `transformer_variants.py`.

## Measurement JSONs

**Corrected (distinct values, valid floor) — these are the results to cite:**

| file | contents |
|---|---|
| `seeds_fixed.json` | all-position 0.237 vs answer-only 0.477, chance 0.500 |
| `pos_compare_kernel_fixed.json` | four positional schemes, 0.445–0.500, qKL ≤ 0.023 |
| `benchmark_rerun.json` | R1/R2/R3 with floors, all below floor |
| `generalisation.log` | copy-the-first-value rule: 0.633 seen, 0.660 held-out keys, **0.000 held-out values** |

**Superseded — do NOT cite, kept to document the error:**

| file | why it is wrong |
|---|---|
| `seeds_duplicate_values.json` | generator sampled values WITH replacement, so a query-agnostic model scored 0.625 on a "chance 0.5" task |
| `pos_compare_kernel_duplicate_values.json` | same generator flaw |

See §6 of the decision report. The benchmark now refuses to run a task whose fixed-slot floor
exceeds 0.60, which makes this class of error hard to repeat.

## Caveats

- **The synthetic gate was NOT passed.** Every task is below its fixed-slot floor; held-out
  values score 0.000 with query sensitivity 0.000 bits. The model learns to copy the first
  value, which needs neither the query nor a key→value binding.
- Human evaluation: **NOT PERFORMED**.
- Real-corpus evaluation: not run; the synthetic capability it would depend on is absent.
- M22/M23/M24 commits are **unpublished** — see `preflight-and-publication.md`.

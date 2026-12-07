# M24 — Decision Report

**Milestone:** Attention Learning, Positional Encoding & Query-Conditioned Retrieval
**Branch:** `arena/2a497c0e-skyla-prime`
**Synthetic research gate: NOT PASSED. `n_approved` remains 0.**

M24 set out to find the cause of SKYLA's retrieval failure. It found one real defect, fixed it,
and then found something more important: **its own measurement was wrong, and correcting that
error removed most of what had looked like success.**

This report states the corrected result. The superseded numbers are kept in §7 with the reason
they were wrong, because the error is more instructive than the numbers.

---

> **Correction notice (added by M25).** The retrieval benchmarks in this report were produced
> with a generator that sampled values with replacement, and with an n-gram baseline whose context
> windows were one token shorter than it looked up. The retrieval accuracy figures and the
> "n-gram parity" claim below are therefore **invalid as capability measures**. The conclusions
> about the loss mask, the positional schemes and the architecture survive and are re-measured
> on a valid benchmark. See `docs/m25/M24_HISTORICAL_CORRECTION.md`.

## 1. Publication status — NOT PUBLISHED

| check | value |
|---|---|
| local HEAD | **`2f95b54`**, tree **`0f8a2985`** (recorded at close; `git log -1` for the current tip) |
| working tree | clean at start; M24 work committed on top |
| `git fsck` | clean |
| remote commit | `0512758d` |
| remote tree | `de1c4eca` — this is **M21** |

No M22, M23 or M24 commit is on GitHub. `github.com:443` is TCP-blocked from this sandbox;
`api.github.com` and `codeload.github.com` respond.

**The API is not an alternative publication path, and this milestone established why.** The
token reports `x-oauth-scopes:` **empty**, with `allows_permissionless_access=true`. Write
access requires `contents:write`, which an unscoped token cannot exercise. Even with it, a
hand-reconstruction of 1,143 blobs could not satisfy the brief's requirement of *independent*
verification — I would be checking my own work against itself. I have not attempted this and
will not; the commits are durable locally and `git push` works unchanged once egress returns.
Detail: `preflight-and-publication.md`.

## 2. M23 baseline — reproduced

All M23 findings re-derived under M23's own configuration (all-position supervision, joined-
then-encoded data). Retrieval at chance, query sensitivity ~0.007 bits, attention entropy
5.24 vs uniform 5.25, dV/dQ gradient ratio 66–107×, flat context-distance sweep. See
`baseline-reproduction.md`.

## 3. Defect found and fixed: the kernel had no loss mask

`nlp_forward`/`nlp_backward` accepted a target vector and nothing else, so every objective was
a plain mean over all positions. On a 6-token retrieval example the only informative position
was **1/6 of the loss**; at 64 tokens, **1/66**. M23 concluded "the architecture cannot attend"
while measuring under an objective that diluted the one position that could teach attending.

The fix is an optional per-position weight vector, normalised by the weight sum so learning
rates stay comparable. Verified before use:

| check | result |
|---|---|
| all-ones weights reproduce the original loss and gradient | **bit-identical**, 23,616 params |
| masked loss vs hand-computed weighted CE | exact |
| gradient vs central differences | **1.7e-6** worst |
| masked positions contribute zero gradient | confirmed |
| `‖grad(all) − grad(answer-only)‖₁` | 187.54 (the mask is not cosmetic) |

Effective LR at the answer position rises 6×, which is why the comparison in §4 also has a
step-count control.

## 4. What the mask does and does not fix

With distinct values and the corrected floor (§6), 3 seeds, 3,000 steps, chance **0.500**:

| supervision | s1 | s2 | s3 | mean |
|---|---:|---:|---:|---:|
| all positions (M23 objective) | 0.225 | 0.260 | 0.225 | **0.237** |
| answer-only (M24) | 0.495 | 0.385 | 0.550 | **0.477** |
| order-1 n-gram | | | | 0.000 |
| order-2 n-gram | | | | 0.220 |
| **order-5 n-gram** | | | | **0.695** |

The mask is a genuine, reproducible improvement — it moves the model from actively *anti*-
predictive back to chance. It does **not** produce retrieval: 0.477 is below the 0.500 floor,
and the order-5 n-gram reaches 0.695.

At capable scale (d=64, L=2, 4,000 steps, answer-only) the model reaches 0.633 accuracy with
query sensitivity of **0.006 bits**. It is achieving that by predicting from position, not by
using the query. This is precisely the failure the brief warned about.

## 5. Positional encoding — measured, and it is not the lever

Four schemes implemented in the C kernel behind one flag, each gradient-checked against finite
differences and each verified against the kernel's own parameter-offset table. RoPE
independently verified relative-position invariant (q·k identical to 0.00e+00 for offsets
(3,1) vs (13,11)).

Same data, same seeds, same steps, same mask; the scheme is the only difference. d=64, L=2,
2,500 steps, 2 seeds, chance 0.500:

| scheme | s1 | s2 | mean | query KL (bits) | params |
|---|---:|---:|---:|---:|---:|
| absolute (the repo's) | 0.505 | 0.495 | **0.500** | 0.004 | 166,528 |
| none | 0.395 | 0.495 | **0.445** | 0.016 | 166,144 |
| relative bias | 0.460 | 0.475 | **0.468** | 0.005 | 166,155 |
| RoPE | 0.405 | 0.550 | **0.478** | 0.023 | 166,144 |

**Every scheme is at or below the query-agnostic floor, and every scheme has query sensitivity
under 0.03 bits.** Changing how position is represented does nothing, because the model is not
using the query in the first place. The brief's instruction not to assume RoPE was the answer
was correct: RoPE is nominally best on query sensitivity (0.023 vs 0.004) but that difference
is two orders of magnitude too small to matter.

An earlier version of this table showed 0.63–0.67 for all four schemes. That was wrong; see §7.

## 6. The measurement error — and the correction that matters most

My retrieval generator drew values **with replacement**. When the two pairs in an example
happened to share a value, a model that ignores the query entirely and always reads a fixed
slot was still marked correct. On that generator a query-agnostic model scores **0.625**.

So the floor was never 0.500. Every number I had reported as "above chance" was being compared
against the wrong reference. Re-running M23's own headline comparison with distinct values:

| | duplicate values (my original) | distinct values (corrected) |
|---|---:|---:|
| all-position supervision | 0.305 | **0.237** |
| answer-only supervision | **0.655** | **0.477** |
| query KL | 1.341 | ~0.01 |
| fixed-slot floor | 0.625 | 0.500 |

The apparent 0.655 "retrieval" was 0.477 — below chance — and the large query sensitivity had
been an artefact of the same duplication. My first regression test is what caught this: I had
written it to assert held-out keys stay near chance, and it failed at 0.587. That failure was
the bug, not the test.

**This is the most valuable result in M24.** The corrected benchmark now refuses to run a task
whose fixed-slot floor is above 0.60, and every reported accuracy is paired with that floor.

## 7. Permanent benchmark — rebuilt with the right floor

`tests/m24/retrieval_benchmark.py`, self-validating against a reference rule before measuring
anything, with every baseline answering every example (M23's skip-on-unseen bug is now
structurally impossible).

| task | floor | model (2 seeds) | order-5 n-gram | reference rule | qKL |
|---|---:|---:|---:|---:|---:|
| R1 retrieval | 0.500 | 0.364 | 0.470 | 1.000 | 0.789 |
| R2 variable length + answer position | 0.500 | 0.122 | — | 1.000 | 0.560 |
| **R3 held-out keys** | 0.500 | **0.326** | — | 1.000 | **0.001** |

**Every task is below its floor.** R3's query sensitivity of 0.001 bits is the clearest single
number in M24: with keys never seen in training, the query has essentially no influence on the
output.

A separate probe confirms the model implements a **copy-the-first-value rule** rather than a
lookup: trained on keys 100–103 and values 200–203, it scores 0.633 on the training
distribution, 0.660 on held-out *keys*, and **0.000 on held-out values** with query
sensitivity 0.000. Copying the first value is query-free and key-independent, so it transfers
to unseen keys (which are still paired with seen values) and fails completely on unseen
values. That single pattern explains every number in this report.

## 8. Q/K/V learning dynamics

- **Without the mask**, `‖Wqkv‖` moves 2.236 → 2.240 over 2,000 steps (0.18%): Q/K weights
  frozen at initialisation, which is why attention stays uniform.
- **With the mask**, it moves 2.25 → 4.57 over 3,000 steps (2×) and attention sharpens.
- dV/dQ gradient ratio 66–107×, falling to 8.6 as attention sharpens. **Damping the V step to
  0.0 changed accuracy not at all (0.257 at every setting)**, so the imbalance is a symptom of
  a uniform head, not its cause. M23 found this; M24 confirms it under the corrected objective.
- Sharpening attention without supplying a retrieval signal produces a confident copy rule,
  not a lookup. That is the mechanism behind §6's findings.

## 9. Minimal architecture experiments

One principal variable per row, diagnostics before architecture, existing checkpoint untouched:

| change | effect | verdict |
|---|---|---|
| loss mask (kernel feature) | 0.237 → 0.477 (floor 0.500) | **adopted** — real, insufficient |
| relative-position bias | 0.468 | no effect |
| RoPE | 0.478 | no effect |
| no position at all | 0.445 | no effect |
| multi-head (M23, validated impl.) | 0.36 / 0.30 vs floor 0.50 | rejected |
| larger model (M21) | 6× params → 0.21 bits | rejected |

Not attempted because no evidence supports them: query/key normalisation (no norm pathology
measured), longer context (M22 already showed it costs), gradient multipliers (the brief
forbids unjustified use, and the dV/dQ control shows imbalance is not causal).

## 10. Promotion gate — NOT PASSED

| criterion | result |
|---|---|
| reliably exceeds chance on query-conditioned retrieval | **FAIL** — 0.364 vs floor 0.500 |
| generalises to held-out combinations | **FAIL** — 0.326; 0.000 on held-out values |
| works across different positions | **FAIL** — 0.122 |
| responds correctly when only the query changes | **FAIL** — 0.789 bits of movement, wrong answers |
| ignores irrelevant context | **FAIL** — not separable, retrieval is absent |
| reproduces across paired seeds | PASS — spread ≤ 0.11 |
| beats appropriate simple baselines | **FAIL** — order-5 0.470 vs 0.364 |

One criterion passes, six fail. **`n_approved` = 0.**

## 11. Resource usage

CPU only; no GPU, cloud or paid data. 2 cores. Peak RSS **31 MB**. Kernel training at
d=64/L=2/ctx=6 runs ~215 s per 2,500 steps, ~570 s per 4,000 steps. The full d=64 Python
positional sweep was measured at ~4–5 s/step and **re-scoped down** rather than run for hours,
per the brief. Total M24 compute ≈ 4 CPU-hours.

## 12. Recommended configuration

**Keep** the loss mask — a genuine kernel capability, bit-identical when unused, and the only
change this milestone that measurably helped.
**Do not adopt** a positional scheme change; none showed an effect.
**Do not adopt** any M24 checkpoint. The champion remains `ckpt-8593`; `n_approved` = 0.

## 13. Recommended M25

The diagnosis is now specific and, for the first time, well-supported: **the model has no
incentive or mechanism to bind a key to a value, so it falls back on a positional copy rule.**

1. **Copy curriculum.** Train on copying first, then on retrieval. Copying needs no binding and
   induction heads are documented to bootstrap from it. One variable, cheap, falsifiable.
2. **Make copying a losing strategy.** The current task lets a query-free model reach 0.625 by
   construction. Tasks where the first value is *never* the answer unless the query says so
   remove the shortcut; this is a data fix, not an architecture fix.
3. **Score every run against the fixed-slot floor**, never against `1/n`. The benchmark now
   enforces this; keep it.
4. **Only then** revisit architecture. The evidence does not yet justify multi-head, norm
   changes or a bigger model.

## 14. Provenance

| item | value |
|---|---|
| branch | `arena/2a497c0e-skyla-prime` |
| M24 commits | `a8bb595` (research + tests + bundle), then `e9384fc`, `65d4e02`, `2f95b54` (state records) |
| parent commit | `b4d60a8` |
| tests | `tests/m24/` — 27 tests, all passing (58 s) |
| recovery bundle | `docs/m24/` — reports, measurement JSONs, scripts, logs |
| registry | updated; `n_approved` = 0 |
| publication | **NOT PUBLISHED** (§1) |

Negative results preserved: every superseded number, the duplicate-value error and how it was
caught, the abandoned full-scale Python sweep with the reason, and a false-positive gradient
check from earlier in the milestone.

## 15. Remaining blockers

1. **No key→value binding.** The core finding, now measured rather than guessed.
2. **The architecture conditions on margins, not input**, under the standard objective.
3. **Termination unlearnable** as configured (unchanged since M22).
4. **78% of training tokens are one biology textbook** — real-corpus numbers are biology numbers.
5. **Publication blocked** by network egress and an unscoped token.
6. Carried and still open: memory expiry/secret detection, prompt-injection defence,
   per-identity execution limit, encryption at rest, backup automation, Arena admin UI,
   14 outstanding `M20_*` documents, `pipe-008` retraction unrecorded.

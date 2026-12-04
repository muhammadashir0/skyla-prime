# M18 Master Report — Frontier Intelligence Programme

**Date:** 2026-12-04
**Branch:** `arena/2a497c0e-skyla-prime`
**Baseline commit:** `6bbe9fce` (M17), parent chain to M16 `38e64a0`
**Scope:** investigation, measurement and decision. No capability claim is made.

---

## 1. Summary

M18 was asked to turn a research prototype into a credible path toward frontier
capability. It did not do that, and says so. What it *did* do is correct a published
error, run the study that the previous milestone should have run, and produce a costed
picture of what the path would actually require.

**The three findings that matter:**

1. **M17's central conclusion was wrong.** The "2.0 nat overfitting gap" was a
   comparison artefact: an in-sample train loss was subtracted from a pooled
   validation loss that was 46% out-of-distribution data. Re-measured consistently,
   the genuine in-distribution gap is **+0.22 nat**, and the model **beats a token
   bigram** on held-out in-distribution text (**5.668 vs 5.789 bits/token**).
   (G-EVAL-4, closed.)

2. **The model is update-starved, not data-starved — and the lever is flattening.**
   At a *matched* token budget, seven times more unique data changes held-out loss by
   **0.059 bits/token**. At *matched* data, 1.1 → 8.8 M tokens of exposure moves it
   from **7.278 to 5.705 bits** — monotone, causal, no confound. But each doubling
   returns less (0.797 → 0.432 → 0.344 bits), so "train longer" is not unlimited
   either. The next candidate is the recipe, which is unmeasured. (G-TRAIN-1, open.)

3. **The 10 MB and 30 MB study points are unattainable.** The corpus is 3.38 MB. No
   filler was synthesised. The study reports 0.48 / 0.96 / 1.86 / 3.38 MB and states
   the gap. (G-DATA-1, narrowed.)

**Nothing in the model changed.** No parameters were added. No architecture was
swapped. The only code change is to the evaluation instrument, which was wrong.

---

## 2. Pre-flight verification (M18 §3)

Every item independently re-verified against the repository, not against the M17 report.

| Check | Method | Result |
|---|---|---|
| Commit `6bbe9fce` published | `gh api .../git/ref` vs `git rev-parse HEAD` | **identical** |
| Working tree clean | `git status --porcelain` | 0 changes |
| M17 recovery bundle | `sha256sum -c SHA256SUMS.txt` | **4/4 OK** |
| M16 bundle | `sha256sum -c` | **4/4 OK** |
| M14.1 bundle | `sha256sum -c` | **4/4 OK** |
| M16 artifacts untouched since `38e64a0` | `git diff 38e64a0 HEAD -- docs/m16 benchmarks/m16` | empty |
| M17 config/manifests recompute | epochs 11,999,232 ÷ 1,786,988 = 6.715 ✓; corpus 451 docs ✓ | consistent |
| Registry integrity | 29 records, **0 approved**, v0.1 quarantined | unchanged |
| Full test suite at preflight | `pytest tests/ -q -rs` | **2082 passed, 86 skipped, 0 failed** (2921.6 s) |
| Full test suite at close | same, including 25 new M18 tests | **2107 passed, 86 skipped, 0 failed** (1165.3 s) |
| Skips are environmental | grouped by cause | 59 namespace, 21 cgroup, 2 egress, 1 optional, 1 perimeter |
| Data-dependent tests fail rather than skip when data is missing | inspected | confirmed |
| Machine resources | recorded | 2 vCPU Xeon 2.60 GHz, 3939.9 MB, no GPU, no numpy/torch |

**Immutable baseline manifest:** `docs/m18/M18_BASELINE_MANIFEST.json`.

The repository is **shallow** (`.git/shallow`, 1 graft). Any ancestry check or bundle
operation must not assume full history — recorded so the next milestone does not
rediscover it.

---

## 3. The correction of record (G-EVAL-4)

### What M17 said

> Final train 3.5770, val 5.5758 → a **2.0 nat gap** → severe overfitting → the next
> milestone must attack regularisation, capacity and early stopping.

### What is actually true

Re-measured with **one sampling procedure on both sides**:

| Population | nats | bits/token | Tokens scored |
|---|---|---|---|
| train, in-distribution, fixed sampling | 3.708 | 5.349 | 500,000 |
| **val, in-distribution, held out** | **3.929** | **5.668** | 212,064 |
| val, out-of-distribution (non-Latin) | 9.145 | 13.193 | 114,353 |
| test, in-distribution | 3.930 | 5.670 | 294,406 |
| test, out-of-distribution | 9.656 | 13.931 | 52,308 |

The gap decomposes into two unrelated quantities:

| Component | nats | What it means |
|---|---|---|
| in-sample → held-out, **same distribution** | **+0.22** | genuine generalisation gap — small |
| in-distribution → out-of-distribution | **+5.22** | the training split contains no such language |

Two separate errors combined to produce the 2.0 figure:

1. **Population mismatch.** `5.5758` was the loss over *all* 79 val documents, 36 of
   which (46%) are non-Latin dialogue that the training split contains none of. It was
   compared against a train loss over English-heavy text.
2. **Sampling mismatch.** `3.5770` was a late-run batch average under a cosine-decayed
   learning rate; `3.708` is a fixed-sampling average over 500k tokens.

### Baselines on the same held-out in-distribution text

| Model | bits/token |
|---|---|
| uniform over 512 tokens | 9.000 |
| character bigram | 8.881 |
| **SKYLA (224,320 params)** | **5.668** |
| token bigram, trained on train only | 5.789 |

**SKYLA beats the token bigram by 0.121 bits/token in distribution** and loses by ~4
bits out of distribution. Both facts are true; both are reported.

### Why this matters more than a number

M17's report would have sent the next milestone to fight overfitting. The measurement
says: do not. Spending a milestone on regularisation would have been effort applied to
a problem that does not exist — precisely the "repeatedly testing the same failed
assumptions" the brief forbids.

The gate was rewritten (`skyla/m17/learning_verify.py::level4`) to score
in-distribution and out-of-distribution separately and to gate **only** the former.
Result: **L4 now PASSES** honestly — 5.537 bits vs 6.167 bigram, gap −0.101 nat.

---

## 4. §4.1 data-volume study

Full detail: `M18_DATA_VOLUME_STUDY.md`. Tables are auto-generated into
`M18_TABLES.md` from `benchmarks/m18/volume/results.json`.

### Experiment A — one epoch, increasing corpus

| Corpus | Unique tokens | Updates | bits/token | vs bigram | gap |
|---|---|---|---|---|---|
| 0.48 MB | 267,368 | 261 | **8.034** | loses (6.281) | −0.013 |
| 0.96 MB | 530,612 | 518 | **7.844** | loses (6.016) | −0.018 |
| 1.86 MB | 1,041,971 | 1,017 | **7.315** | loses (5.886) | −0.043 |
| 3.38 MB | 1,881,765 | 1,837 | **6.628** | loses (5.809) | −0.063 |

### Experiment B — matched 1.1 M tokens, increasing corpus

| Corpus | Epochs | Updates | bits/token | gap |
|---|---|---|---|---|
| 0.48 MB | 4.11 | 1,074 | **7.219** | +0.010 |
| 0.96 MB | 2.07 | 1,074 | **7.271** | −0.023 |
| 1.86 MB | 1.06 | 1,074 | **7.237** | −0.043 |
| 3.38 MB | 0.58 | 1,074 | **7.278** | −0.015 |

### The separation

| Effect | Change in bits/token |
|---|---|
| 7× more **unique data**, updates held at 1,074 | **−0.059** |
| 24× more **updates**, data varies | **−1.406** |

**The gain in A is exposure, not diversity.** The pre-flight conclusion that the model
was data-limited is therefore *qualified in this report, not quietly kept* — and
Experiment C then confirmed the exposure reading causally while showing it flattens. It remains
true for **coverage** — no training teaches Han from a corpus containing none — but for
**loss** at this scale the limiter is the number of gradient updates.

Supporting evidence: M17's convergence run used **11,718 updates** and reached 5.668
bits. The largest run here used 1,837 and reached 6.628. Consistent with the exposure
hypothesis, and the reason **no configuration in this study beats a token bigram** —
stated plainly rather than buried.

### Experiment C — fixed corpus, increasing exposure

| Tokens | Updates | Epochs | bits/token | Δ vs previous |
|---|---|---|---|---|
| 1.1 M | 1,074 | 0.58 | **7.278** | — |
| 2.2 M | 2,148 | 1.17 | **6.481** | −0.797 |
| 4.4 M | 4,296 | 2.34 | **6.049** | −0.432 |
| 8.8 M | 8,593 | 4.68 | **5.705** | −0.344 |

C-1100k reproduces B-3.38MB exactly (7.278 bits, 1,074 updates) — a determinism check
that passed. The exposure effect is **causal**, since data is held constant, and it is
**diminishing**: returns roughly halve between the first and second doubling and fall
again on the third. The fitted exponent is b ≈ 0.85 in `ΔL ∝ D^-b`.

**C-8800k at 5.705 bits is the only run in the study that beats the token bigram
(5.809)** — by 0.104 bits, at 8× the tokens of the anchor run, with a margin a seed
replication could erase. It is reported because it is the result, not as a victory.

One confound is stated rather than hidden: the cosine schedule decays over each run's
own length, so "more tokens" here also means "a longer, slower decay". The measured
effect is the effect of **a longer training run** — the decision anyone would actually
make — not of arithmetic on step count alone.

### Honesty constraints honoured

- Sizes above the corpus **skipped, not filled**. Log line quoted in the study doc.
- Subsets **source-stratified** — mixture constant, so volume is isolated.
- Val/test untouched; 0 duplicate documents used to inflate a size.
- Every checkpoint kept, every curve stored.
- **Single seed.** Differences under ~0.1 bits are not resolvable and are not claimed.
- Lower bits/token is **not** claimed as better generation: the M17 model at 5.668 bits
  still emits `coure the coure the coure…`.

---

## 5. §4.2 individual factors

Evaluated one at a time, per the brief, so causal effects stay interpretable. Full
argument in `M18_MODEL_ARCHITECTURE_DECISION.md`; the decisions:

| Factor | Decision | Basis |
|---|---|---|
| Weight decay | **defer** | no overfitting to correct (gaps −0.06 to +0.01) |
| Dropout | **defer** | same |
| LR schedule | **next to test** | exposure is the limiter; schedule interacts directly with it |
| Early stopping | **reject** | single seed + 79-doc val → fitting noise |
| Shuffling / source mixing | **proportional, unchanged** | a mixing policy on 4 sources would fit noise |
| Packing / sequence boundaries | **defer** | ctx 128, documents mostly shorter |
| Exposure | **PRIMARY** | measured, −1.406 bits |
| Effective context use | **not yet measured** | would need an attention-span probe |
| Initialisation | **keep** | L1 passes; exact reproducibility |
| Model size | **do not increase** | no evidence of capacity saturation |

Each is a single-variable change against the frozen baseline with paired seeds, adopted
only if it beats baseline by more than seed variance.

---

## 6. §5 architecture research

`M18_MODEL_ARCHITECTURE_DECISION.md`. Ten primary sources, each with URL, publication
date and the exact claim used. The comparison table scores eleven families against the
only criterion that matters here: **can a difference be measured on 2 vCPUs, 3.9 GB and
3.38 MB of data?**

Only **RoPE** and **RMSNorm** pass. MoE, GQA/MQA, long-context attention, multimodal
encoders, and tool-use training are all rejected or deferred on measured grounds — for
example, MoE would require ~1 GB of resident expert state on a 3.9 GB box to test a
hypothesis the data already says is false.

**§5.1 recommendation:** keep the dense decoder-only transformer. Fix RoPE (structural
context limit), then tokenizer efficiency, then data. **Do not discard the current
implementation** — new architectures are built beside it behind a versioned identifier,
and promotion requires lower bits/token with non-overlapping seed ranges plus no
six-axis regression.

---

## 7. §6 compute and financing

`M18_COMPUTE_ROADMAP.md`. Every figure has a formula and a dated source.

The error this document exists to prevent: **parameter storage ≠ total training
memory.** Mixed-precision Adam is **16 bytes/parameter**, so training memory is ~**8×**
the bf16 weights and ~**32×** the int4 weights. A 70 B model:

| Quantity | Value |
|---|---|
| bf16 weight storage (serving) | 140 GB |
| **total training state** | **1,260 GB** |
| difference | **9.0×** |

Costs, with the real-run multiplier applied:

| Model | One run (H100, $4.20/GPU-h) | **Realistic programme (×4–6)** |
|---|---|---|
| 100 M | $3.5 | ~$20–50 |
| 1 B | $353 | $1.4k–2.1k |
| 7 B | $17,300 | **$70k–105k** |
| 30 B | $318,000 | $1.3M–1.9M |
| 70 B | $1,730,000 | $7M–10M |
| Frontier | $354,000,000 | $10⁸–10⁹ |

**Smallest meaningful upgrade: not a GPU.** One epoch over 3.38 MB takes 9 minutes; 30
MB would take 80. The hardware is adequate for the next step. What is missing is
**text** — and the study in §4 says even that is less urgent than **more updates**.

**No purchase, debt or commitment is recommended.** Renting a single GPU at
$0.35–0.80/h beats a ~$2,000 purchase below ~3,400 hours of utilisation, and the
programme cannot sustain continuous use at this stage. Committed spend: **$0**.

---

## 8. §7–§13 (data, lifecycle, reasoning, agents, arena, benchmarks)

| Document | Key content |
|---|---|
| `M18_DATA_STRATEGY.md` | per-source licence position for 15 source types; composition measured (74.3% one textbook); 100 MB acquisition plan at $0; **licence review NOT done — stated** |
| `M18_TRAINING_AND_POST_TRAINING.md` | stages A–E; SFT blocked (model cannot form a sentence); preference training blocked (insufficient votes); reasoning requires verifiable oracles; agent verification rule specified |
| `M18_REASONING_AND_AGENT_ROADMAP.md` | reasoning measured at **0.00**; "actual correctness" protocol; agent actions verified by tool return value, never by model claim |
| `M18_ARENA_ROADMAP.md` | BT/Elo validated against closed form; **sample floor, anti-manipulation, per-category boards all missing**; internal leaderboard ≠ competitiveness |
| `M18_BENCHMARK_STRATEGY.md` | 16 categories, all incomparable across categories; mandatory record fields; no composite score; human review **none** |
| `M18_MULTIMODAL_ROADMAP.md` (in reasoning doc §5) | no modality implemented, no data, no claim |

---

## 9. §14 gap register

`M18_GAP_REGISTER.md`. **34 items: 0 P0, 8 P1, 21 P2, 5 P3**, plus 2 new M18 items.

| Change | Item |
|---|---|
| **Closed** | G-EVAL-4 — M17 gap was mis-measured |
| **New P1** | **G-TRAIN-1** — model is update-starved; not in any prior register |
| **Narrowed, severity kept P1** | G-DATA-1 — insufficient for *coverage*, weaker than believed for *loss* |
| **Verified, no change needed** | UI already shows no capability the model lacks |

No P1 was downgraded. Two are not closable by engineering at all (G-PRIV-1 external
privacy review, G-EVAL-1 human eval); saying so is the honest report.

---

## 10. §16 gates

| Gate | Status | Basis |
|---|---|---|
| A Research foundation | **~85%** | 2082 tests; gradients 7.3e-17/1.6e-5; L1–L4 pass; L5 blocked |
| B Architecture | **~15%** | no scaling law; learned positions cap context at 128 |
| C Data readiness | **~12%** | 3.38 MB, 74% one source, no CJK |
| D Compute readiness | **~5%** | 2 vCPU, no GPU |
| E Product readiness | **~40%** | four P1s open; model cannot do most displayed tasks |
| F Arena readiness | **~30%** | BT validated; floors/anti-manipulation absent |
| G Frontier feasibility | **~1%** | 7 orders short on data, 15–17 on compute |
| H Capability claims | **~10%** | six-axis single-seed; factual 0.00; reasoning 0.00; no external benchmark |

**A written plan is not a working model.** A–F describe an executable engineering
programme. G describes capital this project does not have. H is lowest because the model
cannot do what a capability claim would require.

---

## 11. What is *not* true

Stated explicitly, because these are the claims a less careful report would make:

| Would-be claim | Truth |
|---|---|
| "SKYLA now beats baselines" | 10 of 12 study runs **lose** to a token bigram. Two beat it: the M17 model (5.668 vs 5.789) and C-8800k (5.705 vs 5.809), both by ~0.1 bit and both out of distribution by a mile. |
| "We fixed overfitting" | There was no overfitting. We fixed the **measurement**. |
| "More data is the answer" | More **updates** gave 24× the effect of more data. |
| "Multilingual support" | 7.9 of 12 scripts; **zero** Han, **zero** Kana. |
| "Reasoning / coding / factual capability" | **0.00 / 0.333 on 3 cases / 0.00**. |
| "Frontier path is on track" | Gate G ≈1%. The gap is capital and data, not engineering. |
| "Human quality verified" | **No human has reviewed output.** L5 BLOCKED. |
| "Models are production-ready" | 29 evaluated, **0 approved**. Four P1s open. |
| "10 and 30 MB studied" | Blocked. Skipped, not filled. |

---

## 12. Deliverables

| # | Deliverable | Path | State |
|---|---|---|---|
| 1 | `M18_MASTER_REPORT.md` | `docs/m18/` | this file |
| 2 | `M18_FRONTIER_ROADMAP.md` | `docs/m18/` | complete |
| 3 | `M18_MODEL_ARCHITECTURE_DECISION.md` | `docs/m18/` | complete, 10 primary sources |
| 4 | `M18_MODEL_SCALING_ANALYSIS.md` | `docs/m18/` | complete |
| 5 | `M18_COMPUTE_ROADMAP.md` | `docs/m18/` | complete, dated prices |
| 6 | `M18_FINANCING_AND_COST_ANALYSIS.md` | `docs/m18/` | complete |
| 7 | `M18_DATA_STRATEGY.md` | `docs/m18/` | complete |
| 8 | `M18_TRAINING_AND_POST_TRAINING.md` | `docs/m18/` | complete |
| 9 | `M18_REASONING_AND_AGENT_ROADMAP.md` | `docs/m18/` | complete |
| 10 | `M18_MULTIMODAL_ROADMAP.md` | `docs/m18/` | complete |
| 11 | `M18_ARENA_ROADMAP.md` | `docs/m18/` | complete |
| 12 | `M18_BENCHMARK_STRATEGY.md` | `docs/m18/` | complete |
| 13 | `M18_DATA_MANIFEST.json` | `docs/m18/` | complete |
| 14 | `M18_EXPERIMENT_MANIFEST.json` | `docs/m18/` | complete |
| 15 | `M18_RESULTS.json` | `docs/m18/` | generated from result files |
| 16 | `M18_RESOURCE_REPORT.md` | `docs/m18/` | complete |
| 17 | `M18_GAP_REGISTER.md` | `docs/m18/` | complete |
| 18 | `M18_SECURITY_AND_GOVERNANCE.md` | `docs/m18/` | complete |
| 19 | `M18_RECOVERY_MANIFEST.json` | `docs/m18/` | complete |
| 20 | Implementation + tests | `skyla/m17/learning_verify.py`, `tools/m18_*`, `tests/m18/` | delivered |
| 21 | Executable commands | see below | delivered |

---

## 13. Reproduce everything

```bash
cd /home/user/skyla-prime

# Pre-flight: full suite (expect 2082 passed, 86 skipped, 0 failed)
/tmp/env4/bin/python -m pytest tests/ -q -rs

# The correction of record
/tmp/env4/bin/python -m skyla.m17.learning_verify --only L4

# Data-volume study, both regimes
/tmp/env4/bin/python tools/m18_volume_study.py --regime both \
    --sizes-mb 0.5 1.0 2.0 3.38 --matched-tokens 1100000 --seed 1

# Exposure sweep
/tmp/env4/bin/python /tmp/exposure_sweep.py

# Regenerate every table from the result files
/tmp/env4/bin/python tools/m18_report_tables.py

# Verify a published checkpoint
/tmp/env4/bin/python -m skyla.m18.verify --checkpoint benchmarks/m18/volume/A-3.38MB-1ep/final.json
```

---

## 14. Publication record

Published on `arena/2a497c0e-skyla-prime`. Fast-forward only; no force-push, no history
rewrite.

| Commit | Content | Notes |
|---|---|---|
| `6bbe9fce` | M17 close, the base for this work | verified against remote before starting |
| `0a03797` | M18 measurement correction + data-volume study | first M18 commit |
| `fc29156` | Experiment C, exposure sweep, report finalisation | current HEAD |

**Chain:** `6bbe9fce → 0a03797 → fc29156`. Verified after publication:

| Check | Result |
|---|---|
| remote ref SHA | `fc291563…` |
| local HEAD | `fc291563…` — identical |
| remote tree | `88b7b0d9…` |
| local tree | `88b7b0d9…` — identical |
| parent of HEAD | `0a03797a…` — fast-forward, no rewrite |
| working tree | clean, 0 changes |

### How it was published, and why

`git push` failed: `Failed to connect to github.com port 443 after 130423 ms`. This is
the same failure that occurred during M17 and it is not retryable — `api.github.com`
stayed reachable (HTTP 200) throughout. Publication therefore used the git-data API:
blob upload, tree construction with `base_tree` against the **remote** parent, commit
creation, then `PATCH ref` with `force: false`. The local commit was then rebuilt with
`git commit-tree` from the identical tree, parent and identity so that local and remote
are the same object rather than merely the same content.

Two assertions guard this path, both added after M17's failures:

1. **The diff is taken between the remote ref and local HEAD**, not from
   `git status --porcelain HEAD`. M17 published an empty commit (`561f803`) by reading
   unstaged-vs-HEAD as if it were the change set.
2. **The diff must be non-empty**, and the published tree SHA is asserted equal to the
   local tree SHA before the ref moves. A matching commit hash is not enough; the tree is
   the content.

No security control was relaxed to make this work. If the API path had also failed, the
report would say so and the work would stay uncommitted rather than being claimed as
published.

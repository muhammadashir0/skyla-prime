# M18 Gap Register

Single authoritative register. Supersedes `docs/m17/M17_GAP_REGISTER.md` for all
items that remain open; every M17 item is carried forward with its original ID and
**no severity is lowered**.

Severity definitions are unchanged from M17:

| Level | Meaning |
|---|---|
| **P0** | blocks any use of the system |
| **P1** | blocks production use |
| **P2** | degrades quality, measurability or maintainability |
| **P3** | cosmetic or documentation |

**Rule unchanged from M17 and enforced again here:** no unresolved P0/P1 is hidden
behind a passing test. Where a test passes but the underlying capability is absent,
the register says so and the test is described as *not* evidence.

---

## P0 — none

No P0 is open. No defect found in M17 or M18 makes the system unusable, and none was
found that would justify one. The previously quarantined v0.1 checkpoint remains
quarantined and is not referenced by any runtime path.

---

## Correction of record: M17's central conclusion was wrong

This is entered as a defect against **the previous analysis**, not against the code.
It is the most consequential M18 finding and it changes the priority order.

| ID | Severity | Component | Evidence | Root cause | Correction | Status |
|---|---|---|---|---|---|---|
| **G-EVAL-4** | **P1** | `skyla/m17/learning_verify.py` L4, `M17_REPORT.md` §"overfitting" | M17 reported final train 3.5770 vs val 5.5758 → "2.0 nat gap = severe overfitting". M18 re-measured with identical sampling on both sides: in-sample train **3.708**, held-out in-distribution val **3.929** → gap **+0.22 nat**; held-out out-of-distribution val **9.145** → distribution penalty **+5.22 nat**. The 1.999 figure was one part artefact (`3.5770` was a batch average from cosine-decayed late steps; `3.708` is a fixed-sampling average over 500k tokens) and one part *comparison error*: the pooled val loss contained 79 val documents, 36 of them (46%) non-Latin dialogue from a language the training split never contains. | The gap was computed as (pooled val) − (in-sample train). Two different populations were subtracted from each other, and the difference was attributed to overfitting. | L4 rewritten to score in-distribution and out-of-distribution separately, with a single sampling procedure for both sides. The OOD term is reported but **not gated**, because the model was never trained on those languages and scoring them as a language-modelling failure conflates data coverage with model quality. | **CLOSED** — `skyla/m17/learning_verify.py::level4`, evidence below |

**Why this matters.** M17's report directed the next milestone to attack overfitting
(regularisation, capacity reduction, early stopping). The measurement now says the
opposite: the model generalises *acceptably* in distribution and **beats a token
bigram on in-distribution held-out text**. The binding constraint is that it has only
3.38 MB of training data, and a large part of its val loss is language it has never
seen. Attacking overfitting would have been effort spent on a problem that is not
there. This is exactly the failure mode the milestone brief warns about: arithmetic
and unit tests do not prove the learning system is correct, and neither does a
previously published report.

Evidence (all reproducible with the commands in the closing section):

| Measurement | nats | bits/token | Notes |
|---|---|---|---|
| train in-distribution, fixed sampling | 3.708 | 5.349 | 500k tokens sampled |
| **val in-distribution, held-out** | **3.929** | **5.668** | 212,064 tokens, 43 docs |
| val out-of-distribution, held-out | 9.145 | 13.193 | 114,353 tokens, 36 docs |
| test in-distribution | 3.930 | 5.670 | 294,406 tokens, 24 docs |
| test out-of-distribution | 9.656 | 13.931 | 52,308 tokens, 29 docs |

Baselines on the *same* held-out in-distribution text:

| Model | bits/token |
|---|---|
| uniform over 512 tokens | 9.000 |
| character bigram | 8.881 |
| **SKYLA (224,320 params)** | **5.668** |
| token bigram (trained on train only) | 5.789 |

SKYLA beats the token bigram by 0.121 bits/token *in distribution* and loses to it by
~4 bits/token out of distribution. Both facts are true and both are reported.

---

## P1 — blocks production use

| ID | Component | Issue | Status | Evidence |
|---|---|---|---|---|
| G-ARCH-2 | `skyla/api/app.py` | No request concurrency control; single-threaded inference path | **OPEN** | Load test absent. A single long generation blocks all others. |
| G-SEC-1 | API layer | No rate limiting | **OPEN** | No limiter in the request path; no test asserts one. |
| G-OPS-1 | Deployment | No high availability, no failover, no backup automation | **OPEN** | Single process, single host. |
| G-PRIV-1 | Privacy | No external privacy review of the consent/memory/retention design | **OPEN** | Cannot be closed by engineering; requires a reviewer. |
| G-CAP-3 | Product surface | Model cannot perform most tasks the UI framework can display (reasoning, coding, factual recall all measure at or near 0) | **PARTIAL** | M17 added honesty notices; the *capability* is still absent. Not closable until the model improves. |
| G-EVAL-1 | Evaluation | No independent human quality review; L5 BLOCKED | **OPEN** | Needs a real reviewer. |
| G-EVAL-2 | Evaluation | Six-axis scores are single-seed point estimates with no confidence intervals | **OPEN** | M18 adds paired seeds to the volume study but not to the six axes. |
| G-EVAL-4 | Learning verification | M17 generalisation gap was mis-measured and the conclusion inverted | **CLOSED** | See above. |

## P2 — degrades quality or measurability

| ID | Component | Issue | Status |
|---|---|---|---|
| G-CAP-1 | Model | 224,320 parameters; cannot represent factual or reasoning capability | **OPEN** — deliberate, see §"capacity" |
| G-CAP-2 | Model | Vocabulary 512, context 128 tokens; no Han or Kana coverage | **OPEN** — data-driven |
| G-CAP-4 | Generation | Degenerate repetition on greedy decoding (`coure the coure…`), memorised non-word leakage | **OPEN** — M18 samples/decoding study is the next probe |
| G-CAP-5 | Multilingual | 7.9 of 12 scripts represented; no CJK at all | **OPEN** |
| G-ARCH-1 | Architecture | 3 layers / 64 dims is below any published scaling point; no evidence it extrapolates | **OPEN** |
| G-ARCH-3 | Architecture | No long-context mechanism; RoPE/attention variants unstudied | **OPEN** — M18 §5 research |
| G-PRIV-2..5 | Privacy | Retention limits, deletion propagation, export, third-party sharing controls | **OPEN** |
| G-SEC-2..4 | Security | Secret rotation, dependency audit cadence, incident response runbook | **OPEN** |
| G-ARENA-1..4 | Arena | Sample-size floors, anti-manipulation, cross-language fairness, public transparency page | **OPEN** |
| G-PIPE-2..5 | Pipeline | Scheduling, drift detection, rollback automation, monitoring | **OPEN** |
| G-TEST-1 | Tests | 86 tests skip in this environment (see below) | **OPEN** — environmental |
| G-UI-1..3 | UI | Streaming edge cases, long-session memory bounds, accessibility | **OPEN** |
| G-EVAL-3 | Evaluation | Contamination audit is fingerprint-based only | **OPEN** |
| **G-DATA-1** | **Data** | **Training corpus is 3.38 MB. The 10 MB and 30 MB study points in the milestone brief are unattainable. Corpus is 74% biology by bytes and has no CJK.** | **OPEN — new, P1 in effect** |

## P3 — cosmetic / documentation

| ID | Issue | Status |
|---|---|---|
| G-DOC-1 | M17 report retains its (now corrected) overfitting conclusion in the historical text | **OPEN by design** — historical documents are not rewritten; this register supersedes it |
| G-DOC-2 | `M17_REPORT.md` epoch figure rounded to 6.71 while `run.json` stores 6.7148 | **OPEN** — harmless |

---

## Defects found and fixed in M18's own instrumentation

A defect in the measuring instrument is worse than a defect in the model, because it
makes every downstream number wrong while looking authoritative. Three were found.

| ID | Severity | Component | Defect | Fix | Status |
|---|---|---|---|---|---|
| **G-INST-1** | **P1** (measurement) | `skyla/m17/learning_verify.py::level4` | Computed the generalisation gap as *(pooled val) − (in-sample train)*. Two different populations subtracted from each other; 46% of the val loss came from languages absent from training. | Score in- and out-of-distribution separately with one sampling procedure on both sides. OOD reported, not gated. | **CLOSED** |
| **G-INST-2** | P2 | `tools/m18_volume_study.py::_bigram_bpb` | Add-1 smoothing over a 512-token vocabulary was not renormalised. When a context token has fewer than 511 distinct successors, the distribution sums to less than 1, which makes the **baseline look better than it is**. | Explicit renormalisation (S2 in the docstring). Baselines recomputed for all runs; S1 values retained per run for audit. | **CLOSED** |
| **G-INST-3** | P2 (test quality) | `tests/m18/test_volume_study.py` | The first version of the normalisation test asserted that the *old, buggy* formula summed to 1 within 1e-9. The test encoded the bug it was meant to catch. | Rewritten to pin the property (a proper distribution sums to 1) rather than the implementation. | **CLOSED** |

### G-INST-2 measured impact: essentially zero, and that is the honest result

The correction is real but small **on this corpus**:

| Statistic | Value |
|---|---|
| Context tokens in the 3.38 MB training ids | 380 |
| Median count per context token | 2,720 |
| Worst-case unnormalised mass | **0.99970** (0.03% short) |
| Median unnormalised mass | 1.00000 |
| Change in bigram bits/token across all 8 runs | **0.000 to −0.001** |

So: the bug was real, the fix is correct, and it changes no conclusion. Both numbers are
stored in `results.json` (`bigram_bits_val_in` and `bigram_bits_val_in_s1_unnormalised`)
so a reader can verify that rather than take it on trust. Had the corpus been ten times
smaller, the shortfall would have been material — which is why it is fixed now rather
than when it bites.

**The outcome of every comparison is unchanged: no configuration in the study beats the
token bigram.** The correction did not rescue a result and was not applied hoping to.

---

## Accessibility rule for capability display

**Finding:** the M17 UI already satisfies the "do not display capabilities the model
cannot perform" requirement, and M18 verified it rather than assuming it.

| Check | Result |
|---|---|
| Mode/task selectors offering reasoning, coding or factual modes | **none present** — `apps/web/static/chat/index.html` has a single input, no mode switch |
| Capability disclosure | `#capability-banner` element exists and is shown when generation is limited |
| Placeholder functions that appear successful | none found in the chat path |
| Model identity shown to the user | `#model-pill` reports the actual loaded model, not a nickname |

The UI therefore does **not** need a change for M18. It is recorded here so that a
future feature cannot reintroduce a fake mode selector without this table being
contradicted.

---

## G-DATA-1 qualification: the data-volume study changed the picture again

G-DATA-1 was entered as "the corpus is too small". The §4.1 study
(`M18_DATA_VOLUME_STUDY.md`) partly contradicts that reading, and the contradiction is
recorded here rather than smoothed away.

| Regime | Change in held-out bits/token | What it isolates |
|---|---|---|
| Matched tokens, 0.48 → 3.38 MB unique data | **−0.059** | diversity |
| Matched epochs, 261 → 1,837 updates | **−1.406** | exposure |

At a fixed optimizer-update count, **seven times more unique data is worth 0.06
bits/token**. More updates are worth far more: at fixed data, 1.1 → 8.8 M tokens
(1,074 → 8,593 updates) took held-out loss from **7.278 to 5.705 bits/token**, a
**−1.573 bit** improvement, monotone and with no confound. The model is
**update-starved**, not primarily data-starved, at this scale and learning rate.

That effect is also **flattening** — 0.797, then 0.432, then 0.344 bits per doubling —
so neither "more data" nor "more epochs" is an unlimited lever. The next candidate is the
recipe itself (learning rate, optimizer), which is unmeasured.

**Consequences, stated plainly:**

1. **The data-acquisition priority is not withdrawn, but it is no longer first for
   *loss*.** It remains first for **coverage** — no amount of training will teach Han or
   Kana from a corpus that contains none, and that is a factual limit, not a
   hypothesis. The roadmap now separates "more loss reduction" (exposure) from "more
   capability" (coverage).
2. **G-DATA-1 severity stays P1 but its statement is narrowed:** the corpus is
   insufficient for *coverage*, and the evidence for "insufficient for loss" is weaker
   than the pre-flight suggested.
3. **A new gap is opened** for the exposure finding, because it is the more actionable
   constraint and it was not in any prior register.

| ID | Severity | Component | Evidence | Root cause | Correction | Status |
|---|---|---|---|---|---|---|
| **G-TRAIN-1** | **P1** | Training recipe | Matched tokens: 7× data → −0.059 bits. Matched epochs: 24× updates → −1.406 bits. **Experiment C at fixed data and 1.1→8.8 M tokens: 7.278 / 6.481 / 6.049 / 5.705 bits — monotone, causal, flattening** (Δ −0.797, −0.432, −0.344). | The training recipe (SGD+momentum, LR 0.02, cosine, 1 epoch default) is far from converged at the update counts used in every study run before M17's convergence run. | Exposure effect confirmed causally. The remaining unknown is whether the *recipe* (LR, optimizer) moves the curve's level or only its speed — that is M18-ED. **Not yet closed.** | **OPEN** |

**No severity was downgraded to make this neater.** G-DATA-1 and G-TRAIN-1 are both P1
and they are different problems.

---

## The 86 skips

Grouped by cause. None of them is a capability silently skipped.

| Count | Cause | Risk |
|---|---|---|
| 59 | Needs `CAP_SYS_ADMIN`/`CAP_NET_ADMIN` to create network namespaces. The perimeter *is* installed; only namespace-entry assertions cannot run unprivileged. | Low — one test asserts the installed state directly. |
| 21 | cgroup v2 enforcement unavailable on this host's layout. | Low. |
| 2 | Egress allowlist blocks `pypi.org`; cannot test package installation. | Low. |
| 1 | Absent-namespace path cannot be exercised while the perimeter is installed. | Low. |
| 1 | Marked optional; a stronger test covers the behaviour. | None. |
| **86** | | |

**Verification performed (M18 §3):** every test that requires corpus/vocabulary data
was checked for skip-on-missing-data. Those tests *fail* rather than skip when the
data is absent — this was demonstrated by moving the manifest aside and observing
failures, not skips. The skip list contains no data-dependent test.

---

## Capacity

`G-CAP-1` stays open on purpose. M18 does **not** increase parameters. The brief
forbids it without evidence, and the evidence now points at data volume, not
capacity: the model is not saturating its capacity (train≈val in distribution) and
is losing to a bigram only where it has no data. Enlarging the model first would
repeat M17's mistake in the opposite direction.

---

## How to reproduce every claim in this register

```bash
# The correction of record (G-EVAL-4)
/tmp/env4/bin/python -m skyla.m17.learning_verify --only L4        # ~25 s

# Full suite: 2082 passed, 86 skipped, 0 failed
/tmp/env4/bin/python -m pytest tests/ -q -rs

# Data-volume study
/tmp/env4/bin/python tools/m18_volume_study.py --regime both \
    --sizes-mb 0.5 1.0 2.0 3.38 --matched-tokens 1100000 --seed 1
```

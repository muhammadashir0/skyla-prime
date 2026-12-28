# M18 Training and Post-Training Lifecycle

Lifecycle stages A–E as required. For each: what exists today, what the evidence says,
and what must be true before the next stage begins.

The governing rule: **do not begin a stage whose data is inadequate.** Preference
training on 20 votes is not preference training.

---

## Stage A — Pretraining

### A.1 Initialisation

| Item | Implementation | Verified |
|---|---|---|
| Scheme | Scaled normal init per parameter shape | yes — L1 gate passes (loss 0.0777 above ln 512 = 6.238; reproducible exactly across runs, ratio 1.00) |
| Seed control | explicit per-run seed recorded in registry | yes |
| Determinism | bit-identical loss across repeated runs at fixed seed | yes |

The L1 result is the sanity check that matters: an untrained model must score ≈ln(512)
= 6.238 nats. It scores 6.316. A model that initialises badly fails here and no amount
of later training hides it.

### A.2 Large-scale next-token prediction

What exists: one convergence run at 224,320 parameters, 11,718 steps, 11,999,232
tokens, 6.71 epochs over 3.38 MB, 7,445 s, final train 3.5770 / val 5.5758.

**What M18 corrected about this run:**

| M17 reading | M18 measurement | Consequence |
|---|---|---|
| val−train = 2.0 nats = severe overfitting | in-distribution gap **+0.22 nat** | the run was not overfitting |
| more exposure made it worse | loss fell monotonically in distribution | it was still improving |
| needs regularisation | needs **more data** | different intervention entirely |

Re-measured with one sampling procedure on both sides:

| Quantity | nats | bits/token |
|---|---|---|
| train, in-distribution, fixed sampling | 3.708 | 5.349 |
| val, in-distribution, held out | 3.929 | 5.668 |
| val, out-of-distribution | 9.145 | 13.193 |
| token bigram on the same held-out in-dist text | — | 5.789 |

### A.3 Curriculum and mixing

No curriculum is implemented, and none is justified: with 4 sources and 3.38 MB, a
curriculum would be a hyperparameter fitted to noise. Mixing is **proportional to
source bytes**, which is why biology dominates at 74%. `tools/m18_volume_study.py`
stratifies subsets by source so that a volume comparison does not silently change the
mixture — that is the only mixing control that currently exists.

### A.4 Checkpointing

| Item | State |
|---|---|
| Every checkpoint retained | yes — volume study writes `final.json` + `curve.jsonl` per run |
| Registry entry per checkpoint | yes — 29 records, all `EVALUATED`, **0 `APPROVED`** |
| Round-trip verified | yes — save→load→forward produces identical loss |
| Weights hash recorded | yes — `weights_sha256` in every run manifest |
| Checkpoint deletion | never — historical milestones preserved |

`EVALUATED` ≠ `APPROVED`. Nothing in the registry is approved for production, and no
v0.1-era checkpoint is referenced by any runtime path (it remains quarantined).

### A.5 Distributed training

**Not implemented and not planned at this scale.** A 224k-parameter model trains in
141 MB of RAM. Distributed training would add communication failure modes to a system
whose binding constraint is 3.38 MB of data. See `M18_COMPUTE_ROADMAP.md` §7 for when
this changes.

### A.6 Numerical stability

| Check | Result |
|---|---|
| Gradient check, forward | max abs diff **7.286 × 10⁻¹⁷** |
| Gradient check, backward | worst relative error **1.6 × 10⁻⁵** |
| Gradient clipping | implemented, clip 1.0 |
| Non-finite loss | absent across the convergence run and all volume-study runs |
| Peak RSS stability | 140.85 MB flat across runs |

The gradient check is the strongest evidence in the whole project that the learning
system is arithmetically correct. Arithmetic correctness does **not** prove the
learning system is *right* — that is what L1–L5 are for, and L5 is still blocked.

### A.7 Validation and early stopping

Validation runs every `steps/20` steps with 8 batches. Early stopping is **not**
implemented, deliberately: with a single seed and a 79-document val set, early stopping
would fit the noise. The convergence run's val loss flattened after step 1,952 and then
improved slowly — a plateau, not a divergence.

### A.8 Reproducibility

Every run records: seed, steps, batch, context, lr, schedule, warmup, momentum, clip,
eval cadence, tokens processed, epochs, duration, throughput, peak RSS, weights hash,
corpus fingerprint, split fingerprint, tokenizer version, architecture version,
environment. Two runs at the same seed produce identical loss curves.

---

## Stage B — Supervised fine-tuning

**Status: NOT STARTED, and correctly so.**

SFT requires (a) a base model that produces coherent text, and (b) instruction data
that is licensed and reviewed. Neither exists:

- The base model produces `coure the coure the coure…` on greedy decoding — a
  memorised non-word from the training corpus. Fine-tuning a model that cannot form a
  sentence teaches it to imitate the fine-tuning format, not to answer.
- There is no instruction dataset. Authoring one is Stage 1 work.

**Entry condition:** the base model beats a token bigram on held-out in-distribution
text *and* produces coherent multi-sentence output under greedy or beam decoding. It
passes the first and fails the second.

---

## Stage C — Preference optimisation

**Status: NOT STARTED. Explicitly blocked.**

| Requirement | Current state |
|---|---|
| Adequate preference data | Arena exists and records votes; **sample sizes are far below any usable floor** |
| Verified preference provenance | every vote carries model identity, version, timestamp, task category |
| Minimum samples per comparison | **not enforced** — G-ARENA-1 open |
| Staged approach | defined below, not started |

The rule from the brief is binding here: *do not begin complex preference training
with insufficient or unreliable data.* A handful of votes on a model that cannot
produce coherent text cannot distinguish preference from noise.

**Staged plan, when data permits:**

1. **Collect.** Pairwise votes with verified model identity, per category, minimum
   sample floor enforced before any model pair appears on a board.
2. **Measure agreement.** Inter-rater agreement on a held-out set of pairs. If
   annotators do not agree with each other, the labels carry no signal.
3. **Preference model** (Bradley–Terry) fitted *offline*, validated against a closed
   form on synthetic data — already done: BT standard error validated against
   `sqrt(1/W + 1/L)·p(1−p)` (90/10 → 0.03212 vs 0.03000; 30/30 → 0.06455 exact;
   degenerate cases correctly report `identified: false`).
4. **Only then** a first preference-optimisation run, offline and versioned, with no
   live-weight update.
5. **Independent evaluation** against the SFT baseline before anything is promoted.

No live-weight updates from votes, ever. Promotion is offline and versioned.

**A thumbs-up is a preference signal, not proof of correctness.** The BT model ranks
preferences; it does not verify facts.

---

## Stage D — Reasoning

**Status: NOT STARTED. The model scores 0.00 on the reasoning axis.**

This is stated flatly because the brief requires it: *do not treat long
chain-of-thought output as evidence of reasoning quality — evaluate actual
correctness.*

What "actual correctness" would mean here:

| Requirement | Design |
|---|---|
| Verifiable answers | arithmetic, unit tests, execution results, logical entailment — checkable without a judge model |
| Oracle independence | the checker is not SKYLA. A model marking its own work is not evaluation. |
| Scoring | exact-match accuracy with confidence intervals over ≥3 trials, not "looks reasonable" |
| Failure reporting | wrong answers shown, not summarised away |
| No CoT length proxy | token count of the reasoning trace is **not** a metric |

**Entry condition:** a base model that can complete a short chain of arithmetic
correctly at all. It currently cannot.

---

## Stage E — Agents

**Status: NOT STARTED. Design constraint recorded so it cannot be lost.**

The binding rule: **agents must verify completed actions rather than claim success.**

| Concern | Requirement | Why |
|---|---|---|
| Tool interfaces | typed, schema-validated, side effects declared | an untyped tool cannot be verified |
| Planning / decomposition | explicit, inspectable plan before execution | an opaque plan cannot be audited |
| Browser / computer use | sandboxed, no credentials in the loop | prohibited: no credential exposure |
| Memory | per-user isolation, withdrawal supported, never auto-promoted to training data | M17 privacy rules still bind |
| **Execution verification** | every claimed action is confirmed by the **tool's return value**, not the model's description | a model saying "file written" is not evidence |
| Recovery | failed step halts and reports; no silent retry that masks failure | silent retry is how agents lie |
| Permission boundaries | explicit allowlist of actions; anything else requires human approval | |
| Human approval | required for irreversible actions | |

The verification rule has a direct product consequence already enforced in M17: the UI
must not display capabilities the model cannot perform, and there must be no
placeholder function that appears successful. An agent that claims a success it did
not verify is exactly such a placeholder.

---

## Cross-cutting: what is measured vs what is claimed

| Claim | Grade |
|---|---|
| Gradients are correct | **verified implementation** (7.3e-17 / 1.6e-5) |
| Model beats a token bigram in distribution | **SKYLA experimental result** (5.668 vs 5.789) |
| M17's overfitting conclusion was wrong | **SKYLA experimental result**, reproducible |
| Model cannot reason | **SKYLA experimental result** (0.00) |
| Data volume is the binding constraint | **SKYLA experimental result** + Chinchilla/Muennighoff theory |
| Hidden-state geometry shows ablation | **SKYLA experimental result** (L3: present 1.000 / removed 0.500 / replaced 0.000) |
| SFT will produce a helpful assistant | **untested hypothesis** |
| Preference training will improve quality | **untested hypothesis** |
| Agent trajectories will transfer | **untested hypothesis** |
| Human quality is good | **NOT VERIFIED** — no reviewer has been engaged (L5 BLOCKED) |

The last line is the one that must not be quietly dropped. Nothing in this project has
been judged by a human being, and no report may imply otherwise.

# M17 — Learning Pipeline (Consent → Deployment)

Status: implemented in `skyla/m17/pipeline.py` with tests in
`tests/m17/test_arena_pipeline.py`. In this milestone the pipeline is executed up to
the challenger-training gate; no candidate was promoted.

---

## 1. The stage list and why the order is the control

```
collect ─► validate ─► privacy ─► quality ─► dataset ─► train ─► evaluate ─► approve ─► deploy ─► monitor
   │            │          │          │          │         │         │           │         │         │
 gate         gate       gate       gate       gate      gate      gate        gate      gate      gate
```

A stage that fails its gate **stops the pipeline**. `run()` returns at the first
failure and `file_audit()` independently re-checks the manifest, so a stage cannot
appear to pass after an earlier failure:

```
test_arena_pipeline.py::test_gate_audit_catches_pass_after_failure
test_arena_pipeline.py::test_gate_audit_catches_deploy_without_approval
```

The order is not cosmetic. Collection before privacy means privacy sees everything
that could enter; privacy before quality means a rejected record never reaches a
dataset file; approval after evaluation means the human decision is the last thing
standing between a candidate and users.

---

## 2. Stages

### 2.1 collect
Reads `store.training_corpus()`, which returns only conversations where
`consent.training == 1` **and** a live `training_contributions` row exists. Each row
is stamped with a `dataset_snapshot` id at this moment, which is what makes
withdrawal precise later.

Fails when nothing is eligible. This is the pipeline's normal state on a fresh
install, and reporting it as a failure rather than a skip is intentional.

### 2.2 validate
Rejects: `< 40` characters, `> 20 000` characters, `> 15%` non-ASCII (the English
target model must not be trained on scripts `nvtok-v1` cannot represent), and
normalised duplicates.

The duplicate check uses the same normalisation as the corpus manifest
(collapse whitespace, lowercase), so a re-indented copy collides.

### 2.3 privacy
Pattern redaction (credentials, e-mail, long digit runs, phone shapes) plus two
refusals:

- residual identifiers after redaction → fail
- more than half of records needed redaction → fail, with the reason *"the corpus is
  mostly personal data and should not be trained on"*

The second rule is the important one: a high redaction rate is evidence against the
data, not evidence that redaction worked.

### 2.4 quality
Drops conversations with no assistant turn, turns under 2 characters, and turns
where a 20-character head repeats more than once per 25 characters (the degenerate
looping the M14–M16 generation audit found repeatedly).

### 2.5 dataset
Content-addressed: `dataset-{sha256[:16]}.json`. Identical input produces the same
filename and no duplicate file. `verify_dataset_immutability()` recomputes the
fingerprint and checks it against the filename.

### 2.6 train
**Not started automatically.** The pipeline records `{"required": true}` with the
reason *"challenger training requires an explicit compute decision; the pipeline does
not start an unbounded training run"*. This follows the standing constraint against
unbounded training and is the correct place for the decision.

### 2.7 evaluate
Compares recorded `final_val_loss` from the champion and challenger manifests.

- No champion → **fail** ("a first candidate cannot be promoted without a baseline")
- Missing metrics → **fail**
- Challenger not better → **fail**, with the note that *"lower loss alone is not
  sufficient evidence in any case"*

It reads recorded numbers and does not re-run evaluation on test partitions, because
a pipeline that silently re-evaluates on test invites tuning against test data.

### 2.8 approve
Refuses by default. Requires a named reviewer **and** a rationale **and** a passing
generation check. A reviewer cannot override `generation_check=False`, because M16
demonstrated that lower loss coincided with *worse* text (SPM arms emitted LaTeX
boilerplate at lower entropy).

### 2.9 deploy
Refuses unless `approve.passed`. Writes an immutable deployment record containing the
challenger hash, reviewer and rationale.

### 2.10 monitor
`stage_monitor(baseline, current, tolerance=0.25)` flips `rollback: true` and names
the champion to restore when the metric degrades beyond tolerance. The trigger is
deterministic and reported.

---

## 3. Champion / challenger

- The champion is whatever `SKYLA_M17_CHECKPOINT` points at. The pipeline never opens
  it for writing.
- A challenger is trained to a new path (`benchmarks/m17/runs/<id>/`), registered as a
  separate record, and cannot affect serving until `deploy` passes.
- Rollback is a pointer change back to the recorded champion hash, not a re-train.

---

## 4. Immutability

| Artifact | How it is immutable |
|---|---|
| Dataset | content-addressed filename + recomputable fingerprint |
| Deployment record | one file per deployment, never overwritten |
| Champion | only `SKYLA_M17_CHECKPOINT` can change it; the pipeline has no write path |
| Training-data manifest | `records_digest` over all documents; regenerating on a changed corpus produces a different digest |
| Baseline manifest | `baseline.py` refuses to overwrite an existing file (`--verify` instead) |

---

## 5. What has actually been executed in M17

| Stage | Result |
|---|---|
| collect | **FAIL** — no conversation in the fresh M17 store carries training consent |

That is the honest end state. The remaining stages are covered by unit tests that
construct synthetic eligible conversations, so the gates are known to work, but no
production dataset was built and no challenger was trained from user data. Claiming
otherwise would require real opted-in conversations, which do not exist here.

The model evaluation in this milestone uses the **corpus** (M14/M16 splits), not
user contributions. The two paths are separate and are not conflated anywhere in the
code.

---

## 6. Gap register entries

| ID | Item | Severity |
|---|---|---|
| G-PIPE-1 | No challenger has ever been trained through this pipeline | P1 |
| G-PIPE-2 | `evaluate` trusts recorded metrics; it does not re-verify the checkpoint hash it is comparing | P2 |
| G-PIPE-3 | No automatic dataset rebuild after a withdrawal affects a frozen snapshot | P2 |
| G-PIPE-4 | Monitor thresholds are a single scalar; no per-axis regression detection | P2 |
| G-PIPE-5 | No scheduling or orchestration; `run()` is invoked manually | P3 |

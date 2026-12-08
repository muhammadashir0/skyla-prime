# M20 — Continuous Learning Report

**Status: machinery complete and verified end-to-end. No candidate has been approved for
deployment, and that is the correct outcome on current evidence.**

Scope: Milestone 20 §8 (governed improvement), gates G7 (consent-based feedback) and
G8 (governed improvement pipeline). Every number below came from a run in this
repository; nothing is projected or assumed.

---

## 1. Summary

| Question | Answer | Evidence |
|---|---|---|
| Can users give feedback? | Yes, with a category taxonomy | §2, 8 categories, 201 via `POST /api/m17/messages/{id}/feedback` |
| Is feedback automatically training data? | No | feedback table is never read by the training path; §3 |
| Is consent enforced separately? | Yes: store / memory / training are 3 independent flags | §3, `training_eligible()` |
| Is training contribution off by default? | Yes | `consent.training` defaults to 0 |
| Can a candidate actually be trained? | Yes | `skyla/m17/candidate.py`, runs in 12–40 s |
| Can it be evaluated against the champion? | Yes, paired, on a disjoint holdout | §5 |
| Has any candidate passed all gates? | **No** | §6 — 0 of 4 measured configurations |
| Does the pipeline refuse a bad candidate? | Yes, and it once did not | §4, §6 |
| Is deployment reversible? | Yes: record written, monitor stage, rollback signal | §7 |

The headline is not the gate count. It is that **every configuration that lowered
holdout loss also destroyed the text**, and the pipeline now says so instead of
deploying it.

---

## 2. Feedback collection (G7)

`POST /api/m17/messages/{message_id}/feedback`

```json
{"rating": "down", "category": "hallucination",
 "correction": "the answer should say ...", "model_version": "skyla-m19-lr016"}
```

- `rating` — `up` | `down`. Required, so older clients keep working.
- `category` — one of `hallucination`, `incorrect_code`, `missing_context`,
  `wrong_tool`, `language`, `formatting`, `irrelevant`, `other`. Anything else is a 422.
- `correction` — the user's own better answer, ≤4000 chars.
- `model_version` — which checkpoint produced the message being judged.
- `prompt_digest` — derived server-side: a truncated sha256 of the conversation id and
  message timestamp. It groups feedback for review *without* storing a second copy of
  the conversation.

Refusals that matter:

| Input | Response | Why |
|---|---|---|
| `category: "nonsense"` | 422 | an unclassifiable row is one a reviewer has to guess at |
| `correction` with no `category` | 422 `category_required` | cannot be routed to the review queue that would act on it |
| feedback on another user's message | 404 | ownership is checked in SQL, not in the handler |
| correction > 4000 chars | 422 | bounded write |

`GET /api/m17/feedback/summary` returns the caller's own counts by rating and category,
plus the taxonomy, so the UI never has to hardcode it. A second user's summary is
empty — verified.

Every successful response carries:

```json
"training_effect": "none yet: feedback is only used for improvement after consent,
                    validation and the governed pipeline; it never changes weights directly"
```

That string is not decoration. A user who believes a thumbs-down retrains the model has
been misled, and the API says so at the point where they act.

### What is NOT built

- **No feedback review UI.** Categories are collected and summarised; there is no screen
  where a human adjudicates a correction into the preference set. §15 lists this as an
  E2E-matrix gap.
- **No preference pair construction.** Rejected/SFT/preference sets are named in §8C but
  only the SFT-style path exists. A `down` + `correction` currently produces a reviewable
  row, not a training pair.

---

## 3. Consent (G7)

Three independent flags per conversation, all defaulting to **off** for training:

| flag | what it permits | default |
|---|---|---|
| `store` | keep the conversation so the user can reopen it | on |
| `memory` | facts the user confirms may be reused | off |
| `training` | content may enter a *future* dataset after review | **off** |

`PUT /api/m17/chats/{cid}/consent` returns an explanation of each flag, including:
"These are separate permissions. Storing a conversation never opts it into training."

Enforcement lives in one place, `Store.training_eligible()`, and the training corpus is
built only from eligible conversations:

```
conversations: 32      eligible: 26      (6 belonging to an owner who never consented)
consent rows: training=0 → 6 ; training=1 → 26
training_contributions: 26 live, 0 withdrawn
```

The 6 non-consenting conversations were seeded deliberately with a `SECRET-MARKER`
prefix. They did not appear in the corpus, the dataset, or any candidate.

Withdrawal: `POST /api/m17/chats/{cid}/withdraw-training` sets `withdrawn_at` and the
conversation drops out of `training_corpus()`. Contributions already stamped with a
`dataset_snapshot` are recorded as such, because a snapshot that has been used is a
fact and pretending it can be un-used would be a lie.

---

## 4. The pipeline (G8)

`skyla/m17/pipeline.py` — one callable, ten stages, each returning a `StageResult`
(`stage`, `passed`, `metrics`, `reason`). A failing stage stops the run and the manifest
records which one and why.

```
collect → validate → privacy → quality → dataset → train → evaluate
        → generation_check → approve → deploy → monitor
```

Before this milestone the `train` stage was a stub (`required: True, passed: False`).
No candidate could exist, so "governed continuous learning" had no second half. It now
trains, evaluates, gates on human approval, deploys and monitors.

Reachable from the product, not only from Python:

| Route | Purpose |
|---|---|
| `GET /api/m17/admin/pipeline/status` | how much consented data exists; whether a run could start |
| `POST /api/m17/admin/pipeline/run` | run the loop; returns a summary plus the full manifest |

Both require `role == admin`; an operator token gets **403 `admin_required`**, no token
gets **401**. The stage budget is capped at 600 steps at the API boundary, so a web
request cannot start an unbounded run.

A correctly refused promotion returns **HTTP 200**. A governance refusal is a successful
outcome, not a server error — conflating the two is how people learn to retry past gates.

---

## 5. Candidate training and evaluation

`skyla/m17/candidate.py`

- **Continuation, not re-initialisation.** The challenger starts from the champion's
  weights. Starting from random would discard everything M19 established and would not
  be an experiment about improvement.
- **Deterministic split** (85/15 by record, seeded) with separate fingerprints.
- **Paired comparison**: parent and candidate are scored on the *same* holdout byte
  range. A parent blob whose sha256 does not match `parent_weights_sha256` is refused,
  so a candidate can never be compared against a mislabelled baseline.

Guards, each tested:

| Guard | Threshold | Reason |
|---|---|---|
| minimum records | 20 | a handful of examples cannot improve a model and will overfit |
| must contain an assistant turn | — | nothing to predict otherwise |
| max steps | 600 | an HTTP-triggered run must be bounded |
| max wall clock | 12 min | shared 2-core box |
| minimum holdout | 2000 tokens | below this the comparison is noise-dominated |
| existing directory | — | refusing to overwrite a previous candidate |

---

## 6. Result: nothing passes, and that is the finding

Four configurations, measured against the real M19 corpus and against synthetic filler.
"Text intact" is the mechanical generation check (§6.1).

| Data | lr | steps | parent bits | candidate bits | improvement | text intact |
|---|---|---|---|---|---|---|
| real corpus | 0.005 | 200 | 6.2411 | 5.8786 | **+0.3624** | no |
| real corpus | 0.02 | 200 | 6.2411 | 5.5022 | **+0.7389** | no |
| real corpus | 0.05 | 60 | 6.2411 | ~5.7 | ~+0.4 | no |
| synthetic (1 paragraph × 26) | 0.05 | 40 | 5.0890 | 0.9601 | **+4.1289** | no |

**Zero of four both improved and stayed intact.** Every challenger bought its loss
reduction by collapsing:

- `lr=0.02`: `"has a de is a so no so so so so so so so so so so"` — bigram repeat 28–31,
  distinct-2 0.12–0.36
- `lr=0.005`: `"res; res; the codrigress; the clesodrigressssssssssssss"`
- synthetic: answered *"the membrane is a phospholipid bilayer"* to `"Water is"` and
  `"Plants use light"` — memorised the template, distinct-2 **0.93**, which is why
  per-sample diversity could not catch it

### 6.1 The generation gate exists because of the synthetic row

The `+4.1289` candidate was **approved and deployed** earlier in this milestone. The
gate that now blocks it did not exist. The output was newlines, `"1, 1, 1, 1, 1, ..."`,
and one memorised sentence for five unrelated prompts.

Three defects were fixed:

1. `stage_approve(..., generation_check=None)` **approved**. `None` means "not run";
   treating it as acceptable is the whole failure. It is now a refusal.
2. The pipeline trusted the caller's verdict. It now runs the check itself.
3. Per-sample metrics do not separate memorised from real output. Cross-prompt word-bigram
   reuse does: champion **0.229**, memorised candidate **0.563**, threshold **0.40**.

The check's own metrics state what it does not establish: "coherence, factuality, or
usefulness; human review is still required".

### 6.2 What this means

The blocker is not governance. The governance works and correctly refuses. The blocker
is the **training procedure**: 200 steps at lr 0.02 on 30 documents memorises and
degenerates instead of generalising. More gates will not fix that. The next
decision-relevant experiment is a data/objective change — more distinct documents per
optimiser step, and early stopping keyed on the generation check rather than on loss.

---

## 7. Deployment and reversal

- `deploy` writes a record naming the challenger, its sha256, the approving reviewer,
  the rationale and `status: ACTIVE`.
- `monitor` compares the deployed metric against the baseline and raises a rollback
  signal on >25 % degradation.
- The champion is never overwritten. A deployment is a pointer plus a record; reverting
  is repointing to the previous record. `n_approved` remains **0** for the product
  checkpoint, so no user-facing model changed during this milestone.

---

## 8. Reproduction

```
pytest tests/m20/test_candidate_training.py -q     # guards + one real short run
pytest tests/m20/test_generation_gate.py -q        # the gate, including the negative case
pytest tests/m20/test_store_schema.py -q           # schema completeness + idempotent migration

# full loop from Python
python - <<'PY'
from skyla.m17 import pipeline, store
st = store.get_store()
print(pipeline.run(st, champion_path="benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json",
                   reviewer="name", rationale="why", train_steps=60, train_lr=0.05)["status"])
PY
```

Candidate metadata (header, provenance, curve, dataset fingerprint) is committed under
`benchmarks/m20/candidates/`. The `.f64` blobs are not, per the standing rule for
m15–m19; each header carries the weight sha256 a re-run must reproduce.

---

## 9. Honest limitations

1. **No approved model.** 0 of 4. The product checkpoint is still the M19 champion, whose
   own generation fails (M19 gate G6) — reproduced independently here by the new check.
2. **One corpus.** Everything is measured on 451 documents of legal-briefing text. Loss on
   that corpus is a narrow proxy for quality and this report treats it as such.
3. **No preference learning.** §8D names a native preference component; none exists. The
   rejected/preference set split is not built.
4. **The generation check is mechanical only.** It catches empty, garbled, repetitive and
   memorised output. It cannot tell a good answer from a plausible bad one. Human review
   is required and has not been performed.
5. **No scheduled cycles.** §8E asks for scheduled, reproducible, reversible releases.
   Runs are triggered manually; reproducibility comes from stored seeds and fingerprints.
6. **Contradiction detection and licence review** (§8C) are not implemented in this path.

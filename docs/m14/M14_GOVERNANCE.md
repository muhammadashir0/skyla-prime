# M14 — Checkpoint Registry and Governance

Implemented in `skyla/native/registry.py`, tested in `tests/native/test_native_registry.py`
(22 tests).

---

## 1. Why a state machine rather than a score

It is easy to build a training script that writes a checkpoint whenever validation
loss improves. That produces a directory of files and no way to answer "may I use
this one?" A low loss is not evidence of a usable model: it can come from a leaked
split, a mis-tokenised evaluation set, a corrupted checkpoint, or a run whose
hyperparameters were chosen against the test set.

So the registry records a **state**, not a ranking, and the state changes only
through an explicit, attributed, reasoned transition.

## 2. States

| State | Meaning | Loadable? |
|---|---|---|
| `EXPERIMENTAL` | produced by a run, not yet evaluated | for research only |
| `EVALUATED` | test numbers recorded under the pre-registered protocol | for research only |
| `REJECTED` | evaluated and not adopted | for research only |
| `QUARANTINED` | contamination, leakage, or corruption suspected | **never** |
| `APPROVED` | may serve as a production candidate | yes |

`DEPLOYABLE = {APPROVED}`, `BLOCKED = {QUARANTINED}` — the same shape as the prior
milestone's `PRIME_MODEL_QUARANTINE.md`, so the two rule sets do not contradict.

## 3. Legal transitions

```
EXPERIMENTAL ──► EVALUATED ──► APPROVED
     │               │  │          │
     ├──► REJECTED ◄─┘  │          ├──► REJECTED
     │        │         │          │
     └──► QUARANTINED ◄─┴──────────┘
              (terminal)
```

Consequences that are enforced in code, not just documented:

* **`EXPERIMENTAL → APPROVED` is refused.** A run is not a result; a checkpoint must
  pass through `EVALUATED` first, and only `tools/m14_evaluate.py` can produce that.
* **`QUARANTINED` is terminal.** Once contamination is suspected the checkpoint is
  out permanently. `registry.promote` raises on any transition out of it, and
  `require_usable` raises for any blocked state.
* **Approval needs a name and a reason.** Both are mandatory non-empty strings with
  no defaults, so a promotion cannot happen by accident or anonymously.
* **Evaluation results cannot be attached to a quarantined checkpoint**, so a bad
  checkpoint cannot acquire a respectable-looking score.

## 4. Integrity by hash, not by path

Records are keyed by the SHA-256 of the weight payload. Paths and names are
metadata; a file can be replaced or renamed. `registry.verify(key, path)` recomputes
the hash from the file and refuses if it no longer matches what was registered —
so a corrupted or substituted checkpoint cannot be evaluated under an old name.

The hash is computed from a canonical JSON serialisation of
`{schema, config, step, params}`, which is exactly what the trainer hashes, so the
digest inside the checkpoint and the digest in the registry are the same string.
`tools/m14_register.py` re-derives it from the file and refuses to register if it
disagrees with `run.json`.

## 5. Required fields

A record cannot be created without: model id, version, architecture version,
tokenizer version, parameter count, dataset id, dataset fingerprint, split
fingerprint, seed, step count, optimizer config, scheduler config, duration,
environment, weight hash, timestamp, and status.

Missing any of these is a hard error, not a warning. A checkpoint whose provenance
cannot be stated is not a checkpoint worth keeping.

## 6. Immutability and audit

The registry is a JSON file in Git, written in canonical form (sorted keys, sorted
records, fixed indent), so a diff shows precisely which record changed and which
field. Every transition appends to a `history` list with the state, timestamp,
approver, and reason. Records are never deleted: superseding a checkpoint adds a
record, it does not remove one, because the deleted record is the evidence that the
current state was reached legitimately.

## 7. What the registry does *not* do

* It does not decide whether a model is good. It records that a human or a
  documented protocol said so.
* It does not prevent a bad approval — only an unrecorded one.
* It does not verify that reported evaluation numbers are correct. That is the
  evaluator's job and the reviewer's.
* `APPROVED` does not mean "usable in production". It means "may be considered".
  For this model the answer in the final report is **no**, and the state of the
  M14 checkpoint reflects that.

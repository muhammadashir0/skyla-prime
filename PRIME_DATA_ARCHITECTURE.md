# PRIME DATA FOUNDATION — Architecture

Milestone 5. This document describes the subsystem that makes dataset
governance a property of the code rather than a claim in a report.

Everything numeric in this file is produced by a committed module. The producer
is named next to the number.

---

## 1. Why this exists

Milestone 4 closed with two defects that no amount of experiment discipline
could have prevented, because both were structural:

**Leakage.** The corpus version was content-addressed over the repository tree,
so it changed whenever a source file was added. The training text and the
"held out" text were drawn from the same tree. 99% of the evaluation text was
present in training; the leak was worth about 0.21 bits per byte, and the
recorded trigram overlap made that a lower bound.

**Contamination.** A staging admin credential appeared at 29.83% of the v0.1
corpus. The checkpoint trained on it memorised the credential's first token at
7.38× uniform probability. The credential is still not rotated.

Neither problem was a mistake in an experiment. Both were possible because the
data had no identity, no licence, no provenance, and no gate. `skyla/data/`
supplies all four.

---

## 2. The invariant

> A dataset version is its content. Nothing can relabel it, and no commit,
> report or benchmark can change what it contains.

Three mechanisms, in order of strength:

1. **Content addressing.** `DatasetVersion.fingerprint` hashes the sorted
   `(doc_id, source_id, licence_id, sha256(text))` tuples plus the split
   fingerprint (`registry.py:DatasetVersion.fingerprint_all`). The version id
   is derived from that hash. There is no assignable label.
2. **Write-once storage.** `registry.store()` refuses an existing directory
   (`ImmutableVersionError`). There is no update path, so no code change can
   create one by accident.
3. **Verified load.** `registry.load()` recomputes every checksum *and* the
   fingerprint. A dataset edited with matching checksums still fails the
   fingerprint check — asserted by
   `tests/data/test_registry.py::test_consistent_tampering_is_still_detected`.

---

## 3. Module map

| Module | Responsibility | Refusal it owns |
|---|---|---|
| `ids.py` | sha256/blake2b helpers, canonical JSON, CRLF-insensitive normalisation | never uses `hash()` |
| `licenses.py` | 12-entry licence registry, `Rights` (5 independent booleans), `check()` | unknown licence → no rights |
| `sources.py` | source registry, 8 categories, 4 prohibited | prohibited category, unknown licence, missing provenance |
| `secrets.py` | ~40 rules across prose/comment/config/env/PEM/token forms | BLOCK severity fails a build |
| `dedupe.py` | exact SHA-256 + 5-gram shingles + 128-perm MinHash + 32×4 LSH | — |
| `splits.py` | cluster- and source-group-aware partitioning, audit | `SplitError` on impossible ratios |
| `quality.py` | 11 dimensions, weighted geometric composite | gating dimensions can zero the score |
| `registry.py` | immutable versioned datasets | ineligible licence, unregistered source, duplicate id |
| `holdout.py` | protected evaluation sets, append-only | protected doc found in training input |
| `access.py` | the gate: `admit_for_training`, `admit_for_evaluation` | six independent checks |
| `guardian.py` | checkpoint provenance states | contaminated/withdrawn checkpoint load |
| `manifest.py` | training manifests, audit trail, resume verification | unmanifested training, config/manifest disagreement |
| `batching.py` | document-aware windows, deterministic order | window crossing a document boundary |
| `pipeline.py` | frozen corpus → governed version | tampered snapshot, unattributed doc, blocking secret |
| `evaluation_record.py` | benchmark results that carry provenance | uncertified comparison |
| `acquisition.py` | the 7-category acquisition plan, audited | a claim the licence does not grant |
| `cli.py` | `build`, `verify`, `report`, `models`, `holdout` | — |

---

## 4. The gate

`access.admit_for_training()` returns an `Admission` with one `Check` per
question. It never raises on its own; the caller calls
`raise_if_denied()`, so a refusal is always reported with its reasons rather
than swallowed as a traceback.

| Check | Refuses when |
|---|---|
| `approval` | the fingerprint is not in the approved set — **omitting the set is a failure, not a pass** |
| `not_a_benchmark` | every document the run would read is protected evaluation material |
| `holdout` | any document the run would read matches a protected id or content hash |
| `licence` | any document's licence is ineligible or unregistered |
| `provenance` | any source lacks origin, method, date or provenance hash |
| `split` | no split, a failed split audit, or an empty `val`/`test` |

`admit_for_evaluation()` adds the requirement the milestone names explicitly:
**`source_disjoint`**. It fails when the caller does not supply the training
source groups at all, because a result without that information is not a valid
benchmark — it is a number with an unknown meaning.

The holdout check is partition-aware (`partition="train"` by default). It reads
the documents training would actually consume, so registering a benchmark on the
`test` partition leaves the `train` partition trainable. Without that, the first
benchmark registered would make the dataset unusable and nobody would register
one.

---

## 5. Leakage

Two strategies exist and the difference is recorded, not glossed:

- **`source_group`** (used here): whole origins go to one partition. Evaluation
  shares no origin with training.
- **`cluster_cell`** (fallback when fewer than four origins exist): cells of
  `(cluster, source-group)` are dealt independently. Duplicates cannot cross;
  origins can. The split records `source_disjoint: False` and an evaluation
  built on it cannot be certified.

The audit (`splits.audit_split`) reports four things: clusters spanning
partitions, source groups spanning partitions, protected documents outside
`protected`, and duplicate assignments.

One defect was found and fixed during this milestone, and it is worth recording:
protection was originally applied per *cell*. An identical twin filed under a
second source group therefore escaped protection while its original was
reserved. Protection now works on whole **clusters**
(`tests/data/test_splits.py::test_protected_document_drags_its_duplicate_with_it`).

---

## 6. Determinism

Every ordering decision uses BLAKE2b over explicit components, never
`random.Random` for order and never `hash()`.

This is not pedantry. `hash()` on `str` is salted per process, so an order
derived from it differs between runs. A cross-process test caught exactly that
in `batching.py`
(`tests/data/test_batching.py::test_batcher_fingerprint_is_stable_across_processes`).
The corpus pipeline had the same class of bug in a different form: elapsed time
was included in the stage fingerprint, so two identical builds disagreed. Both
are fixed, and both now have a test that runs a second process to prove it.

---

## 7. What this subsystem does not do

Stated so the boundaries are not mistaken for completeness:

- **It does not assess technical accuracy or domain expertise.** Those
  dimensions return `NOT_ASSESSED` with a reason. A heuristic score there would
  be a fabricated measurement.
- **It does not clean a corpus.** If every document comes from one origin, the
  splitter produces an unbalanced split and says so in `notes`.
- **It does not prove a licence.** It records a determined position with a
  confidence value and refuses below a threshold. A licence determination is a
  human judgement; the registry makes that judgement explicit and auditable.
- **It does not rotate the credential.** See `CREDENTIAL_REMEDIATION_STATUS.md`.
- **It does not make SKYLA a competitive model.** The rehearsal is 40 steps with
  one layer and 16 embedding dimensions. It proves the data path, nothing else.

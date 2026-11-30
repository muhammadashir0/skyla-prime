# Provenance model

How the subsystem answers "where did this text come from, and may it be here?"
without relying on anyone remembering.

---

## 1. The four chains

Provenance is recorded at four levels, each of which can be checked
independently of the others.

### Text → doc_id

```
doc_id = sha256(normalise(text))
```

`normalise_text` converts CRLF to LF, so a Windows checkout and a Linux checkout
of the same file agree. It does **not** trim, collapse whitespace or lowercase:
a change to the content is a change to the identity.

Regression test: `test_document_id_stable_across_newline_convention`.

### doc_id → source → licence

Every document names a `source_id`. Every source records:

| Field | Meaning |
|---|---|
| `origin` | where the text came from (path, URL or generator) |
| `collection_method` | how it was obtained |
| `collected_on` | date |
| `provenance_hash` | hash of the collected material |
| `licence_id` | a key into the licence registry |
| `reviewed_by` | who determined the licence position |
| `category` | one of 8, checked against 4 prohibited categories |

`Source.problems()` returns every field that is missing or invalid. A source
with any problem cannot enter a dataset: `registry.build()` refuses it, and
`access._check_provenance` refuses it again at admission. Two checks on the same
property is deliberate — the build path and the gate fail independently.

### source → group

`Source.group_identity()` hashes `(category, origin)`, **not** the source id.

This is the fix for a specific failure mode. A second collection round over the
same origin creates a new source with a new id. If grouping keyed on the id, that
round could land in a different partition and the split would look
source-disjoint while training on one origin and evaluating on the same one.
Grouping by origin makes that impossible
(`test_group_identity_groups_by_category_and_origin`).

### dataset → version

```
fingerprint = sha256(sorted([doc_id, source_id, licence_id, sha256(text)]) + split_fingerprint)
version     = f"{dataset}-{fingerprint[:12]}"
```

The source id participates, so identical text from two origins is two datasets.
The split participates, so identical text with a different partition is a
different dataset. Both are asserted
(`test_source_binding_is_part_of_identity`,
`test_changing_the_split_changes_the_version`).

---

## 2. Why the version cannot drift

The Milestone 4 corpus version was a hash over the repository *tree*. Adding a
test file changed it. That is correct provenance and fatal reproducibility: a
re-run after an unrelated edit scored different data while quoting the old
version. The workaround at the time was a frozen snapshot file under
`experiments/`.

That workaround is now the input, not the mechanism:

```
experiments/corpus_snapshot.txt   (frozen; text sha256 a4351d92…)
        │  verify every per-document hash against the freeze manifest
        ▼
pipeline.parse_snapshot()  ── refuses on mismatch, count mismatch, unknown path
        │
        ▼
registry.build()  ── refuses on ineligible licence, unregistered source, dup id
        │
        ▼
datasets/skyla-corpus/skyla-corpus-dfa32f8b7cb6/   (write-once)
        │
        ▼
registry.load()  ── verifies checksums AND recomputes the fingerprint
```

A rebuild of an unchanged tree produces the identical version id. This is
tested (`test_pipeline_is_deterministic`) and it was tested the hard way: the
rehearsal initially failed because the version already existed on disk, which is
the immutability guarantee doing its job.

---

## 3. What is recorded per training run

`TrainingManifest` (`skyla/data/manifest.py`):

| Field | Source |
|---|---|
| `dataset_version`, `dataset_fingerprint` | the admitted dataset |
| `split_id`, `split_fingerprint` | the partition |
| `source_groups` | per-partition origins, clusters and doc-id hash |
| `tokenizer_fingerprint` | caller |
| `model_fingerprint`, `scoring_fingerprint` | caller |
| `training_config` | steps, batch, lr, seed — verified against the run |
| `expected_updates` | asserted against the updates actually applied |
| `admission` | the gate's six checks and their verdicts |
| `code.commit`, `code.dirty` | git, best-effort, recorded as unavailable rather than assumed |
| `holdout_fingerprint` | which protection list was in force |
| `events` | append-only audit trail with UTC timestamps |

The manifest fingerprint **excludes timestamps**. The same decisions rebuilt a
minute later must hash the same, or the fingerprint is useless as a lookup key
(`test_manifest_fingerprint_ignores_timestamps`).

The checkpoint carries it. `train()` writes `dataset_version`, `manifest_id`,
`split_id`, `tokenizer_fingerprint` and `holdout_fingerprint` into the
checkpoint metadata, and saves `training_manifest.json` beside it. "Which data
produced these weights" is therefore a property of the file.

### Enforcement in `train()`

| Condition | Result |
|---|---|
| no manifest, `require_manifest` default | `ValueError` |
| `require_manifest=False` | runs; result records `manifested: False` |
| config disagrees with manifest | `ValueError`, before any weight moves |
| updates applied ≠ `expected_updates` | `RuntimeError` after the run |

The update count check exists because of a specific Milestone 4 defect: the
cosine schedule reached `lr == 0` on the final step, so a 60-step run performed
59 real updates. That is now counted and compared.

---

## 4. Audit trail of this milestone

| Step | Evidence |
|---|---|
| snapshot parsed, 132/132 hashes verified | `reports/data_governance/dataset_build.json` → `stages.parse` |
| 132 documents attributed to 4 sources | `stages.attribute` |
| 0 blocking, 34 review findings | `stages.scan`, `quality.secrets` |
| 132 clusters, 0.0 redundant fraction | `stages.cluster` |
| split `split-b67f04816489`, source-disjoint | `stages.partition` |
| quality 0.9611, 9 of 11 assessed | `quality.composite` |
| admitted for training | `admission.checks` |
| 40 updates, 40 expected | `reports/data_governance/rehearsal.json` → `training` |
| checkpoint carries provenance | `rehearsal.json` → `checkpoint_provenance` |
| evaluation certified, disjoint | `reports/data_governance/rehearsal_result.json` |

Each of these files is produced by a committed module and can be regenerated.

---

## 5. Known gaps

- `code.commit` is recorded best-effort. In this environment `git` is present but
  `git push` is unavailable, so a run's `dirty` flag may be `true` during
  development. The field exists so that fact is visible rather than assumed.
- The freeze manifest's `n_docs` field is not itself hashed. The pipeline checks
  the recovered document count against it; a tampered `n_docs` alone is caught,
  but the field is not cryptographically bound. Document *content* is.
- Provenance proves *where text came from*, not that the licence determination
  is correct. `reviewed_by` names the human judgement; it does not replace it.

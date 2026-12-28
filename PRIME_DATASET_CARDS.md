# Dataset cards

One card per dataset version. Every figure is reproducible with the command
shown; nothing here is a remembered number.

---

## skyla-corpus-dfa32f8b7cb6

**Status:** admitted for training (train partition only).
**Produced by:** `python -m skyla.data.cli build --store --report reports/data_governance/dataset_build.json`
**Stored at:** `datasets/skyla-corpus/skyla-corpus-dfa32f8b7cb6/`
**Verify with:** `python -m skyla.data.cli verify datasets/skyla-corpus/skyla-corpus-dfa32f8b7cb6`

### Identity

| Field | Value |
|---|---|
| Dataset fingerprint | `dfa32f8b7cb661a0625532ca8d5a6dc6a4180083a5d86f88fbaa81a1716ced12` |
| Documents | 132 |
| Bytes | 1,208,619 |
| Source registry | `srcreg-02bc9e25c339` |
| Licence registry | `lic-7bc2c7f46e6d` |
| Split | `split-b67f04816489`, strategy `source_group` |
| Frozen snapshot read | `v2-65079d9e8791`, text sha256 `a4351d92…56e31` |

The version id is derived from the fingerprint. It was not chosen.

### Provenance

All 132 documents come from the frozen snapshot
`experiments/corpus_snapshot.txt`, whose per-document SHA-256 values were
recorded at freeze time. The pipeline re-verifies every hash on every build and
refuses a snapshot that does not match (`test_pipeline_refuses_a_tampered_snapshot`
changes one byte and expects a refusal).

| Source | Licence | Documents |
|---|---|---|
| `skyla-docs` | MIT | 21 |
| `skyla-scripts` | MIT | 12 |
| `skyla-tests` | MIT | 43 |
| `skyla-source` | MIT | 56 |

`experiments/` is deny-listed in `corpus_policy.py`, so the snapshot cannot feed
back into the corpus it records.

### Split

| Partition | Documents | Source groups |
|---|---|---|
| train | 99 | 2 |
| val | 12 | 1 |
| test | 21 | 1 |

Source-group disjoint: `true`. The `test` partition is registered as a protected
holdout (`hold-9be44e87d369`), 21 documents, so training on it is refused by
`access.admit_for_training(partition="test")` and training on the whole dataset
is refused with `partition=None`.

The `protected` partition is empty. The note attached to the split says so:
the corpus has four origins and four partitions, and a protected partition would
have required a fifth. Reporting that is preferable to inventing one.

### Quality

Composite **0.9611**, status `SCORED`, weighted geometric mean.

| Dimension | Score | Note |
|---|---|---|
| language | 1.0000 | all documents ≥85% Latin script |
| diversity | 0.8787 | normalised entropy over 4 sources (1.2396 bits) and 65 path domains (3.6034 bits) |
| document | 0.9848 | 2 of 132 flagged, both `too_short` (<30 words); no boilerplate-dominant files |
| duplication | 1.0000 | 132 clusters from 132 documents; **0.0 redundant fraction** |
| formatting | 1.0000 | UTF-8, no NULs, longest line ≤2000 chars |
| completeness | 0.7955 | 27 documents end mid-token by the stated rule |
| source | 1.0000 | every required provenance field present, confidence ≥0.8 |
| licence | 1.0000 | every document under MIT, no review flags |
| contamination | 0.9735 | 0 documents blocked, 14 documents carry review findings |
| technical_accuracy | **NOT_ASSESSED** | needs an executable oracle or human review |
| domain_expertise | **NOT_ASSESSED** | needs labelled domain data |

`completeness` at 0.7955 is the weakest scored dimension. The rule flags a
document over 200 characters whose final non-whitespace character is outside a
terminator set (`.!?)]}>'"*|:;,` and a few others). 27 of 132 trip it. Some of
those are true positives — text cut mid-sentence — and some are code files
ending in an identifier or a bare word, which are complete. The rule is stated
explicitly rather than tuned until the number looks better, so a reader can
disagree with it.

### Secret scan

| Severity | Count |
|---|---|
| BLOCK | **0** |
| REVIEW | 34 |
| INFO | 5 |

By rule: `assignment_unquoted` 20, `ini_secret` 5, `http_header_auth` 4,
`json_secret` 3, `basic_auth_url` 1, `env_example_value` 1, `email_address` 5.

Zero blocking findings is the requirement for admission. The 34 review findings
(across 14 of 132 documents) are recorded in the quality report with rule, path
and line — never a value
(`secrets.Finding` has no field for one, asserted by
`test_finding_has_no_value_attribute`).

The review findings are not "probably fine". They are 34 places where a
credential-shaped string appears in a form the scanner cannot rule out. They are
quarantined for review, which is what the milestone asked for, and the review
itself is listed as outstanding work.

### Licence position

Every document is MIT, contributed by this repository. `Rights` records training
use, commercial use, redistribution, modification and attribution
independently; MIT grants all five with attribution.

### Known limitations

1. **One origin family.** All four sources are this repository. Even with
   source-group disjointness, an evaluation here measures generalisation to
   unseen *parts of this project*, not to unseen language.
2. **No external corpus.** Nothing was downloaded. See
   `PRIME_DATA_ACQUISITION_PLAN.md`.
3. **No protected split partition.** Four origins, four partitions.
4. **Token count is not reported as a quality measure.** It is a cost.

---

## Not a dataset: the rehearsal checkpoint

`reports/data_governance/rehearsal-checkpoint/` is the output of a 40-step training
rehearsal used to prove the manifest chain end to end. It is not a model. It has
one layer, 16 embedding dimensions, a byte-level vocabulary and 40 optimizer
updates. Its loss is a check that the data path runs, not a capability claim.

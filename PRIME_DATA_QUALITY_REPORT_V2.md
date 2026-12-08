# PRIME Data Quality Report v2

**Milestone:** 6 · **Dataset:** `skyla-corpus-dfa32f8b7cb6` · **Fingerprint:** `dfa32f8b7cb661a0…` · **Machine-readable:** `reports/data_governance/m6_quality_v2.json`

---

## 1. The score, and what it is not

The dataset's composite quality score is **0.9611**, scored over 9 of 11
dimensions, with `technical_accuracy` and `domain_expertise` **NOT_ASSESSED**.

**This number measures automated governance and data-quality properties.** It
measures licence clarity, provenance completeness, duplication, secret
contamination and formatting consistency. It does **not** measure:

* semantic correctness or factual accuracy;
* pedagogical value;
* language understanding;
* general intelligence;
* whether the corpus is useful for anything.

A corpus of perfectly formatted, fully attributed, entirely duplicated nonsense
would score well on several of these dimensions. The score must not be quoted as
evidence of model capability, and every artefact that carries it also carries this
caveat as a field (`governance_score.note`), so the qualifier cannot be separated
from the number.

---

## 2. The eleven required distributions

### 2.1 Documents by domain (46 leaves, `tax-b6b004d294c2`)

| Domain | Documents |
|---|---|
| `programming.languages` | 44 |
| `programming.testing` | 44 |
| `programming.documentation` | 20 |
| `programming.architecture` | 8 |
| `programming.data_structures` | 6 |
| `instruction_following.structured_output` | 5 |
| `instruction_following.multi_step` | 2 |
| `language.explanation` | 2 |
| `language.general` | 1 |
| **all 37 other leaves** | **0** |

Rolled up: programming 122 · instruction-following 7 · language 3 · mathematics 0 ·
science 0 · general knowledge 0 · multilingual 0. Labelling confidence **0.4924**.

### 2.2 Language distribution

| Script | Documents | Share |
|---|---|---|
| Latin | 132 | 100.0% |

Inventory, not competency. Every document is English; no other language is
represented and no multilingual capability is claimed. The method cannot separate
languages sharing a script, which is stated in the report as `language.method`.

### 2.3 Source distribution

| Source group | Documents | Share |
|---|---|---|
| `skyla-source` | 56 | 42.4% |
| `skyla-tests` | 43 | 32.6% |
| `skyla-docs` | 21 | 15.9% |
| `skyla-scripts` | 12 | 9.1% |

**One origin, four facets.** This is not four sources; it is one repository
partitioned four ways. A quarter of the corpus is the test suite, which is a
legitimate corpus source for the programming area and a poor source for everything
else.

### 2.4 Licence distribution

| Licence | Documents |
|---|---|
| MIT | 132 |
| unverified / UNKNOWN | **0** |

`unverified_fraction = 0.0`. See `PRIME_DATA_LICENSE_AUDIT.md`.

### 2.5 Token and byte counts — as cost, not quality

| Measure | Value |
|---|---|
| Bytes | 1,208,619 |
| Words | 123,493 |
| Mean bytes/document | 9,156.2 |
| Median bytes/document | 6,290.0 |

These are reported as the *cost* of processing. No quality dimension in this report
is a volume measure, and the composite score contains no volume term
(`volume_is_not_quality.note`).

### 2.6 Document-length distribution

| Bucket (words) | Documents |
|---|---|
| <50 | 4 |
| 50–199 | 23 |
| 200–599 | 42 |
| 600–1999 | 48 |
| ≥2000 | 15 |

Mean 935.6 words, median 569.5, range 18–5,571. Mean above median means a right tail:
fifteen long documents carry a disproportionate share of the bytes. Four documents
under fifty words are stubs — configuration fragments and short READMEs — that
contribute almost no training signal per document slot.

### 2.7 Exact duplication

| Measure | Value |
|---|---|
| Unique texts | 132 |
| Duplicate groups | 0 |
| Redundant documents | 0 |
| Redundant fraction | **0.0** |

### 2.8 Near-duplication

5-word shingles, Jaccard threshold 0.8:

| Measure | Value |
|---|---|
| Clusters | 132 |
| Multi-document clusters | 0 |
| Largest cluster | 1 |
| Redundant documents | 0 |
| Redundant fraction | **0.0** |

Caveat that matters for reading this: byte-identical and near-identical are not the
same question, and short repetitive text will not register as a near-duplicate under
5-word shingling. The zero here means "no substantial textual overlap detected",
not "no redundancy exists".

### 2.9 Quarantined records

| Measure | Value |
|---|---|
| REVIEW findings | 34 |
| Documents carrying them | 14 |
| Reviewed | **0** |
| Unreviewed | **14** |
| Excluded from training | **14** |

By rule: `assignment_unquoted` 20, `ini_secret` 5, `email_address` 5,
`http_header_auth` 4, `json_secret` 3, `basic_auth_url` 1, `env_example_value` 1.
BLOCK findings: **0**.

Every one of the 14 is excluded from the training selection. In Milestone 5, 13 of
these documents were in the `train` partition and the quarantine was a report line.
The change from "reported" to "excluded" is the substantive quality improvement in
this milestone, and it is a *reduction* in usable data, not an increase.

### 2.10 Unverified licensing

| Measure | Value |
|---|---|
| Documents with UNKNOWN licence | 0 |
| Fraction unverified | 0.0 |

### 2.11 Completeness

| Measure | Value |
|---|---|
| Documents | 132 |
| Sources | 4 |
| Provenance problems | **none** |
| Fully attributed | **true** |

Every document resolves to a source with an origin, a collection method, a
collection date and a provenance hash. "Complete" here means complete against the
dataset's own provenance claims. It does **not** mean the corpus is complete with
respect to any domain — that is §2.1, and the answer there is "four areas absent".

---

## 3. Human review — NOT ASSESSED

```json
{
  "status": "NOT_ASSESSED",
  "reason": "no qualified reviewer or factual oracle is available in this
             environment; semantic correctness, pedagogical value and factual
             accuracy are therefore unmeasured",
  "n_reviews": 0
}
```

There is no factual oracle, no domain expert and no annotation budget. Semantic
quality is therefore unmeasured, and the report says so rather than substituting a
perplexity proxy, a length heuristic or a model's opinion of its own data.

The quarantine dispositions of §2.9 are *secret-scan* dispositions. Even when one is
recorded, the section stays at `PARTIALLY_ASSESSED` with the note that a secret
finding disposition is not a factual or pedagogical assessment.

---

## 4. Change since Milestone 5

| Measure | M5 | M6 | Note |
|---|---|---|---|
| Documents | 132 | 132 | unchanged |
| Bytes | 1,208,619 | 1,208,619 | unchanged |
| Fingerprint | `dfa32f8b…` | `dfa32f8b…` | **unchanged** |
| Split | 99/12/21/0 | 99/12/21/0 | **unchanged** |
| Composite score | 0.9611 | 0.9611 | unchanged method |
| Documents reportable per domain | 0 | 132 | taxonomy added |
| Domains covered | n/a | 3 of 7 | measured, not improved |
| Training-eligible documents | 99 | **86** | 13 quarantine exclusions |
| Human review | absent | **NOT_ASSESSED** | now explicit |

The dataset did not get better. It got **smaller and better described**, which for a
data-governance milestone is the correct direction. Any framing that presents 0.9611
as an improvement over Milestone 5 would be false: it is the same number computed
the same way over the same bytes.

---

## 5. Regression check

| Suite | Before (`5cf81ca`) | After |
|---|---|---|
| Full | 1289 passed / 86 skipped | **1421 passed / 86 skipped** |
| Data | 247 passed / 4 skipped | **382 passed / 1 skipped** |

One skip disappeared from the data suite because `test_guardian.py:98` no longer
skips; the three checkpoint-weight-gated tests in the earlier discrepancy analysis
are unchanged. All 86 remaining skips are environment-dependent, dominated by ~80
network-namespace tests in `tests/deploy/test_hostfw_remediation.py`.

No historical evidence was rewritten: the Milestone 5 report, the dataset bytes, the
split and the fingerprint are identical to their recorded values.

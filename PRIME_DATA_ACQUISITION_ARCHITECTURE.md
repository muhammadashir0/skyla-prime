# PRIME Data Acquisition Architecture

**Milestone:** 6 — Data acquisition and knowledge expansion
**Status:** Complete for design, ingestion, versioning and validation. **No external data acquired, by design.**
**Baseline commit:** `5cf81ca` (Milestone 5), branch `arena/2a497c0e-skyla-prime`

---

## 1. What this milestone changed

Milestone 5 produced one governed dataset: 132 first-party documents, one mutable
corpus, quality 0.9611 on governance properties. Milestone 6 does not scale it. It
builds the machinery that would let the corpus grow *safely*, and then demonstrates
that the machinery works on the corpus that already exists.

Five capabilities are new, and each was prompted by a defect found during the audit
rather than by a design document:

| Capability | Module | Defect it fixes |
|---|---|---|
| Quarantine as an admission gate | `skyla/data/review.py`, `selection.py` | 13 review-flagged documents were in the `train` partition |
| Versioned 7-area taxonomy | `skyla/data/domains.py` | all 132 documents were unclassified |
| Controlled ingestion, 4 modes | `skyla/data/ingest.py` | acquisition was a script, not a pipeline |
| Frozen domain corpora + mixes | `skyla/data/corpus_sets.py` | one mutable corpus, no constituent record |
| Licences that survive a reload | `skyla/data/registry.py` | reloading any split with cell ids raised a corruption error |

That last one matters for honesty about history: it is a **Milestone 5 bug that no
test covered**, because no dataset with cell-bearing assignments had ever been
reloaded. It is fixed without changing any stored fingerprint, so the Milestone 5
evidence in `PRIME_DATA_FOUNDATION_REPORT.md` remains exactly as recorded.

---

## 2. The pipeline

```
                    ┌──────────────────────────────────────────┐
   candidate source │ catalog.py: 12 candidates, 8 categories  │
                    │ audit() refuses 4 on specific grounds    │
                    └──────────────────┬───────────────────────┘
                                       │ approved + authorised manifest
                    ┌──────────────────▼───────────────────────┐
                    │ ingest.py: local | archive | manifest    │
                    │           | remote (+ injected fetch)    │
                    │   UTF-8 strict · size cap · traversal    │
                    │   check · secret scan · dup check        │
                    └──────────────────┬───────────────────────┘
                                       │ Proposal.promotable ?
                    ┌──────────────────▼───────────────────────┐
                    │ domains.py: label before splitting       │
                    │   override > structure > keywords > code │
                    └──────────────────┬───────────────────────┘
                                       │
                    ┌──────────────────▼───────────────────────┐
                    │ corpus_sets.py: one frozen version per   │
                    │   area; combine() records constituents   │
                    └──────────────────┬───────────────────────┘
                                       │
                    ┌──────────────────▼───────────────────────┐
                    │ selection.py: partition + holdout +      │
                    │   review disposition                     │
                    └──────────────────┬───────────────────────┘
                                       │ granted TrainingManifest
                    ┌──────────────────▼───────────────────────┐
                    │ batching.py: document-aware windows with │
                    │   a separator byte, spans verified       │
                    └──────────────────┬───────────────────────┘
                                       │
                    ┌──────────────────▼───────────────────────┐
                    │ prime/train.py → evaluation_record →     │
                    │   reporting.py (11 distributions)        │
                    └──────────────────────────────────────────┘
```

Every arrow is a function call that can refuse. There is no stage that "warns and
continues": the audit returns problems, the proposal returns `promotable`, the
selection returns `excluded` with reasons, admission returns `denied` with failures,
and the manifest refuses to be built for a denied dataset.

---

## 3. The five design decisions that matter

### 3.1 Quarantine is a selection-time rejection, not a report line

Milestone 5 scanned 132 documents, found 34 REVIEW findings across 14 documents,
and reported them as quarantined. The `train` partition contained 13 of those 14.

Milestone 6 binds each finding to a review record and refuses selection until the
review exists. Measured on the shipped corpus:

```
selection: 86 / 99 train documents
excluded:  not_in_partition 33
           unreviewed_quarantine 13
```

Thirteen documents left the training set on this change. That is the single largest
movement in this milestone, and it is a *reduction*, not a gain.

A review record must name a reviewer, give a rationale of at least twenty
characters, and bind to the SHA-256 of the exact text. The registry is append-only
and tamper-checked on load. A disposition reversal is refused, not overwritten.
Because reviews bind to content, an edited document inherits no disposition — which
is the property that makes "it was reviewed" mean something after an edit.

**There is no reviewer in this environment.** The registry is therefore empty, all
14 documents remain excluded, and `human_review.status` is `NOT_ASSESSED`. The
mechanism is verified by tests using a fixture reviewer; the corpus is not improved
by the verification.

### 3.2 The taxonomy is versioned, immutable, and does not pretend to be a classifier

Seven areas, 46 leaves, `tax-b6b004d294c2`. Six areas have fixed leaves; the
multilingual area has one leaf per language and is measured per language, because
aggregating "multilingual" into a single number would let three documents in one
language stand for competence in a category.

Labelling is tiered and states its own basis:

| Tier | Confidence | Example |
|---|---|---|
| explicit override | 1.00 | a curated mapping |
| structural path | 0.90 | `tests/` → `programming.testing` |
| keyword evidence | 0.15–0.60 | falls as competing domains grow |
| code default | 0.35 | `.py` with no subject evidence → "subject unknown" |
| no evidence | 0.20 | bare `README` → `language.general` |

Two defects were found and fixed while building this, both by looking at output
rather than at code:

* Treating a file extension as a path hint labelled every source file
  `programming.languages`, including the test suite. A suffix says *code*, not
  *subject*.
* Substring keyword matching labelled 24 English documents as multilingual, because
  `die`, `est ` and `les ` occur inside `die`, `per-request` and `handles`. Language
  leaves now require four distinct function words matched on word boundaries.

After both fixes the corpus labels as 122 programming, 7 instruction-following, 3
language, and **0** mathematics, science, general knowledge or multilingual. That
distribution is the honest result and is the reason the expansion plan exists.

### 3.3 Ingestion cannot silently admit an unknown source

Four intake modes, one gate:

* **local** — a directory, sorted, text suffixes only, others recorded as skipped.
* **archive** — zip or tar; path traversal, absolute members and symlinks reject
  the *whole* archive rather than the offending entry, because a partial extraction
  of a hostile archive is not a resumable operation.
* **manifest** — a JSON document listing path, source and text, with an
  `authorization` field whose absence is recorded as a note.
* **remote** — requires both an `authorization` string *and* an injected `fetch`
  callable. The module cannot open a socket. That is not a policy statement; it is
  a missing capability.

Strict UTF-8 throughout: a document that is not valid UTF-8 is refused, never
re-decoded as latin-1. A 2 MB per-document ceiling. `dedupe_against()` reports
exact duplicates by content hash before admission.

`assess()` produces a `Proposal` whose `promotable` is False when the source label
is not the registry, when any document carries a BLOCK finding, or when a remote
intake has no cost assessment. Verified both ways in tests: a known clean source is
promotable, an unknown source is not.

### 3.4 Datasets are frozen constituents, and a mix records what it actually contains

`build_domain_corpus()` labels before splitting, so a document cannot land in a
partition based on a label computed after the split. `combine()` requires at least
two constituents and deduplicates by **content**, not by document id — two area
corpora prefix their ids precisely so ids differ while text does not, and an
id-based dedupe would count one document twice.

`mix_manifest()` reports declared weight *and* `realised_byte_share` side by side.
They disagree, and the disagreement is the point:

| Constituent | Declared | Realised |
|---|---|---|
| `skyla-programming-4fef68217288` (122 docs) | 0.60 | 0.8674 |
| `skyla-instruction_following-c0fef2e6f1eb` (7 docs) | 0.25 | 0.1052 |
| `skyla-language-829dbba58fec` (3 docs) | 0.15 | 0.0274 |

The declared mix is unachievable without subsampling, and subsampling would make
the dataset's contents differ from its constituents. So the mix is recorded as
built and the gap is reported. A pipeline that silently truncated programming to
60% would be lying about its own byte counts.

`verify_frozen()` re-reads every version from disk and separates three failure
modes: *changed* (contents no longer hash to the recorded fingerprint), *missing*,
and *unreadable*. This is what makes "no update may mutate an earlier version"
checkable rather than asserted.

### 3.5 Scaling claims are refused structurally

Three separate places refuse to produce a number that does not exist:

* `reporting.build()` returns `human_review.status = NOT_ASSESSED` with a reason
  when no reviewer is registered. There is no fallback computation.
* `governance_score` carries a mandatory note that 0.9611 measures automated
  governance properties and not semantic correctness, factual accuracy or
  intelligence.
* `smoke_training.not_a_comparison` states that the loss came from a fresh
  initialisation with no baseline on the same schedule, and one seed cannot
  establish a difference.

---

## 4. Verified state

| Check | Result |
|---|---|
| Milestone 5 dataset identity | `skyla-corpus-dfa32f8b7cb6`, `dfa32f8b7cb661a0…`, unchanged |
| Milestone 5 split | `split-b67f04816489`, 99/12/21/0, unchanged |
| Full test suite | **1421 passed, 86 skipped** (was 1289/86 at `5cf81ca`) |
| Data test suite | 382 passed, 1 skipped (was 247/4) |
| Catalog | 12 candidates, 8 categories, 8 approvable, **0 collected**, **0 paid** |
| Domain corpora | 3 frozen versions, all reload and re-verify |
| Combined dataset | `skyla-combined-m6-9f4cf01a43e0`, 132 docs, 1,208,619 bytes |
| Frozen check (`verify_frozen`) | **ok**, 4 versions re-read and re-hashed |
| Clean-checkout reproduction | `ing-860279cf2379`, combined `9f4cf01a43e0`, certified |
| Training selection | 86 of 99, 13 excluded on unreviewed quarantine |
| Protected partition | 0 selected, 21 excluded — test is not readable |
| Batching | 59,390 windows, coverage 0.9992, **spans verified** |
| Smoke run | 30 steps, 30/30 updates, val_bpb 6.3832 → 5.9765 |
| Evaluation | `certified`, disjoint from training |
| Deployable checkpoints | **0 of 5** |

---

## 5. What this architecture deliberately does not do

* It does not fetch anything. Every access mode in the catalog is `not_downloaded`
  except the two in-repository sources, and requirement 4 forbids download before
  licensing and cost approval.
* It does not implement near-duplicate detection beyond the token-shingle method
  already in `dedupe.py`. MinHash/LSH needs a dependency the environment does not
  have, and an approximation presented as exact would be worse than a stated limit.
* It does not train beyond 30 steps. Requirement 9 forbids a full run, and the
  compute proposal explains what a real run would cost.
* It does not resolve the credential. See `CREDENTIAL_REMEDIATION_STATUS.md` and
  `PRIME_DATA_LICENSE_AUDIT.md` §6.

# PRIME Data Acquisition — Master Report

**Milestone 6** · Branch `arena/2a497c0e-skyla-prime` · Baseline `5cf81ca`
**Scope: data acquisition and preparation. Not model scaling. No transformer architecture experiment was begun.**

---

## 1. Result in one table

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Preserve work, verify state, resolve test discrepancy | **done** | §2, §3 |
| 2 | Audit 132 docs, quarantine excluded from training | **done** — and a defect fixed | §4 |
| 3 | Balanced 7-area taxonomy, evolving without rewrites | **done** | `PRIME_DATA_DOMAIN_COVERAGE.md` |
| 4 | Legal acquisition research, 8 source categories | **done** — 12 candidates, 4 refused | `PRIME_DATA_SOURCE_CATALOG.md` |
| 5 | Controlled ingestion, auditable, no silent admission | **done** | `PRIME_DATA_INGESTION_SPEC.md` |
| 6 | Coverage/quality reports, human review separate | **done** | `PRIME_DATA_QUALITY_REPORT_V2.md` |
| 7 | Benchmark holdout protection, not ingestible | **done, verified** | §6 |
| 8 | Separate frozen datasets + recorded mixes | **done** | §7 |
| 9 | Small-scale validation, no full run | **done** | §8 |
| 10 | Credential: excluded, verified, honest status | **done — still NOT ROTATED** | §9 |
| 11 | Use current hardware, propose future compute | **done** | `PRIME_COMPUTE_REQUIREMENTS.md` |
| 12 | Eight deliverable documents | **done** | §11 |
| 13 | Acceptance: regression, committed, preserved | **done** | §10, §12 |

**One result deserves to lead:** the quarantine was a label and is now a gate.
Thirteen review-flagged documents were in the training partition; they are now
excluded. The corpus got smaller.

---

## 2. Preservation and the test discrepancy

Verified at session start, before any edit:

| Check | Result |
|---|---|
| HEAD | `5cf81ca25f4f5e9d4eec9fcc557d610970f97835` |
| Branch | `arena/2a497c0e-skyla-prime` |
| Commits / tags | 76 / 0 |
| `5cf81ca` is an ancestor of HEAD | yes |
| Dataset fingerprint | `dfa32f8b7cb661a0625532ca8d5a6dc6a4180083a5d86f88fbaa81a1716ced12` |
| Split | `split-b67f04816489`, 99/12/21/0 |
| Model registry | `modelreg-509bbe1b535c`, 4 checkpoints, **0 deployable** |

### The discrepancy, resolved

Recorded: 1286/85 on main versus 1286/89 in a clean tree. Measured by running both:

| Tree | Result |
|---|---|
| Working tree at `5cf81ca` | **1289 passed / 86 skipped** |
| Clean tree (`git archive`, 407 files) | **1286 passed / 89 skipped** |

Totals reconcile: 1,375 tests both ways. Exactly **three** tests differ, and all
three are gated on gitignored `checkpoints/` weights:

| Test | Working tree | Clean tree |
|---|---|---|
| `tests/data/test_integration.py:277` | runs | skips |
| `tests/data/test_guardian.py:103` | runs | skips |
| `tests/data/test_guardian.py:110` | runs | skips |
| `tests/data/test_guardian.py:122` | runs | skips |
| `tests/data/test_guardian.py:98` | **skips** ("weights present") | runs |

Net +3 skips in the clean tree. **Every one of the 86/89 skips is
environment-dependent** — predominantly ~80 network-namespace tests in
`tests/deploy/test_hostfw_remediation.py`, plus weights availability and six others.
None is a defect and none is masked.

The earlier recorded figure of 1286/**85** was from the previous commit; 1289/86 is
the current baseline. No historical evidence was rewritten: the discrepancy is
documented here and the Milestone 5 report is untouched.

---

## 3. What changed, and the defect at the centre of it

Five modules were added and one was extended:

| Module | Purpose |
|---|---|
| `skyla/data/review.py` | dispositions bound to text hashes; append-only, tamper-checked registry |
| `skyla/data/domains.py` | versioned 7-area taxonomy; tiered labelling with stated confidence |
| `skyla/data/selection.py` | partition + holdout + review gate; excluded documents carry reasons |
| `skyla/data/ingest.py` | four intake modes, one promotion gate |
| `skyla/data/corpus_sets.py` | frozen area corpora, mixes with declared and realised weights |
| `skyla/data/rigor.py` | bootstrap intervals, difference of means, Hedges-corrected d |
| `skyla/data/catalog.py` | 12 audited candidates, 4 deliberately refused |
| `skyla/data/reporting.py` | the eleven required distributions |
| `skyla/data/batching.py` | extended: separator-delimited windows, span verification |

### The defect

Milestone 5 scanned the corpus and found 34 REVIEW findings across 14 documents,
then reported them as "quarantined". Checking the shipped dataset:

```
13 of the 14 flagged documents were in the `train` partition.
```

Quarantine was a word in a report, not a step in a pipeline. `review.py` and
`selection.py` make it a selection-time rejection, and the effect on the shipped
corpus is measured: **86 of 99 train documents selected, 13 excluded on
`unreviewed_quarantine`, 0 excluded on review disposition because no reviewer
exists.**

A second, latent Milestone 5 defect was found while building this: `_split_from_dict`
dropped `cell_id` when reconstructing assignments, so **no split with cell ids could
ever be reloaded**. `load()` correctly reported the mismatch as corruption. No stored
dataset had been reloaded, so no test caught it. Fixed without changing any stored
fingerprint.

---

## 4. Domain coverage — the honest picture

`tax-b6b004d294c2`, 7 areas, 46 leaves.

| Area | Documents |
|---|---|
| programming | **122** |
| instruction_following | 7 |
| language | 3 |
| mathematics | **0** |
| science | **0** |
| general_knowledge | **0** |
| multilingual | **0** |

Three areas partially covered, four absent. Labelling confidence 0.4924.

Two labelling bugs were found by reading output rather than code: file extensions
were being treated as domain evidence (every source file became
`programming.languages`), and substring keyword matching labelled 24 English
documents multilingual (`die`, `est ` inside `per-request`, `les ` inside
`handles`). Both are fixed and both fixes are pinned by tests asserting the
direction of the error.

No "coverage score" is reported. A single number over seven heterogeneous areas
invites exactly the comparison requirement 6 forbids.

---

## 5. Acquisition — nothing acquired

```
12 candidates · 8 categories · 8 approvable · 2 authorised (both in-repository)
0 collected · 0 purchased · $4,900 of candidates left unauthorised
```

The four refused candidates are the most informative part: a source with no licence,
a source whose licence exists only in marketing copy, an MIT repository with
vendored GPL, and a $4,900 corpus with an unregistered licence. Each fails a
specific check with a specific message.

**No download occurred.** Every external access mode is `not_downloaded`, because
requirement 4 forbids acquisition before licensing and cost approval and no approval
has been granted.

---

## 6. Benchmark protection — verified, not asserted

| Check | Result |
|---|---|
| Training admission for `train` partition | admitted |
| Protected `test` partition selection | **0 documents selected, 21 excluded** |
| Exclusion by document id | tested |
| Exclusion by content hash (same text, different id) | tested |
| Evaluation admission | certified, `disjoint_from_training True` |
| Training with a protected fingerprint in the approved set | refused |

Requirement 7's "training must refuse any dataset whose provenance intersects a
protected benchmark" is enforced in `access.admit_for_training` and `selection.select`.
The protected partition check is not a line in a report; it is a call whose result is
`properly_guarded: True` or a refusal.

---

## 7. Frozen datasets and recorded mixes

Three area corpora and one combined dataset were built, stored and reloaded:

| Version | Documents | Bytes |
|---|---|---|
| `skyla-programming-4fef68217288` | 122 | 1,048,353 |
| `skyla-instruction_following-c0fef2e6f1eb` | 7 | 127,097 |
| `skyla-language-829dbba58fec` | 3 | 33,169 |
| `skyla-combined-m6-9f4cf01a43e0` | 132 | 1,208,619 |

The mix manifest records declared weight **and** realised byte share, and they
disagree:

| Constituent | Declared | Realised |
|---|---|---|
| programming | 0.60 | **0.8674** |
| instruction_following | 0.25 | **0.1052** |
| language | 0.15 | **0.0274** |

The declared mix is unachievable without subsampling, and subsampling would make the
dataset's contents differ from its constituents. So the mix is recorded as built and
the gap is published. `verify_frozen()` re-reads every version and separates
*changed*, *missing* and *unreadable*; the rehearsal runs it over all four versions
and records `ok: True`.

**Reproducibility, verified from a clean checkout.** `git archive HEAD` into an empty
directory (438 files, no `.git`, no stored versions), then one command:

```
ingest:    ing-860279cf2379        (identical run id)
combined:  skyla-combined-m6-9f4cf01a43e0, 132 documents
frozen:    True, 4 versions verified
evaluation: certified
```

The combined dataset was initially built by an ad-hoc script and was *absent* from a
clean checkout — a claimed result that existed on one machine. Folding it into
`m6_rehearsal.run()` is what makes §7 reproducible rather than merely recorded.

One defect: `combine()` deduplicated by document id, not content. Area corpora
prefix ids by area precisely so ids differ while text does not, so one document
could be counted twice. Fixed, with a test that asserts eight records, not nine.

---

## 8. Small-scale validation

| Stage | Result |
|---|---|
| Ingestion, 3 synthetic documents, 1 with a REVIEW finding | `ing-860279cf2379`, promotable, secret path exercised |
| Domain corpora built and stored | 3 versions, all reload |
| Selection | 86 / 99; 13 excluded on quarantine; `sel-e5e992a98d1e` |
| Protected partition | 0 selected, properly guarded |
| Batching | 59,390 windows, coverage 0.9992, **spans verified** |
| Training gate | admitted, manifest `expected_updates` 30 |
| Smoke run | 30 steps, **30/30 updates**, val_bpb 6.3832 → 5.9765, ~40 s |
| Evaluation | `certified`, disjoint from training |
| Full rehearsal wall-clock | **52 s** |

### A third defect, caught by the verification

`window_batches()` concatenated windows from different documents into one flat id
stream. `train()` slices contiguous windows from that stream, so a slice could span
two documents — the precise boundary-crossing the module exists to prevent. The
first span check reported exactly one violation.

Fix: a single separator byte between windows, making each window self-delimiting.
The verifier was also rewritten to be **non-circular** — it no longer trusts the
spans or rebuilds the stream with the code under test; it asks whether each span's
ids occur as a contiguous run inside a single source document. A test proves it
still detects a planted violation.

**The loss is not a result.** `not_a_comparison` is recorded in the artefact: fresh
initialisation, no baseline on the same schedule, one seed. Requirement 9 forbids
reading a lower loss as evidence the corpus is better, and one run cannot establish a
difference in any case.

---

## 9. Credential — still NOT ROTATED

| Item | Status |
|---|---|
| Rotated | **NO** |
| Requested from owning administrator | **NO — no administrator is reachable** |
| Independently confirmed | **NO** |
| Value reproduced anywhere in this milestone | **no** |
| Affected model provenance | v0.1 `1ab02ffb…` CONTAMINATED, not deployable |
| Affected corpus provenance | recorded in `CREDENTIAL_REMEDIATION_STATUS.md` |
| Material excluded from new datasets | yes — BLOCK findings gate admission; 0 BLOCK in corpus |
| Copies verified absent from new corpora | yes — all new versions derive from the same 132 documents |

**Corpus exclusion does not revoke a credential.** Removing a string from a dataset
does not invalidate the secret. No claim of resolution is made, and the status will
read `NOT ROTATED` until an administrator rotates it and that is independently
confirmed.

---

## 10. Regression and verification

| Suite | Before | After |
|---|---|---|
| Full | 1289 passed / 86 skipped | **1421 passed / 86 skipped** |
| Data | 247 passed / 4 skipped | **382 passed / 1 skipped** |

**+132 tests, no regressions, no new skips.** New test modules:
`test_review.py` (16), `test_domains.py` (20), `test_catalog.py` (18),
`test_ingest.py` (25), `test_rigor.py` (13), `test_selection.py` (10),
`test_corpus_sets.py` (15), `test_reporting.py` (15).

Historical evidence unchanged: the Milestone 5 dataset bytes, split and fingerprint
are byte-identical to their recorded values, re-verified this session.

---

## 11. Deliverables

| Document | Contents |
|---|---|
| `PRIME_DATA_ACQUISITION_ARCHITECTURE.md` | pipeline, five design decisions, verified state |
| `PRIME_DATA_SOURCE_CATALOG.md` | 12 candidates, 4 refusals with messages, licence registry |
| `PRIME_DATA_LICENSE_AUDIT.md` | corpus position, four forbidden assumptions as checks, jurisdiction, credential, risk register |
| `PRIME_DATA_DOMAIN_COVERAGE.md` | 7 areas, 46 leaves, labelling tiers, two bugs found |
| `PRIME_DATA_QUALITY_REPORT_V2.md` | eleven distributions, NOT_ASSESSED review, M5-vs-M6 change |
| `PRIME_DATA_INGESTION_SPEC.md` | four modes, safety rules, provenance, versioning, repro |
| `PRIME_DATASET_EXPANSION_PLAN.md` | 4 phases, projections, the multilingual gap |
| `PRIME_COMPUTE_REQUIREMENTS.md` | measured environment, 3 options, the study that justifies them |
| `PRIME_DATA_ACQUISITION_REPORT.md` | this document |

Machine-readable artefacts in `reports/data_governance/`: `m6_rehearsal.json`,
`m6_quality_v2.json`, `m6_domain_coverage.json`, `m6_source_catalog.json`,
`m6_result.json`.

---

## 12. Open, stated, not hidden

1. **Credential not rotated.** Blocked on an administrator who does not exist in this
   environment.
2. **No external data acquired.** By rule, not by omission.
3. **34 REVIEW findings need a named reviewer.** None exists, so all 14 documents
   remain excluded and human review is `NOT_ASSESSED`.
4. **Four of seven domains empty.** Measured, not estimated.
5. **No multilingual source exists** in the catalog. No claim is made.
6. **`technical_accuracy` and `domain_expertise` unmeasurable** without an oracle.
7. **No deployable checkpoint.** 0 of 5.
8. **The corpus is one origin in four facets.** A licence audit over one source is a
   short audit; the mechanism is what this milestone establishes.

---

## 13. Compliance

| Restriction | Compliance |
|---|---|
| No third-party pretrained weights | none used |
| No external AI inference | none used |
| No unapproved acquisition | 0 sources acquired |
| No paid datasets | $4,900 candidate refused |
| No expensive training | 30-step smoke run, ~40 s |
| No firewall modifications | untouched |
| No production deployment | none |
| No transformer architecture experiment | none begun; model config unchanged |
| Stop after data acquisition | stopped; evidence presented |

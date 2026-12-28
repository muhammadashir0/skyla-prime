# PRIME Dataset Expansion Plan

**Milestone:** 6 · **Status: plan only. Nothing in this document has been acquired, and nothing may be until licensing and cost approval is recorded.**

---

## 1. Current position

| | |
|---|---|
| Documents | 132 |
| Bytes / words | 1,208,619 / 123,493 |
| Areas covered | 3 of 7 (partially) |
| Areas absent | mathematics, science, general knowledge, multilingual |
| Sources | 1 origin in 4 facets |
| Training-eligible | 86 of 99 train documents (13 quarantine exclusions) |
| External data | **none** |

The purpose of expansion is not more bytes. A second 1.2 MB corpus from the same
origin would add nothing the model cannot already learn. The purpose is to acquire
material in the four absent areas, from sources whose licence position is
established, using the machinery validated in this milestone.

---

## 2. Sequencing

Phases are ordered by (licence certainty ÷ effort). Nothing in phase *n+1* starts
before phase *n* has a recorded review outcome.

### Phase 0 — authorisation (blocking)

No acquisition begins without:

1. written approval of each source in `PRIME_DATA_SOURCE_CATALOG.md`;
2. confirmation of the cost position (all approved candidates are $0, but the
   one paid candidate stays unapproved);
3. confirmation that someone will serve as the named reviewer for quarantine
   dispositions, since without one every document with a REVIEW finding stays
   excluded.

Phase 0 is a single gate with three conditions. It is not a formality: the reviewer
condition in particular determines whether *any* newly acquired document containing a
credential-shaped string can ever be trained on.

### Phase 1 — `src2-doc-python` (15 MB, CC BY 4.0)

The recommended first acquisition.

| | |
|---|---|
| Licence | CC BY 4.0, explicit statement, per-page PSF notice |
| Cost | $0 · manual/direct download |
| Effect | programming deepens; instruction-following gains worked examples |
| Risk | low; one origin, one licence, small |
| Validation | full ingestion run, secret scan, dedupe against existing, freeze as `skyla-coding-v2` |

This phase is chosen first because it is the least likely to fail, so it exercises
the acquisition path end-to-end before anything expensive is attempted.

### Phase 2 — `src2-edu-openstax` (40 MB, CC BY 4.0)

The only candidate that reaches the two structurally absent areas.

| | |
|---|---|
| Licence | CC BY 4.0 per title; per-title bundled-figure check required |
| Cost | $0 · manual download |
| Effect | **first** mathematics and science coverage |
| Risk | medium: per-title licence variation is exactly the bundled-material failure mode |
| Validation | per-title licence file read and hashed; separate version per title group |

Concretely, this phase creates `skyla-mathematics-*` and `skyla-science-*` with
non-zero document counts for the first time. Even a few hundred documents changes
the taxonomy report from four empty areas to two.

### Phase 3 — `src2-pd-gutenberg` (60 MB, PD-US)

| | |
|---|---|
| Licence | PD-US, confidence 0.90, jurisdictional |
| Cost | $0 · direct download |
| Effect | **first** general-knowledge coverage; long-form prose the current corpus lacks |
| Risk | medium-high: boilerplate must be stripped per file; translations may be separately copyrighted |
| Validation | header/licence block removal verified on a sample; translation copyright check per title; jurisdiction recorded as US-only |

The jurisdiction caveat is why this phase follows OpenStax despite being larger and
more permissive in the US: it is the first source whose clearance is not
jurisdiction-independent, and it should not be the one that establishes the pattern.

### Phase 4 — `src2-code-cpython` (10 MB, PSF-2.0)

| | |
|---|---|
| Licence | PSF 2.0 from the licence file |
| Cost | $0 |
| Effect | programming volume; adds mature library code |
| Risk | medium: `Lib/` vendors MIT/Apache/BSD modules requiring per-file triage |
| Validation | vendored-file inventory, per-file licence read, excluded files listed in the manifest |

### Not planned

* **`src2-sci-arxiv-abstracts`** — per-paper licences cannot be established at
  corpus level; commercial use denied; API terms forbid bulk scraping. Would need a
  per-paper licence join and a publisher-specific determination.
* **`src2-cc0-wikipedia-dump`** — CC BY-SA share-alike over weights is unsettled;
  >20 GB exceeds this environment; commercial use denied. Revisit only with a legal
  determination.
* **Any paid source** — `src2-reject-paid-corpus` remains unapproved.
* **Multilingual data** — no approved candidate exists. See §4.

---

## 3. Target state and how it would be measured

| Area | Now | After phase 2 | After phase 3 | Measure |
|---|---|---|---|---|
| programming | 122 | ~1,200 | ~1,200 | documents per leaf |
| instruction_following | 7 | ~50 | ~50 | documents |
| language | 3 | ~3 | ~400 | documents; length buckets |
| mathematics | **0** | ~150 | ~150 | documents; leaf coverage |
| science | **0** | ~200 | ~200 | documents; leaf coverage |
| general_knowledge | **0** | 0 | ~500 | documents |
| multilingual | **0** | **0** | **0** | per-language counts |

Projections are order-of-magnitude from the candidates' stated volumes, not
measurements. They are here so that the plan can be wrong in a checkable way.

Success is **not** a bigger corpus. It is:

1. four areas with non-zero, leaf-level coverage;
2. a mix whose declared weights are achievable, or an explicit statement of the gap;
3. every new source carrying a licence file hash;
4. no regression in the quarantine gate: newly acquired documents with REVIEW
   findings are excluded, not admitted;
5. the frozen Milestone 5 version still loading and hashing to `dfa32f8b7cb6…`.

Point 5 is the one that will catch a careless implementation. It is asserted by
`corpus_sets.verify_frozen()`.

---

## 4. Multilingual: the gap that stays open

Requirement 3 is explicit that a multilingual claim cannot be made because
multilingual documents exist. Applying that strictly:

* the corpus is 100% Latin script and English in substance;
* every non-English language leaf is at **0**;
* **no candidate in the catalog is a non-English source with an established licence
  position.**

The plan therefore does **not** schedule multilingual acquisition. Listing "TBD"
would imply a source had been identified. None has. Adding multilingual coverage
requires a separate acquisition exercise with its own licence survey, and any claim
about it must be per-language and measured, not aggregated.

---

## 5. Governance carried into expansion

| Rule | Mechanism | Enforced where |
|---|---|---|
| no source without a registered licence | `SourceCandidate.problems()` | `catalog.audit()` |
| no bundled material without a check | same | same |
| no paid source without authorisation | same | same |
| no acquisition before approval | `access_mode = not_downloaded`, `authorized` flag | catalog + Phase 0 |
| no silent admission | `Proposal.promotable` | `ingest.assess()` |
| quarantined material never trained | `selection.excluded['unreviewed_quarantine']` | `selection.select()` |
| no mutation of a frozen version | `store()` refuses; `verify_frozen()` detects | registry + corpus_sets |
| benchmark protection survives growth | holdout registry, content + id matching | `holdout`, `selection` |
| no mix without recorded constituents | `combine()` refuses < 2; mix manifest | `corpus_sets` |

---

## 6. Cost and effort

| Phase | Data | Wall-clock on this hardware | Blocking dependency |
|---|---|---|---|
| 0 | none | 0 | **human approval + a named reviewer** |
| 1 | 15 MB | < 1 hour | Phase 0 |
| 2 | 40 MB, manual per-title | 1–2 days of human download time | Phase 0 |
| 3 | 60 MB, per-title checks | 1–2 days | Phase 0, phase 2 lessons |
| 4 | 10 MB, per-file triage | 1 day | Phase 0 |

All phases are $0 in licence cost. The expensive resource is human review time, and
it is the resource that does not exist in this environment. See
`PRIME_COMPUTE_REQUIREMENTS.md`.

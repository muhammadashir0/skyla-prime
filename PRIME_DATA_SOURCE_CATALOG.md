# PRIME Data Source Catalog

**Milestone:** 6 · **Registry:** `lic-7bc2c7f46e6d` (12 licences) · **Machine-readable:** `reports/data_governance/m6_source_catalog.json`
**Collected: 0 · Purchased: 0 · Authorised: 2 (both in-repository)**

---

## 1. The rule this catalog is built to obey

> Do not assume that downloadable means usable, that a website's terms permit
> training, that an MIT repository licence covers bundled unrelated files, or that
> marketing copy proves a licence.

Those four assumptions are implemented as **audit checks that fail a candidate**,
not as a paragraph of guidance. The catalog therefore ships twelve candidates of
which **four are included specifically to be refused**, because a catalog that
cannot name a source it rejects is not an audit.

```
catalog_audit: 12 candidates, 8 categories, 8 approvable, 0 collected, 0 paid
```

---

## 2. Per-source record

Every candidate records the fourteen fields requirement 4 asks for: origin, licence
identifier **and version**, attribution, modification / training / commercial /
redistribution permissions, collection date, provenance hash, jurisdiction, plus
cost, access mode, volume, language and taxonomy areas. Two fields are additions
that the audit needed:

* **`bundled_third_party` / `bundled_check`** — whether the source vendors files
  under other terms, and what was found when checked. An empty check on a source
  that has bundled files is a failure, not a pass.
* **`cost_usd` / `authorized`** — a non-zero cost without authorisation fails.

---

## 3. Approved candidates (8)

### 3.1 `src2-pd-gutenberg` — Project Gutenberg, US public domain subset

| Field | Value |
|---|---|
| Category | public domain literature |
| Licence | `PD-US`, "US public domain as of 2026", confidence 0.90 |
| Evidence | explicit statement on a licence page |
| Jurisdiction | **United States** |
| Training / commercial / redistribution | yes / yes / yes (US works) |
| Cost | $0 · Access: direct download · **not downloaded** |
| Volume | ~60 MB for a curated 500-title subset |
| Areas | language, general knowledge |

Restrictions recorded: public-domain status is jurisdictional, so the corpus cannot
be treated as globally clear; translations may carry a live copyright separate from
the source work; the Project Gutenberg trademark and boilerplate are themselves
licensed and must be stripped per file.

This is the highest-value candidate. It is also the one where the 0.90 confidence
is doing real work: "public domain" is a legal conclusion about a specific
jurisdiction on a specific date, and the registry refuses to call it 1.0.

### 3.2 `src2-cc0-wikipedia-dump` — Wikipedia (the CC0 category, honestly answered)

| Field | Value |
|---|---|
| Category | cc0_dataset (category examined; candidate is **not** CC0) |
| Licence | `CC-BY-SA-4.0` version 4.0 |
| Training / commercial / redistribution | yes / **no** / yes under share-alike |
| Cost | $0 · Access: direct download · **not downloaded** |
| Volume | >20 GB English; needs selective extraction |
| Areas | general knowledge, language, science, mathematics |

Requirement 3 asks for CC0 sources to be considered. The largest obvious candidate
is not CC0, and record it as CC BY-SA is the finding. Share-alike over trained
weights is legally unsettled, so commercial use is recorded as denied and the audit
enforces that.

### 3.3 `src2-edu-openstax` — OpenStax textbooks, selected titles

| Field | Value |
|---|---|
| Category | educational material |
| Licence | `CC-BY-4.0` version 4.0 |
| Training / commercial / redistribution | yes / yes / yes with attribution |
| Cost | $0 · Access: manual download · **not downloaded** |
| Volume | ~40 MB for mathematics and science titles |
| Areas | mathematics, science, general knowledge |

The only candidate that addresses the two areas where this corpus has **zero**
documents. Per-title check required: figures and photographs are frequently
licensed separately from the text.

### 3.4 `src2-sci-arxiv-abstracts` — arXiv abstracts (metadata only)

| Field | Value |
|---|---|
| Category | scientific publication |
| Licence | per-paper; `CC-BY-4.0` is **not** the default |
| Training / commercial / redistribution | yes / **no** / per-paper |
| Cost | $0 · Access: API · **not downloaded** |
| Volume | ~1 GB of abstracts |
| Areas | science, mathematics |

The clearest instance of "publicly downloadable is not legally usable". Full text is
usually under a publisher's exclusive licence, and arXiv's API terms forbid bulk
scraping without arrangement. Commercial use is recorded as denied because the
per-paper position cannot be established at corpus level.

### 3.5 `src2-doc-python` — Python standard library documentation

| Field | Value |
|---|---|
| Category | technical documentation |
| Licence | `CC-BY-4.0` version 4.0 |
| Training / commercial / redistribution | yes / yes / yes with attribution |
| Cost | $0 · Access: direct download · **not downloaded** |
| Volume | ~15 MB of prose |
| Areas | programming, instruction-following |

The recommended **first acquisition**. Small, permissive, one origin, and it
directly serves the area that already dominates the corpus. A handful of pages
embed third-party examples with their own notices; recorded in `bundled_check`.

### 3.6 `src2-code-cpython` — CPython standard library source (`Lib/`)

| Field | Value |
|---|---|
| Category | software repository |
| Licence | `PSF-2.0` version 2.0, read from the licence file |
| Training / commercial / redistribution | yes / yes / yes |
| Cost | $0 · Access: direct download · **not downloaded** |
| Volume | ~10 MB |
| Areas | programming |

`Lib/` contains vendored modules under MIT, Apache-2.0 and BSD terms. This candidate
passes the bundled-material check *with the caveat recorded*, which is the
difference between an audited entry and an assumed one. Compare §4.3, which fails
on the same axis.

### 3.7 `src2-synth-reasoning` — SKYLA synthetic reasoning corpus

| Field | Value |
|---|---|
| Category | synthetic original |
| Licence | `SKYLA-SYNTHETIC` version 1 |
| Training / commercial / redistribution | yes / yes / yes |
| Cost | $0 · Access: generated · **authorised** |
| Volume | unbounded; value bounded by generator quality |
| Areas | mathematics, instruction-following |

Restrictions recorded: must be reproducible from a committed seed; must never be
presented as naturally occurring text; measures format compliance, not language
understanding. A synthetic corpus that is the *only* corpus overstates capability.

### 3.8 `src2-prop-foundation` — SKYLA first-party corpus (the M5 dataset)

| Field | Value |
|---|---|
| Category | proprietary original |
| Licence | `MIT` as declared in `LICENSE` |
| Training / commercial / redistribution | yes / yes / yes with notice |
| Cost | $0 · Access: in-repository · **authorised** |
| Collection date | 2026-11-30 · Provenance `a4351d92f78fb325…` |
| Volume | 1.2 MB, 132 documents |
| Areas | programming, language |

The Milestone 5 corpus, already frozen and governed.

---

## 4. Refused candidates (4) — and the exact check each one fails

### 4.1 `src2-reject-scraped-forum` — general web forum scrape

```
- licence is UNKNOWN; absence of a licence is absence of permission, not a
  default to permissive
- no licence version recorded; an identifier alone does not identify an instrument
- licence rest on 'unknown', which does not establish training permission
- no jurisdiction recorded; public domain and fair use are jurisdictional facts
```

Fails four checks. An `UNKNOWN` licence grants nothing and is not a neutral
placeholder.

### 4.2 `src2-reject-marketing-dataset` — "open" dataset described only on its page

```
- licence rest on 'marketing_copy', which does not establish training permission
- commercial use relies on 'marketing_copy'; commercial clearance requires one of
  ['explicit_statement', 'licence_file', 'specification']
```

The candidate claims `CC0-1.0` and full permissions. The licence is asserted only in
marketing copy. A registry lookup that found "CC0" would have approved it; the
evidence field is what refuses it.

### 4.3 `src2-reject-mit-with-vendored-gpl` — MIT repository containing vendored GPL

```
- records bundled third-party material but no check of its terms; a repository
  licence does not cover files it vendored in
```

The exact case the milestone names. An MIT licence over a repository root says
nothing about a `vendor/` directory. The audit refuses to guess and requires the
check to be performed.

### 4.4 `src2-reject-paid-corpus` — commercial instruction-tuning corpus

```
- licence 'Proprietary-1.0' is not registered; an unregistered licence grants
  nothing
- costs $4900.00 and is not authorised; no paid acquisition without explicit
  authorisation
```

Two independent refusals: an unregistered licence and an unauthorised cost. Both
would block on their own.

---

## 5. Licence registry

`lic-7bc2c7f46e6d`, twelve entries, each with explicit rights rather than a name:

| Licence | Training | Commercial | Redistribution | Confidence |
|---|---|---|---|---|
| Apache-2.0 | yes | yes | yes | 1.00 |
| CC-BY-4.0 | yes | yes | yes | 1.00 |
| CC-BY-NC-4.0 | yes | **no** | yes | 1.00 |
| CC-BY-SA-4.0 | yes | **no** | yes | 1.00 |
| CC0-1.0 | yes | yes | yes | 1.00 |
| MIT | yes | yes | yes | 1.00 |
| ODbL-1.0 | yes | **no** | yes | 1.00 |
| PD-US | yes | yes | yes | 0.90 |
| PSF-2.0 | yes | yes | yes | 0.95 |
| SKYLA-ORIGINAL | yes | yes | yes | 1.00 |
| SKYLA-SYNTHETIC | yes | yes | yes | 1.00 |
| UNKNOWN | **no** | **no** | **no** | 0.00 |

`UNKNOWN` granting nothing is deliberate: a dataclass default of "permissive"
would have been the single most dangerous line in this repository.

---

## 6. What is not established

* **No source has been read.** Every licence position above is from a primary
  document about the source, not from a copy of the source. When acquisition is
  authorised, the licence file must be re-read from the artefact and its hash
  recorded in `provenance_hash`.
* **No jurisdiction analysis has been done beyond the recorded field.** PD-US is
  recorded at 0.90 for this reason; a German or EU redistribution of the same
  corpus would need a separate determination that this project cannot make.
* **The catalog is not exhaustive.** Eight categories and twelve candidates prove
  the audit works. They do not constitute a survey of what exists.
* **Cost is recorded, not negotiated.** The one paid candidate is listed at list
  price with no authorisation and no vendor contact.

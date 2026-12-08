# PRIME Data License Report — Milestone 7

**465 documents acquired · 4 licences · 0 unverified · 130 files refused for licence reasons**

---

## 1. Position

| Licence | Documents | Training | Commercial | Redistribution | Attribution | Share-alike? |
|---|---|---|---|---|---|---|
| PD-US | 102 | yes | yes | yes | none required | no |
| CC BY 4.0 | 55 | yes | yes | yes | **required** | no |
| MIT | 71 | yes | yes | yes | notice required | no |
| BSD-3-Clause | 226 | yes | yes | yes | notice required | no |

Registry `lic-1d6df98be61b`, 13 entries. Every document's licence was resolved
against this registry by `registry.build()`, which refuses any document whose
licence is absent or ineligible.

**Nothing in this acquisition is share-alike.** No source therefore puts an
unsettled copyleft obligation on model weights — the question Milestone 6 left
open for wiki-derived material does not arise here.

---

## 2. Licences were verified, not assumed

A licence page is not a licence. For each source, `verify_licence_file()` opens
the tarball, finds the named licence file, hashes it, and confirms it contains
the phrase that makes the adjudication valid:

| Source | File | Must contain | Found | sha256 |
|---|---|---|---|---|
| euclid-heath | `LICENSE-PROSE.md` | "public domain" | yes | `b95674db15c0…` |
| biology-textbook | `LICENSE-CONTENT` | "Attribution 4.0 International" | yes | `9e5f1b3c610b…` |
| algorithms-python | `LICENSE.md` | "MIT License" | yes | `4395a1dc4bda…` |
| dialogue-corpus | `license.md` | "Redistribution and use in source and binary forms" | yes | `a3ef744f9a7d…` |

Extraction fails if the file is absent or the phrase is missing. A source whose
licence changed after adjudication cannot be silently re-admitted under the old
terms.

---

## 3. The finding that shaped the acquisition

### 557 of 1,608 files in TheAlgorithms/Python cite Wikipedia

In the trees used here:

| Tree | Files | Citing Wikipedia | Clean |
|---|---|---|---|
| `maths/` | 211 | **135** | 76 |
| `physics/` | 47 | **33** | 14 |

The repository is MIT. Wikipedia prose is CC BY-SA 4.0, which requires
share-alike on derived works and does not permit the commercial use the MIT
licence appears to grant. **MIT over the repository root does not relicense
files whose content was adapted from another source.**

This is precisely the failure mode Milestone 6 named — "an MIT repository
licence does not automatically cover bundled unrelated files" — found in a real
source rather than constructed as a hypothetical.

**Response.** A content rule, tested against the decoded text rather than the
filename, because attribution lives in docstrings:

```python
content_exclude=((r"wikipedia", "derived_from_wikipedia_cc_by_sa"),)
```

130 files were excluded. They are counted in the acquisition result and visible
in `m7_rehearsal.json`. A test constructs the violation and asserts the rule
fires; a second test asserts a clean file is admitted, so the rule cannot be
"reject everything".

**What was not done.** No attempt to determine whether the *prose* in those
files is substantially copied or merely referenced. That judgement needs a
reviewer, the safe default is exclusion, and 130 files of mathematics is a small
price for a licence position that can be stated.

---

## 4. Split licences

Two sources ship content under more than one licence. Both were handled by
taking a subtree whose licence is unambiguous.

### stoicheia — three licences in one repository

| Content | Licence | Taken? |
|---|---|---|
| `heath/` — Heath's 1908 Euclid translation | Public domain | **yes** |
| `mishnah/`, `reading/`, `docs/`, `book/` prose, figures | CC BY 4.0 | no |
| Lean code, scripts | Apache-2.0 | no |

The repository states the public-domain position in its own words: Heath's text
"carries no license from us at all." Taking only `heath/` means one licence
claim, one attribution position, one jurisdiction caveat.

### biology_textbook — code and text

| Content | Licence | Taken? |
|---|---|---|
| `docs/manuscript/unit_*/` chapter prose | CC BY 4.0 | **yes** |
| Python, scripts, figures, tooling | Apache-2.0 | no |

---

## 5. Refused sources and why

| Source | Licence position | Outcome |
|---|---|---|
| **MATH** (Hendrycks) | MIT | **refused: evaluation benchmark** |
| **GSM8K** | MIT | **refused: evaluation benchmark** |
| **OpenBookQA**, **AI2-ARC** | Apache-2.0 | **refused: evaluation benchmarks** |
| DeepMind `mathematics_dataset` | Apache-2.0, clean | **blocked: dependency** — requires numpy/sympy/absl; pypi unreachable |
| Wikipedia dumps | CC BY-SA 4.0 | refused: share-alike unsettled, >20 GB |
| `TheMcSebi/wikipedia-top-corpus` | **claims CC0** over Wikipedia text | refused: **mislabel** — Wikipedia text is CC BY-SA; the CC0 claim cannot be relied on |
| Elsevier / Springer full text | subscription | refused: not authorised |
| OpenStax | CC BY 4.0 | blocked: manual per-title acquisition, no bulk endpoint |
| Project Gutenberg | PD-US | blocked: no GitHub mirror; gutenberg.org unreachable |

### The benchmark refusals matter most

MATH and GSM8K are the obvious mathematics sources. Both are standard
evaluation benchmarks. Ingesting either would have made every future
mathematics evaluation meaningless — and the contamination would have been
invisible in training metrics.

Recording them as refused, with the reason, is more valuable than a slightly
larger corpus.

### The CC0 mislabel

`TheMcSebi/wikipedia-top-corpus` declares CC0-1.0 over a 454 MB corpus of
"most of the top 50,000 Wikipedia pages". Wikipedia text is CC BY-SA 4.0; a
redistributor cannot relicense it by declaration. A registry lookup that found
"CC0" would have approved it. This is the case for checking the licence against
the *content's* provenance, not only against a declared field.

---

## 6. Attribution obligations that now exist

Acquiring CC BY 4.0 and BSD-3-Clause material creates obligations that travel
with any distribution of a model trained on it.

| Obligation | Applies to | Discharged? |
|---|---|---|
| Credit the biology textbook and its authors | CC BY 4.0, 55 docs | recorded, **not discharged in a distribution** |
| Retain TheAlgorithms copyright notice | MIT, 71 docs | recorded, **not discharged** |
| Retain Gunther Cox copyright; no endorsement claim | BSD-3-Clause, 226 docs | recorded, **not discharged** |
| No obligation (public domain) | PD-US, 102 docs | n/a |

This milestone records the obligations. It does not distribute anything, so it
does not discharge them. Any future release of a model trained on this corpus
must carry the notices.

---

## 7. Jurisdiction

Public-domain status is a fact about a jurisdiction and a date. Heath's 1908
translation is recorded at **0.90 confidence**, not 1.0, for that reason: it is
a US determination. A redistribution into another jurisdiction would need its
own analysis, which this project cannot perform.

CC BY 4.0, MIT and BSD-3-Clause are jurisdiction-independent grants from the
rights holder and carry no such caveat.

---

## 8. Quarantine and the review gate

| Measure | Value |
|---|---|
| BLOCK findings | **0** |
| REVIEW findings | 5 across 3 documents |
| Excluded from training pending review | **3** |
| Reviewed by a human | **0** |

All five findings are false positives on inspection: long floating-point
constants (`3.4641016151377544`) trigger the card-number rule in
`maths/euclidean_distance.py` and `maths/weddles_rule.py`, and a dialogue
corpus mentions a password.

They remain excluded. A false positive that a machine decided was harmless is
still an unreviewed security finding, and the gate does not distinguish between
"probably fine" and "reviewed". No reviewer exists here, so they stay out.

---

## 9. What is not established

* **No content review.** Licences were verified; the biology, the mathematics
  and the dialogue were not. A correctly licensed wrong statement is still wrong.
* **No legal advice.** This report records what the artefacts say and how they
  were interpreted. It is not an opinion of counsel.
* **Attribution not discharged.** See §6.
* **The Wikipedia exclusion is conservative, not adjudicated.** 130 files were
  excluded without determining whether their prose is derived or merely
  referenced.
* **Public domain is US-specific.** See §7.

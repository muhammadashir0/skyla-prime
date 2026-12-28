# PRIME Knowledge Acquisition — Master Report

**Milestone 7** · Branch `arena/2a497c0e-skyla-prime` · Started at `718de95` · Commit `6209110`
**Objective: give SKYLA real knowledge, not merely a larger number of tokens.**

---

## 1. Verdict

**The milestone is COMPLETE for mathematics, science, language and multilingual.
It is PARTIALLY BLOCKED for general knowledge.**

| Requirement | Status |
|---|---|
| Actual new sources acquired | **4 sources, 465 documents, 4.93 MB** |
| Licensing verified | **4/4** — from licence files inside the artefacts, not web pages |
| New content passes governance | **yes** — 0 BLOCK, 0 unverified licences, 0 benchmark leakage |
| Empty domains populated | **3 of 4 populated**; general knowledge remains empty |
| Domain coverage measured | **yes** — per leaf, per language, with empty leaves named |
| Duplicates and leakage controlled | **yes** — 0 cross-domain, 1 near-dup pair found and explained |
| Dataset versions reproducible | **yes** — restored from pinned commits and hashes |
| Combined corpus reproducible | **yes** — from a clean checkout |
| Full regression passes | **1449 passed / 86 skipped** |
| Committed and preserved | **yes** |

The one unmet expectation — general knowledge — is a sourcing blocker, not an
execution failure. It is reported in `PRIME_ACQUISITION_BLOCKERS.md` with the
four specific routes tried and why each failed.

---

## 2. Starting conditions, verified

| Check | Result |
|---|---|
| HEAD at start | `718de95e0030f2ec5e97070b759e516e030646f7` |
| Working tree | clean |
| Milestone 5 dataset | `skyla-corpus-dfa32f8b7cb6`, `dfa32f8b7cb661a0…`, 132 docs — **unchanged** |
| Milestone 6 combined | `skyla-combined-m6-9f4cf01a43e0`, 132 docs — **unchanged** |
| Taxonomy v1 | `tax-e9c6235dc371`, 46 leaves — **unchanged** |
| Licence registry | `lic-7bc2c7f46e6d`, 12 licences |
| Protected evaluation | `hold-9be44e87d369`, 21 documents |
| Preservation bundle | `/home/user/v060-m6-preserved`, 47 files checksum-verified |

Two later changes are recorded rather than hidden: taxonomy v2 was added (v1
untouched), and the licence registry gained BSD-3-Clause, moving its id to
`lic-1d6df98be61b`. Existing datasets keep the registry id recorded in their own
manifests.

---

## 3. What was acquired

| Source | Licence | Licence read from | Documents | Bytes |
|---|---|---|---|---|
| Euclid's Elements, Heath 1908 | **PD-US** | `LICENSE-PROSE.md` | 102 | 151,109 |
| Introduction to Biology | **CC BY 4.0** | `LICENSE-CONTENT` | 55 | 3,587,132 |
| TheAlgorithms/Python (maths, physics) | **MIT** | `LICENSE.md` | 71 | 170,711 |
| ChatterBot dialogue corpora | **BSD-3-Clause** | `license.md` | 237 | 1,021,946 |

Every source is pinned to a 40-character commit SHA and a 64-character tarball
hash. `verify_licence_file()` re-opens the archive and confirms the licence file
still contains the terms that were adjudicated, so the claim is a property of the
bytes rather than a note in this report.

**No source is share-alike.** That was a selection criterion, not luck: a CC
BY-SA source would put an unsettled obligation on model weights, which is
exactly the question Milestone 6 deferred.

### Why no programming or general-knowledge source

The `programming` corpus is **omitted deliberately**. The only new source with
programming content is TheAlgorithms, and both trees taken from it (`maths/`,
`physics/`) are better classified as mathematics and science. Filing the same
bytes under `programming` too would put identical documents in two constituents
of the combined dataset — the thing requirement 7 asks to be verified absent.
Milestone 6's programming corpus (`skyla-programming-4fef68217288`, 122 docs)
stays frozen and unchanged.

---

## 4. Coverage before and after

| Area | Milestone 6 | Milestone 7 | Change |
|---|---|---|---|
| mathematics | 0 | **159** | +159 |
| science | 0 | **69** | +69 |
| language | 3 | **20** | +17 |
| multilingual | 0 | **206** (28 languages) | +206 |
| general_knowledge | 0 | **0** | **unchanged — blocked** |
| programming | 122 | 122 (frozen) | 0 |
| instruction_following | 7 | 7 (frozen) | 0 |

Four of seven areas populated, up from three. **35 of 71 taxonomy leaves are
empty** and are named individually in the coverage artefact rather than averaged
away.

The multilingual number deserves care: 206 documents across 27 non-English
languages, but they are short dialogue exchanges, not prose. Per-language counts
range from 18 (Italian, Korean, Ukrainian) to 1 (Thai, Urdu, Yoruba, Hinglish).
Each is measured separately because aggregating would let one document stand for
a language.

---

## 5. The licensing work was the substance

Anyone can download a tarball. What took review was deciding which bytes may be
used.

### 5.1 The finding that mattered

**557 of TheAlgorithms/Python's 1,608 files cite Wikipedia.** In the two trees
used here: 135 of 211 `maths/` files and 33 of 47 `physics/` files.

Wikipedia prose is CC BY-SA. The repository's MIT licence does not relicense
files it vendored or adapted. An MIT root licence applied to the whole tree —
which is what a naive acquisition would do — would have taken 130 documents
under a licence they are not under.

The fix is a **content** rule, not a path rule: 130 files were excluded because
their text contains an attribution to Wikipedia. The exclusion is counted in the
result, and a test constructs the violation to prove the rule fires.

### 5.2 Split licences

Two sources ship one root licence over content under several.

* **stoicheia**: `LICENSE` (Apache-2.0) covers the Lean proofs, `LICENSE-PROSE.md`
  covers their commentary under CC BY 4.0, and Heath's 1908 translation is public
  domain and "carries no license from us at all". Only `heath/` was taken, under
  PD-US.
* **biology_textbook**: code Apache-2.0, manuscript text CC BY 4.0, stated in
  `LICENSE-CONTENT` and the README badge. Only `docs/manuscript/unit_*/` prose
  was taken.

### 5.3 What was refused

| Candidate | Why not |
|---|---|
| MATH (Hendrycks) | **evaluation benchmark** — cannot enter training at all |
| GSM8K | **evaluation benchmark** |
| OpenBookQA, AI2-ARC | **evaluation benchmarks** |
| DeepMind `mathematics_dataset` | licence clean (Apache-2.0) but the generator needs numpy, sympy, absl, and pypi is unreachable |
| Wikipedia dumps | CC BY-SA; share-alike over weights unsettled; >20 GB |

The benchmark refusals are the most important line in that table. MATH and
GSM8K are the obvious mathematics sources and taking either would have
contaminated the evaluation surface permanently.

---

## 6. Datasets produced

| Version | Documents | Bytes | Split |
|---|---|---|---|
| `skyla-mathematics-v7-c8b4ff0b5f5d` | 159 | 277,308 | 102/0/57 |
| `skyla-science-v7-91be3fbd0ed1` | 69 | 3,631,644 | 55/0/14 |
| `skyla-language-v7-6cc5f70696c7` | 20 | 224,610 | 20/0/0 |
| `skyla-multilingual-v7-7728a31858c5` | 206 | 792,843 | 206/0/0 |
| **`skyla-knowledge-v7-497fabc5fd92`** | **454** | **4,926,405** | **328/55/71** |

Combined mix, declared versus realised:

| Constituent | Declared | Realised | Documents |
|---|---|---|---|
| science | 0.25 | **0.7372** | 69 |
| multilingual | 0.25 | 0.1609 | 206 |
| mathematics | 0.25 | 0.0563 | 159 |
| language | 0.25 | 0.0456 | 20 |

Equal weights over unequal sizes cannot be achieved without subsampling, and
subsampling would make the dataset differ from its constituents. The mix is
recorded as built and the four-fold gap is published rather than concealed. 69
biology chapters outweigh 159 short algorithm modules because prose is heavier
than code.

**Three frozen versions have empty val/test partitions.** Their split notes say
why: a single-origin corpus cannot supply source-group-disjoint partitions, and
the splitter refuses to fake one. This is correct behaviour, and it means
those three corpora are usable for training but not for evaluation.

---

## 7. Quality

| Measure | Value |
|---|---|
| Documents / bytes | 454 / 4,926,405 |
| Licences | PD-US 102, CC BY 4.0 55, MIT 71, BSD-3-Clause 226 |
| Unverified licences | **0** |
| BLOCK findings | **0** |
| REVIEW findings | 5 across 3 documents, all excluded from training |
| Exact duplicates | 0 |
| Near-duplicate clusters | 1 pair (Hindi `coversations.yml` / `greetings.yml`) |
| Cross-domain duplicates | **0** |
| Length: median bytes | 200–599 bucket, 209 documents |
| Human review | **NOT ASSESSED** |

All five REVIEW findings are false positives — long floating-point constants in
`euclidean_distance.py` and `weddles_rule.py` trigger the card-number rule, and a
dialogue corpus mentions a password. They are excluded from training until
reviewed, which is the mechanism working as designed.

**Human factual and technical review remains NOT ASSESSED.** No qualified
reviewer or factual oracle exists here. Nothing in this milestone claims the
biology textbook is correct biology, the Euclid transcription is faithful, or
the dialogue is idiomatic. Those are review questions, not acquisition
questions.

---

## 8. Controlled training rehearsal

| Stage | Result |
|---|---|
| Acquisition from pins | 4 sources, 465 documents |
| Cross-domain duplication | 0 collisions, 454 unique texts |
| Training selection | 382 documents across 4 domains |
| Benchmark separation | **verified** — 0 protected documents in any corpus |
| Batching | 69,439 windows, coverage 0.9976, **spans verified** |
| Smoke run | 30 steps, **30/30 updates**, bpb 6.3577 → 6.1649 |
| Evaluation admission | admitted, source-disjoint, 2 evaluation groups |
| Frozen check | **ok**, 5 versions re-read and re-hashed |

The smoke run took ~40 s on 2 CPUs. **Its loss is not a result.** The artefact
carries the statement: fresh initialisation, no baseline on the same schedule,
one seed. Requirement 8 forbids reading a lower loss as evidence the corpus is
better, and a 30-step run cannot support any comparison at all.

---

## 9. Credential — still NOT ROTATED

| Item | Status |
|---|---|
| Rotated | **NO** |
| Requested from owning administrator | **NO — none reachable** |
| Independently confirmed | **NO** |
| Value reproduced anywhere in this milestone | **no** |
| Affected material excluded | yes — BLOCK findings gate admission; 0 BLOCK in acquired corpora |
| Copies verified absent | yes — new corpora derive only from the four pinned artefacts |

Corpus exclusion does not revoke a credential. No claim of resolution is made.

---

## 10. Defects found and fixed

1. **`name.lstrip("./")` disarmed the traversal check.** `lstrip` strips
   *characters*, not a prefix, so `"../../etc/passwd"` became `"etc/passwd"` and
   the path-escape test that ran on the result saw a harmless relative path.
   Replaced with an explicit prefix-stripping helper; a test pins it.
2. **The keyword labeller misclassifies acquired material.** It labelled 65 of
   69 biology chapters `programming`, because a `.md` file under `docs/` looks
   like documentation to a path heuristic. Fixed by using the taxonomy's
   override tier with an editorial per-source mapping, and by recording both
   numbers so the disagreement is visible.
3. **A `programming` constituent would have duplicated mathematics and science.**
   Caught while reviewing the mix; the corpus is omitted and documented.
4. **`benchmark_separation_verified` initially asserted the wrong thing** —
   that a dataset's own `test` partition must select nothing. That conflates a
   held-out slice with the protected benchmark. Corrected to test what matters:
   no registered protected document appears anywhere in the acquired corpora.

---

## 11. Deliverables

| Document | Contents |
|---|---|
| `PRIME_KNOWLEDGE_ACQUISITION_REPORT.md` | this document |
| `PRIME_DOMAIN_COVERAGE_V2.md` | per-leaf and per-language coverage, empty leaves named |
| `PRIME_DATA_SOURCE_MANIFEST.md` | four sources, commits, hashes, extraction policies |
| `PRIME_DATA_LICENSE_REPORT.md` | licence verification, the Wikipedia finding, refusals |
| `PRIME_COMBINED_CORPUS_REPORT.md` | constituents, mix, duplication, reproducibility |
| `PRIME_DATA_QUALITY_REPORT_V3.md` | quality measures, honest NOT ASSESSED |
| `PRIME_ACQUISITION_BLOCKERS.md` | general knowledge and every other refusal |

Machine-readable, in `reports/data_governance/`: `m7_rehearsal.json`,
`m7_coverage_summary.json`, `m7_domain_coverage.json`, `m7_quality_v3.json`.

---

## 12. Open, stated, not hidden

1. **Credential not rotated.** Blocked on an administrator.
2. **General knowledge is empty.** No licensed source found; four routes tried.
3. **Science is biology-only** (55 of 69). Chemistry appears in a single
   algorithm; physics in 14 modules. Neither is textbook-grade.
4. **Mathematics has no probability/statistics depth** — 6 leaves touched, 2 with
   fewer than 5 documents.
5. **No source is textbook-grade beyond biology.** Euclid is 1908 scholarship;
   the algorithms tree is educational code.
6. **Three corpora cannot supply evaluation partitions** — single origin.
7. **Human review NOT ASSESSED.** No reviewer exists.
8. **REVIEW findings are unreviewed**, so 3 documents are excluded.
9. **The corpus is still small**: 4.93 MB against a target that would need
   hundreds of MB to teach a domain.

---

## 13. Compliance

| Restriction | Compliance |
|---|---|
| Only legally authorised material | 4 sources, each with a verified licence |
| No scraping restricted sites | GitHub codeload only, at pinned commits |
| No access-control bypass | none attempted |
| No purchased datasets | $0 spent |
| No unclear licences accepted | 130 Wikipedia-derived files excluded |
| No private info / credentials | BLOCK gate; 0 found |
| No large download without assessment | 21 MB total, hash-verified |
| No substantial training run | 30 steps, ~40 s |
| No model scaling or architecture experiment | none begun |

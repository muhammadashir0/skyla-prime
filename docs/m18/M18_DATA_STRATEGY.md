# M18 Data Strategy

**Governing constraint, restated:** no scraping that violates licences, access
restrictions or privacy. No third-party pretrained-model output as a default
foundation. Synthetic data must be specified, verified, licensed, and kept out of the
independent evaluation sets. Splits are source-group level, never random by token
window.

---

## 1. The corpus as it exists today — measured, not assumed

From `docs/m17/M17_TRAINING_DATA_MANIFEST.json`, fingerprint `1bedd64a…a52189`:

| Partition | Documents | Tokens | Bytes |
|---|---|---|---|
| train | 319 | 2,144,294 | 3.38 MB |
| val | 79 | 326,379 | 0.50 MB |
| test | 53 | 346,686 | 0.59 MB |
| **total** | **451** | 2,817,359 | **4.9 MB** |

Composition of the **training** split by source:

| Source | Docs | Bytes | Share of bytes |
|---|---|---|---|
| `src7-biology-textbook` | 41 | 2.80 MB | **74.3%** |
| `src7-dialogue-corpus` | 136 | 0.72 MB | 19.1% |
| `src7-euclid-heath` | 87 | 0.13 MB | 3.4% |
| `src7-algorithms-python` | 55 | 0.12 MB | 3.2% |

This is the single most important table in the document. **One biology textbook is
three-quarters of everything the model has ever read.** Code and mathematics together
are 6.6%.

### Script coverage (characters, whole corpus)

| Script | Characters | Share |
|---|---|---|
| Latin | 3,364,233 | 93.2% |
| Arabic | 128,242 | 3.6% |
| Cyrillic | 47,485 | 1.3% |
| Hangul | 25,959 | 0.7% |
| Bengali | 9,175 | 0.25% |
| Devanagari | 3,190 | 0.09% |
| Hebrew | 2,690 | 0.07% |
| Thai | 255 | 0.007% |
| **Han** | **0** | **0** |
| **Kana** | **0** | **0** |

Two of the largest writing systems on Earth are entirely absent. No encoding or
tokenizer work can fix that: there is nothing to tokenise. This is reported as a data
gap, not smoothed over with a claim of "multilingual support".

### What the split is, and what it protects

The M14 split is **source-group level**: no document crosses a partition boundary, and
the manifest records **0 cross-partition duplicate groups**. The multilingual dialogue
rows live in val/test only — which is why the model scores 13.19 bits/token there and
why M17 mistook that for overfitting (G-EVAL-4).

That design is *correct*: it is a genuine held-out language test. What was wrong was
scoring it together with in-distribution text and calling the sum "the" validation
loss. M18 keeps the split and fixes the reporting.

---

## 2. The gap between the plan and the data

The milestone's data-volume study proposes 3 / 10 / 30 MB. Only the 3 MB point is
attainable. `tools/m18_volume_study.py` refuses to invent the others:

```
WARNING: asked for 3.77 MB but only 3.38 MB exists; sizes above the corpus are skipped
  3.77 MB: SKIPPED - not enough distinct data (3.38 MB available). No filler is synthesised.
```

Padding a corpus to hit a study point — by duplication, by synthetic filler, or by
scraping whatever is reachable — would corrupt the only measurement that matters. So
the study runs 0.5 / 1.0 / 2.0 / 3.38 MB and states that 10 and 30 MB are blocked on
acquisition.

**Blocked on data, not on compute.** One epoch over 3.38 MB takes ~9 minutes on the
current CPU. The hardware would handle 30 MB in 80 minutes. What is missing is 26 MB
of text we have the right to train on.

---

## 3. Per-source-type plan

For each type: what we would use, what the licence position is, how it is collected,
how it is quality-filtered, and whether it is currently present. "Present" means it is
in the corpus today.

| Type | Intended source class | Licence position | Collection | QC | Dedup | **Present** |
|---|---|---|---|---|---|---|
| Web text | Not planned — highest contamination and licence risk | varies, often unclear | — | — | — | no |
| Books | Public-domain (pre-1929, government works) | public domain, verifiable per title | Project Gutenberg / Internet Archive public-domain scans, manually curated | chapter integrity, OCR errors, boilerplate strip | MinHash + exact | partly (biology textbook) |
| Papers | Open-access (arXiv, PMC OA, DOAJ) | per-paper licence recorded verbatim (CC-BY etc.) | arXiv bulk / OAI-PMH | LaTeX-to-text, table/figure loss flagged | MinHash | no |
| Mathematics | Public-domain texts, open problem sets | public domain / CC | curated | notation normalisation | exact | partly (Euclid) |
| Code | Permissively licensed repos (MIT, Apache-2.0, BSD) | SPDX identifier per repo, stored | GitHub API filtered by `license:` qualifier — **no unlicensed code** | parse-check, no generated/minified files, no vendored deps | exact + near-dup | partly (algorithms) |
| Documentation | CC-BY / CC0 docs sites | explicit | official docs exports only | nav/boilerplate strip | MinHash | no |
| Structured | Public datasets (CSV/JSON) | per-dataset licence | official releases | schema check, units | exact | no |
| Multilingual | Wikipedia dumps (CC-BY-SA), public-domain literature | CC-BY-SA requires attribution — recorded | official dumps | per-language size floor | MinHash within language | yes (8 scripts, thin) |
| Conversation | **Own collected, consented** | first-party, consent recorded | product interaction under explicit consent | PII screen | exact | yes (dialogue corpus) |
| Image-text | Public-domain / CC images with captions | per-image licence | Wikimedia Commons filtered by licence | caption quality, resolution | perceptual hash | no |
| Audio | CC / public-domain speech | per-clip licence | Common Voice (CC0) | transcript match, SNR | exact | no |
| Video | Not planned at this stage | — | — | — | — | no |
| Instruction | **Own authored** + openly licensed (e.g. CC-BY) | first-party authorship recorded | human-written | dual review | exact | no |
| Tool/agent trajectories | **Own generated** against sandboxed tools, with verified outcomes | first-party | recorded execution traces | **outcome verified by tool return value, not model claim** | exact | no |
| Preferences | **Own collected, consented** Arena votes | first-party, consent recorded | Arena | minimum-sample enforcement | not applicable | no |

### Rules that apply to every row

1. **Licence is a field, not a footnote.** Every document carries a licence identifier
   and an acquisition date in the manifest. A document with no recorded licence does
   not enter the corpus.
2. **No scraping against terms.** If a source's terms forbid automated collection, it
   is not collected. This rules out most of the open web and is why "web text" is
   absent above.
3. **Privacy screen before storage**, not after. Names, addresses, emails, phone
   numbers, government identifiers and account numbers are removed at ingestion; the
   raw text is not retained.
4. **Dedup before split**, always. Splitting first and deduplicating after leaks
   documents across partitions.
5. **Per-language floors.** A language with under ~1 MB of text is reported as
   insufficient rather than included to make a coverage table look complete.

---

## 4. The acquisition plan that unblocks the study

Target: **100 MB** of clean, licensed, deduplicated text, ≥12 scripts at ≥1% each.

| Step | Action | Volume | Cost |
|---|---|---|---|
| 1 | Public-domain books (pre-1929 + government works), curated by subject | 40 MB | $0 |
| 2 | Open-access papers with recorded CC licences | 20 MB | $0 |
| 3 | Permissively licensed code (MIT/Apache/BSD only) | 15 MB | $0 |
| 4 | Wikipedia dumps in 12+ languages, per-language floor applied | 20 MB | $0 |
| 5 | Public-domain mathematics | 5 MB | $0 |
| **Total** | | **100 MB** | **$0** |

All five are openly licensed with recordable attribution. None requires a payment, an
API key, or a terms violation. Each is a solved engineering problem with existing
tooling.

**Licence review is a gate, not a step.** No source enters until its terms have been
read and recorded. This is why the plan is a plan and not a completed action: the
review has not been done, and claiming otherwise would be a compliance claim without
review — explicitly forbidden.

### Copyright and the CC-BY-SA obligation

CC-BY-SA text (Wikipedia) carries a share-alike obligation on derivative works. Using
it to train a model raises a question that **requires legal review, which has not been
obtained.** Two consequences:

- The manifest records the licence per document so the question can be answered later.
- No claim is made here that training on it is permitted. The plan separates
  CC-BY-SA sources into their own tier so they can be excluded wholesale if review
  says so, without rebuilding the corpus.

**No legal or compliance claim is made in this document.** Where the position is
unclear it is marked unclear.

---

## 5. Synthetic data

Permitted only under all four conditions:

| Condition | Requirement |
|---|---|
| **Specified** | generator identity, version, prompt template, sampling parameters and date recorded |
| **Verified** | output checked against a non-model oracle (unit test, execution result, reference text) — a model asserting its own correctness does not count |
| **Licensed** | generator's terms permit this use; if the generator is third-party, its output is *not* the default foundation |
| **Separated** | synthetic text never appears in val or test; it is tagged `synthetic:<generator>:<version>` so any evaluation can exclude it |

Current status: **no synthetic data in the corpus**, and the milestone rule that
third-party pretrained-model output must not be the default foundation means the
primary use case (ourselves generating training data) is circular and of limited value.

---

## 6. Evaluation-set separation

| Set | Rule | Current state |
|---|---|---|
| val | Never trained on; never tuned against | 79 docs, source-group split, verified |
| test | Scored once per model version; not inspected during development | 53 docs, source-group split, verified |
| fresh test partitions | **Never** tuned against | none created; M16 rule applies |
| contamination check | fingerprint-based only — a known limitation | G-EVAL-3 open |

Adding data does not relax these rules. New sources are split by **source group**
first, then filtered; a new document never joins val or test after the split is frozen
in a manifest.

---

## 7. What this strategy will not do

- It will not reach 30 MB by duplicating the biology textbook.
- It will not pad language coverage with machine-translated text presented as native.
- It will not use third-party model output as the training foundation.
- It will not claim a licence position it has not had reviewed.
- It will not report a script as "supported" when it has under 1 MB of text.

---

## 8. Status

| Item | State |
|---|---|
| Corpus characterised | **measured** |
| Gap to study points identified | **3.38 MB vs 10/30 MB required** |
| Acquisition plan | **written, not executed** |
| Licence review | **NOT DONE** |
| Privacy screen | exists for first-party data; not yet applied to a large corpus |
| Dedup | exact + MinHash implemented; 0 duplicate groups in current corpus |
| Synthetic policy | defined; no synthetic data present |
| Eval separation | enforced at source-group level |

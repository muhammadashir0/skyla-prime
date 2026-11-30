# PRIME Domain Coverage v2

**Taxonomy v2:** `tax-90beb0285d2f` · 7 areas · 71 leaves · 28 language leaves
**Machine-readable:** `reports/data_governance/m7_coverage_summary.json`

---

## 1. Headline

| Area | Milestone 6 | Milestone 7 | Change |
|---|---|---|---|
| mathematics | **0** | **159** | +159 |
| science | **0** | **69** | +69 |
| multilingual | **0** | **206** (27 non-English) | +206 |
| language | 3 | **20** | +17 |
| general_knowledge | 0 | **0** | **none — blocked** |
| programming | 122 | 122 (frozen) | 0 |
| instruction_following | 7 | 7 (frozen) | 0 |

Four of seven areas populated. **35 of 71 leaves are empty** and every one is
named in §4 rather than folded into an average.

No coverage score is computed. A single number across seven heterogeneous areas
invites the comparison the milestone forbids, and "60% covered" would be
indistinguishable from a measurement.

---

## 2. What "populated" means, and what it does not

A populated area means documents assigned to leaves in that area exist. It does
**not** mean the area is covered in any useful sense. Concretely:

* **mathematics**: 159 documents, but 106 are Euclid geometry propositions and
  38 are short algorithm modules. There is no algebra text, no calculus, no
  statistics exposition. It is deep in one leaf and thin in five.
* **science**: 69 documents, 55 of which are biology chapters from one
  textbook, and 14 physics modules. **Chemistry is one file.** This is
  biology coverage with a science label.
* **multilingual**: 206 documents across 27 languages, but they are dialogue
  fragments. 18 languages have fewer than 5 documents. It demonstrates the
  corpora exist; it does not demonstrate fluency in any language.
* **language**: 20 English dialogue files. Grammar, reading comprehension,
  writing, explanation and translation are all **empty**.

The honest summary: four areas now have material, one of them (science) at
textbook quality, and none is covered to a standard a domain expert would
recognise.

---

## 3. Per-corpus detail

### Mathematics — 159 documents, 277,308 bytes

| Leaf | Documents | Source |
|---|---|---|
| `mathematics.geometry` | 106 | Euclid 102, algorithms 4 |
| `mathematics.reasoning` | 38 | algorithms (unmapped filenames) |
| `mathematics.arithmetic` | 8 | algorithms |
| `mathematics.statistics` | 4 | algorithms |
| `mathematics.probability` | 2 | algorithms |
| `mathematics.algebra` | 1 | algorithms |
| **empty** | — | `problem_solving`, `logic` |

The 38 `reasoning` documents are files whose filenames carry no subject
evidence; they are mapped to a general leaf rather than claimed as specific. The
`algebra` count of 1 is accurate — one quadratic-equation module.

### Science — 69 documents, 3,631,644 bytes

| Leaf | Documents | Source |
|---|---|---|
| `science.biology` | 55 | biology textbook (CC BY 4.0) |
| `science.physics` | 14 | algorithms physics tree |
| **empty** | — | `chemistry` (1 file, below leaf threshold), `computer_science`, `engineering`, `method` |

73% of the combined corpus by bytes. Five of six science leaves empty.

### Language — 20 documents (English dialogue)

| Leaf | Documents |
|---|---|
| `language.dialogue` | 20 |
| **empty** | `general`, `grammar`, `vocabulary`, `writing`, `reading`, `explanation`, `translation` |

### Multilingual — 206 documents, 27 languages

| Language | Docs | Language | Docs | Language | Docs |
|---|---|---|---|---|---|
| italian | 18 | hebrew | 3 | thai | 1 |
| korean | 18 | hindi | 3 | urdu | 1 |
| ukrainian | 18 | oriya | 3 | yoruba | 1 |
| japanese | 17 | russian | 3 | hinglish | 1 |
| persian | 17 | marathi | 2 | | |
| dutch | 16 | tamil | 2 | | |
| chinese | 15 | telugu | 1 | | |
| traditionalchinese | 15 | | | | |
| portuguese | 12 | | | | |
| spanish | 9 | | | | |
| turkish | 6 | | | | |
| bengali | 5 | | | | |
| french | 5 | | | | |
| german | 5 | | | | |
| swedish | 5 | | | | |
| indonesian | 4 | | | | |

**Measured per language, never aggregated.** English is counted in the
`language` area, not here, so this table is strictly non-English material. Ten
languages have fewer than five documents; a single document is reported as one,
not as "coverage".

---

## 4. Empty leaves (35 of 71)

```
mathematics:  problem_solving, logic
science:      chemistry, computer_science, engineering, method
language:     general, grammar, vocabulary, writing, reading,
              explanation, translation
general_knowledge: history, geography, culture, economics,
              institutions, everyday   (all six — the whole area)
programming:  languages, algorithms, data_structures, architecture,
              debugging, testing, documentation, security
              (frozen M6 corpus is measured against taxonomy v1, which
               labels these; the v2 aggregate excludes it because it was
               not re-labelled — see §5)
instruction_following: qa, step_by_step, summarization,
              structured_output, task_planning, multi_step
              (same reason)
```

Naming every empty leaf is deliberate. An area reported as "covered" with six
of eight leaves empty is a more misleading statement than one reported as
"partially covered", and the difference is only visible at leaf level.

---

## 5. Two measurement caveats

### 5.1 Taxonomy v2 does not re-label frozen datasets

`skyla-corpus-dfa32f8b7cb6` (M5) and the M6 corpora were labelled under
taxonomy **v1**. Their manifests record `tax-e9c6235dc371`. Adding v2 did not
touch them, which is why §1 shows programming and instruction-following at their
M6 counts rather than in the v2 leaf breakdown.

This is the immutability property working. A consumer wanting a single v2-native
view of all seven areas would need to rebuild the M5 corpus under v2, producing a
new version — which this milestone does not do, because requirement 1 forbids
changing prior datasets.

### 5.2 Heuristic versus editorial labels

The report artefact contains **two** breakdowns:

| Source | mathematics | science | programming | Why |
|---|---|---|---|---|
| `reporting.build()` (keyword labeller) | 43 | 2 | 118 | re-runs a heuristic at report time |
| `coverage_summary()` (recorded labels) | 159 | 69 | 0 | what each manifest actually says |

The heuristic calls 65 of 69 biology chapters `programming`, because `.md` files
under `docs/` match a documentation path rule, and files Euclid under
`instruction_following` because propositions read like worked instructions.

**The recorded labels are authoritative.** Both are published so the
disagreement is visible rather than resolved by hiding one.

---

## 6. Reproducing the coverage numbers

```bash
python -c "
from skyla.data import knowledge as K, registry as R, json
r = K.acquire_all(); c = K.domain_corpora(r)
s = K.build_domain_versions(c)
print(json.dumps(K.coverage_summary(s)['by_area'], indent=1))
"
# {'language': 20, 'mathematics': 159, 'science': 69, 'programming': 0,
#  'general_knowledge': 0, 'instruction_following': 0, 'multilingual': 206}
```

`programming` and `instruction_following` report 0 here because this summary
covers only the corpora this milestone builds. The M6 corpora for those areas
remain stored and unchanged; see `PRIME_COMBINED_CORPUS_REPORT.md` §6.

---

## 7. What would change this picture

| Missing | Route | Blocker |
|---|---|---|
| general knowledge | public-domain reference works | no GitHub mirror; gutenberg.org unreachable |
| chemistry | open textbook | none found with a verifiable licence |
| algebra, calculus, statistics | open mathematics textbook | OpenStax is CC BY 4.0 but manual per-title only |
| language grammar / writing | open writing guides | not searched exhaustively |
| instruction-following | licensed instruction set | must not duplicate the M6 corpus |
| more multilingual prose | bilingual corpora | most such corpora are research-only (CC BY-NC) |

Detailed in `PRIME_ACQUISITION_BLOCKERS.md`.

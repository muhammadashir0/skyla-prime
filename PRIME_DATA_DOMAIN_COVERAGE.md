# PRIME Data Domain Coverage

**Milestone:** 6 · **Taxonomy:** `tax-b6b004d294c2` (version 1, 7 areas, 46 leaves) · **Machine-readable:** `reports/data_governance/m6_domain_coverage.json`

---

## 1. The headline, stated plainly

Of seven knowledge areas, the corpus covers **three partially and four not at all**.

| Area | Leaves | Documents | Share | Status |
|---|---|---|---|---|
| programming | 8 | **122** | 92.4% | covered |
| instruction_following | 6 | 7 | 5.3% | thin |
| language | 8 | 3 | 2.3% | thin |
| **mathematics** | 8 | **0** | 0% | **absent** |
| **science** | 6 | **0** | 0% | **absent** |
| **general_knowledge** | 6 | **0** | 0% | **absent** |
| **multilingual** | 1 per language | **0** | 0% | **absent** |

This is the honest result of applying a seven-area taxonomy to a corpus that was
never built to cover seven areas. It is not a failure of the taxonomy; it is the
taxonomy doing its job on the first day it existed.

Labelling confidence over the corpus: **0.4924** — the fraction of documents whose
label rests on structural evidence rather than a keyword guess. The remaining half
are keyword-tier or code-default labels and should be treated as provisional.

---

## 2. The taxonomy

Versioned and immutable. Adding a leaf requires a new version; a new version cannot
label an already-frozen dataset, because each dataset records the taxonomy id under
which it was labelled.

```
language (8)              mathematics (8)          science (6)
  general                   arithmetic               physics
  grammar                   algebra                  chemistry
  vocabulary                geometry                 biology
  writing                   statistics               computer_science
  reading                   probability              engineering
  explanation               reasoning                method
  dialogue                  logic
  translation               problem_solving

programming (8)           general_knowledge (6)    instruction_following (6)
  languages                 history                  qa
  algorithms                geography                step_by_step
  data_structures           culture                  summarization
  architecture              economics                structured_output
  debugging                 institutions             task_planning
  testing                   everyday                 multi_step
  documentation
  security

multilingual (per language, measured independently)
  english · german · french · spanish · ...
```

### Why multilingual is a set of leaves, not one leaf

Requirement 3 is explicit: do not claim multilingual competency because multilingual
documents exist, and measure each language independently. A single `multilingual`
bucket would let three documents in one language stand for a claim about the
category. A leaf per language makes the report say `multilingual.german: 0`, which
is falsifiable.

Current state: `multilingual.english` is effectively the whole corpus; every other
language leaf is **0**. The corpus is English-only in substance, and no multilingual
capability is claimed.

---

## 3. How a label is assigned

Five tiers, each recording its basis and a confidence:

| Tier | Confidence | Rule |
|---|---|---|
| explicit override | 1.00 | curated mapping; an unknown domain in an override is refused |
| structural path | 0.90 | `tests/` → `programming.testing`, `docs/` → `programming.documentation` |
| keyword evidence | 0.15–0.60 | falls as the number of competing domains grows |
| code default | 0.35 | a code file with no subject evidence → `programming.languages`, basis "subject unknown" |
| no evidence | 0.20 | → `language.general` |

### Two bugs found by reading output, not code

**Bug 1 — a file extension is not domain evidence.** The first implementation treated
`.py` and `.md` as path hints. Every source file became `programming.languages` and
every document became `language.general`, including the test suite. A suffix says
*what kind of file this is*, not what the file is about. Structure (directory) is
evidence; suffix is not.

**Bug 2 — substring matching is not keyword matching.** With word-level hints, 24
English documents were labelled multilingual. The German `die` occurs in English
`die`; the French `est ` occurs inside `per-request`; `les ` inside `handles`.

The fix has two parts, both asserted by tests:

* alphabetic hints match on **word boundaries** on both sides;
* language leaves require **four distinct function words** before a document is
  called that language. A page of German prose contains `der`, `die`, `das` and
  `und` almost regardless of subject; an English technical document that happens to
  use `die` as a verb will not contain four distinct German function words.

A true-positive test guards the other direction: real German prose must still be
labelled `multilingual.german`, so the fix cannot be "make everything English".

---

## 4. Coverage by leaf, inside the covered areas

The 122 programming documents are not evenly distributed, and the report names the
empty leaves rather than counting the area as full:

| Programming leaf | Documents | Reading |
|---|---|---|
| testing | high | the test suite is a corpus source |
| documentation | high | `docs/` and the root markdown files |
| languages | high | source code with no other subject evidence |
| security | moderate | firewall and policy modules |
| architecture | moderate | deployment and orchestration code |
| debugging, algorithms, data_structures | **low** | present as vocabulary, not as material |

`coverage_report()` returns `empty_leaves` per area for exactly this reason. An area
with 122 documents and 150 lessons in it is not "covered" in any useful sense.

---

## 5. What would change this picture

The expansion plan (`PRIME_DATASET_EXPANSION_PLAN.md`) maps specific catalog
candidates onto the four empty areas:

| Missing area | Candidate | Expected effect |
|---|---|---|
| mathematics | `src2-edu-openstax` (mathematics titles) | first non-zero coverage |
| science | `src2-edu-openstax` (science titles) | first non-zero coverage |
| general_knowledge | `src2-pd-gutenberg` subset | first non-zero coverage |
| multilingual | no approved candidate | **remains 0; not addressed** |

The multilingual row is the one to read carefully. No candidate in the catalog is a
non-English source with an established licence position, so the plan does not
promise multilingual coverage. A plan that listed "multilingual: TBD" would be
better than one that implied a source existed.

---

## 6. Measurement limits

* **Labelling is heuristic.** Structure and vocabulary, not comprehension. A
  document about mathematics written in Python without mathematical vocabulary will
  be labelled `programming.languages`. The confidence field exists so this is
  visible rather than hidden.
* **Coverage is counted in documents, not in quality of coverage.** One OpenStax
  chapter and one full textbook both count as one document. The report does not
  compute a "coverage score", because a single number over seven heterogeneous
  areas invites exactly the comparison the milestone forbids.
* **`script_share_percent` cannot separate languages that share a script.** The
  language distribution is an inventory of scripts, and the report says so in
  `language.method`.

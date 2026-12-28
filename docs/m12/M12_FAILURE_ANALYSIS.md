# M12 — Failure Analysis

**Artifact:** `benchmarks/m12/failure_analysis.json`
**Reproduce:** `python tools/m12_failure_analysis.py --out benchmarks/m12`
**Coverage threshold:** 0.80 (frozen; **not** tuned, per the milestone's rule)

---

## 1. Rule this analysis obeys

Every case is filed under a category only when a **measured quantity** in the
artifact justifies it. The classifier (``classify`` in
`tools/m12_failure_analysis.py`) evaluates rules in priority order, running from
"the corpus cannot help" outward to "the benchmark is wrong", so a case that
*could* be blamed on the engine is checked against the corpus and the labels
first.

Three outcomes are permitted and one is not:
- a classification with evidence — encouraged;
- `UNCLASSIFIED` when no rule fits — encouraged, because a forced label is a
  false finding;
- `no_failure` when engine and label agree — recorded, not counted as a failure.

The forbidden outcome is inventing a category. `tests/knowledge/test_m12_blindness.py`
re-derives each claim from the artifact and fails if the numbers stop supporting
the label.

---

## 2. Results

| Category | Count | Of which |
|---|---|---|
| `vocabulary_mismatch` | **15** | false abstentions |
| `insufficient_evaluation_data` | 13 | negatives with no relevance labels |
| `no_failure` | 8 | engine and label agree |
| `incorrect_benchmark_label` | **2** | `v2-p03`, `v2-c02` |
| `missing_corpus_knowledge` | **2** | `v2-l01` (`greet`), `v2-x02` (`heißen`) |
| `chunking_failure` | **1** | `v2-s08` |
| `retrieval_ranking_failure` | **0** | — |
| `evidence_admission_failure` | **0** | — |
| `citation_failure` | **0** | — |
| `unclassified` | **0** | — |
| `question_ambiguity` | 0 (unmeasurable) | needs a reviewer |
| `direct_reasoning_failure` | 0 (unmeasurable) | needs generation |
| `multi_passage_synthesis_failure` | 0 (unmeasurable) | needs generation |

**33 failure cases across 41 queries.** The single largest cause is vocabulary
mismatch, at 15 of 33 — the same conclusion M11 reached by a different route,
now reproduced independently through a classification procedure.

---

## 3. A correction to my own first attempt

The first run of this classifier reported **10 chunking failures**. Nine were
wrong, and the error is instructive enough to record.

The original rule was: *if the whole document reaches 0.80 coverage but no
single chunk does, the evidence is split across chunk boundaries — a chunking
failure.*

Applied to this corpus that rule is almost always true for mathematics
questions, because `euclid-heath` is a **270-chunk** document. Any geometry
question's terms appear somewhere in it, so document coverage is 1.00 and the
rule fires. It was not detecting chunking; it was detecting *large documents*.

The corrected test asks whether a **small adjacent window** of 3 chunks recovers
the evidence. Three chunks is a realistic re-chunking — at most tripling passage
size — so if even that fails, the boundary is not the problem. Under that test:

| Query | best 1 chunk | best 2 adjacent | best 3 adjacent | Verdict |
|---|---|---|---|---|
| `v2-m04` | 0.50 | 0.67 | 0.67 | not chunking |
| `v2-s01` | 0.71 | 0.71 | 0.71 | not chunking |
| `v2-s03` | 0.43 | 0.57 | 0.57 | not chunking |
| `v2-s08` | 0.60 | 0.60 | **0.80** | **chunking** |
| `v2-s09` | 0.33 | 0.50 | 0.50 | not chunking |

Only `v2-s08` survives. The nine reclassified cases moved to
`vocabulary_mismatch`, which is where M11's ceiling analysis had put them.

**This is the failure mode the milestone warns about**: a plausible rule,
applied to a corpus with one enormous document, producing a confident and wrong
taxonomy. It was caught only because the claim was re-tested against a different
measurement. The lesson is recorded in the code and guarded by
`test_chunking_claims_are_backed_by_window_measurement`.

---

## 4. The dominant category: vocabulary mismatch (15 cases)

**Evidence for every case:** not even a 3-chunk window anywhere in the corpus
binds 80% of the question's content terms.

Representative cases, with the terms that keep them out:

| Query | Ceiling (1 chunk) | Ceiling (3-chunk window) | Missing terms |
|---|---|---|---|
| `v2-s10` | 0.29 | 0.50 | plant, drying, taking, carbon, dioxide |
| `v2-s09` | 0.33 | 0.50 | stops, attacking, body's, tissues |
| `v2-s03` | 0.43 | 0.57 | sodium, entering, neuron, voltage |
| `v2-m01` | 0.57 | 0.57 | half, always, come |
| `v2-m04` | 0.50 | 0.67 | remainder, number, divided |

The pattern is M11's finding restated: the missing terms are ordinary
question-framing vocabulary — *always*, *come*, *prove*, *two*, *taking* — not
subject matter. The textbook has no reason to write them, so a gate that demands
them cannot be satisfied regardless of how good retrieval is.

**This category is not a bug to be fixed by lowering the threshold.** Doing so
admits the negatives, as M11 measured and as the 1/13 false-answer figure would
degrade to show.

---

## 5. Benchmark defects (2 cases)

`v2-p03` and `v2-c02` are labelled answerable but carry no grade ≥ 2 relevance
label. `v2-c02`'s own author note calls it *"a question with no answerable
evidence in an approved source"* — the label contradicts the note that
accompanies it.

Recorded, not repaired: the v2 set is frozen and shared with M8/M9/M10. Both
variants of the abstention statistics are in the baseline evaluation (§5 there).

**Consequence worth stating plainly:** under the corrected variant, the system's
false-answer count rises from 1/13 to 3/15. Two of the three false answers are
questions the benchmark itself mislabelled. The engine's error rate here cannot
be separated from the benchmark's, and M12 reports both numbers rather than
choosing the flattering one.

---

## 6. Missing corpus knowledge (2 cases)

- `v2-l01` — `greet` has document frequency 0 across all 451 documents.
- `v2-x02` — `heißen` has document frequency 0.

These are genuinely outside the corpus. They are classified separately from
vocabulary mismatch because the mechanism differs: no re-chunking, re-ranking or
threshold change could help, since the word does not occur.

Whether the *question* is answerable despite the missing word is a reviewer's
call — the corpus may discuss greetings without using the lemma. M12 does not
assume otherwise; it records only that the term is absent.

---

## 7. Categories that produced zero cases

**`retrieval_ranking_failure` — 0.** For every false abstention, the evidence was
not merely ranked low; it did not exist within any 3-chunk window. Retrieval is
therefore not implicated. This is a stronger statement than M9's and it is
measured, not assumed.

**`evidence_admission_failure` — 0.** No case where the engine returned a
passage carrying ≥80% of the terms and the gate rejected it. The gate's
behaviour on the cases it saw was consistent; the cases it saw were the problem.

**`citation_failure` — 0.** 72/72 citations verified (§3 of the baseline
evaluation).

Reporting zeros is worthwhile: three plausible-sounding failure modes are
actively excluded by measurement, which narrows where future work should look.

---

## 8. Categories declared unmeasurable

| Category | Why not measurable here |
|---|---|
| `direct_reasoning_failure` | requires generation; no model in this environment |
| `multi_passage_synthesis_failure` | requires generation; synthesis cannot be observed |
| `question_ambiguity` | requires a reviewer to establish that multiple readings exist |

These are declared in the artifact under `unmeasured_categories`, and a test
asserts that no case is ever filed under a category declared unmeasurable. A
milestone that silently dropped three of eleven requested categories would look
more complete than it is.

---

## 9. What this analysis supports

**Supported by measurement:**
- The dominant failure is vocabulary mismatch, not ranking, gating or chunking.
- Retrieval and the admission gate behave consistently on the evidence they see.
- Two benchmark labels are wrong, and both inflate the engine's apparent
  performance.
- One case (`v2-s08`) is a genuine chunking defect worth investigating later.

**Not supported, and not claimed:**
- Any statement about reasoning or synthesis quality.
- Any statement about whether the 15 vocabulary-mismatch questions are
  answerable *semantically*. That is property F, and it needs a reviewer.
- Any claim that fixing vocabulary mismatch would raise the true answer rate.
  It would raise the *admission* rate; whether the answers would then be correct
  is unmeasured, because there is no generation to check.

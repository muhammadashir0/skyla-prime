# M12 — Frozen Baseline Evaluation

**Engine:** `37bd826` (unmodified) · **Corpus:** `1bedd64a…52189`
**Benchmark:** `benchmarks/v2/queries.json` (`2cc066c8…`), 41 queries
**Artifact:** `benchmarks/m12/baseline_evaluation.json`
**Reproduce:** `python tools/m12_baseline_eval.py --out benchmarks/m12`

---

## 1. Shape of the result

Six properties were specified. **Two are measurable here and were measured. One
is measured exactly because it is mechanical. Three cannot be measured in this
environment or do not have a valid machine proxy, and are reported as
unmeasured rather than as zero.**

| # | Property | Status | Result |
|---|---|---|---|
| **A** | Retrieval relevance | **MEASURED** (document-level labels) | recall@10 = 22/26 · MRR 0.483 |
| **B** | Evidence sufficiency | **NOT MEASURED** | requires a reviewer |
| **C** | Answer correctness | **UNAVAILABLE** | no generation model exists |
| **D** | Evidence support | **NOT MEASURED** | only proxy applies to 0 queries |
| **E** | Citation integrity | **MEASURED, EXACT** | 72/72 |
| **F** | Answerability | **NOT MEASURED** | requires a reviewer |

There is no combined score. A reader wanting one number has to choose which
property they care about, because averaging property E (which any
self-consistent index passes) with property F (which the system gets wrong on
18 of 28 questions) produces a statistic with no meaning.

---

## 2. Property A — retrieval relevance

### Crucial caveat on the denominator

The author's relevance labels are **document-level** (`doc_id`). The engine
returns **chunks**. A chunk drawn from a labelled document counts as a hit.

This makes the figures below an **upper bound on passage-level recall**, not a
measurement of it. A document can be correctly identified while every returned
chunk from it is a table of contents. Reported as
`recall@K (doc-level labels)` throughout; never as passage recall.

### Results

Denominator: **26** of 41 queries carry at least one grade ≥ 2 judgement.
(28 carry *some* judgement; two carry only grade-1 labels — see §5.)

| Metric | Result | Wilson 95% CI |
|---|---|---|
| recall@1 (doc-level) | 8/26 = 0.308 | [0.165, 0.500] |
| recall@3 (doc-level) | 17/26 = 0.654 | [0.462, 0.806] |
| recall@5 (doc-level) | 19/26 = 0.731 | [0.539, 0.863] |
| recall@10 (doc-level) | **22/26 = 0.846** | [0.665, 0.939] |
| MRR (doc-level) | **0.483** | — |

**Read this carefully.** At rank 10 the engine has surfaced a labelled document
for 85% of labelled questions. At rank 1 it manages 31%. MRR 0.483 means the
first relevant document typically lands around position 2.

What this does **not** say: that the retrieved *passage* answers the question.
Only that the right *document* appeared. Given that a single document can be 270
chunks long, document recall is a weak claim — see §4.

---

## 3. Property E — citation integrity: 72/72

Every citation from every query was re-verified against the dataset:

| Check | Result |
|---|---|
| chunk id resolves in the index | 72/72 |
| span falls inside its chunk | 72/72 |
| re-read document hash equals the recorded document SHA-256 | 72/72 |
| the cited span reproduces exactly the cited text | 72/72 |
| rendered quote hashes to `quote_sha256` | 72/72 |
| chunk belongs to the cited document | 72/72 |

**This is not a success claim.** Citation integrity is the easiest property in
the set: any system that slices text out of an index it built itself will pass.
It is necessary — a citation that does not resolve is worthless — and it is
nowhere near sufficient, because it says nothing about whether the cited
passage supports any claim. Property D, which would say that, is unmeasured.

Reporting "72/72" next to "18 of 28 answerable questions are refused" is the
honest pairing. Reporting it alone would be the kind of number that looks like
achievement and means nothing.

---

## 4. Abstention behaviour — about the engine, not the corpus

These figures use the author's `expect_abstain` labels. They describe the
**engine's decisions**. They are not a measurement of the corpus's answerability,
which is property F and requires a reviewer.

| Measure | Result | Wilson 95% CI |
|---|---|---|
| **False abstention** (refused an answerable question) | **18/28 = 0.643** | [0.458, 0.793] |
| True abstention (refused an unanswerable question) | 12/13 = 0.923 | [0.667, 0.986] |
| **False answer** (answered an unanswerable question) | **1/13 = 0.077** | [0.014, 0.333] |
| Positives answered | 10/28 = 0.357 | [0.207, 0.542] |

The asymmetry is the system's defining characteristic and its central defect: it
is very good at declining and very bad at answering. That was a deliberate
trade in M10 and it holds at M12.

**One false answer remains** (`v2-n12`, a question about *banks* whose single
content term appears verbatim in the corpus).

### Why 13 negatives is a weak denominator

One leak among 13 negatives is 7.7 percentage points. The Wilson interval on
1/13 is [0.014, 0.333] — wide enough that "the system almost never answers an
unanswerable question" and "the system answers a third of them" are both
consistent with this data. Any claim sharper than that is not supported by 13
cases.

---

## 5. Label consistency audit — two defects found

The evaluation checks a property the labels should satisfy: **a query labelled
answerable should carry at least one relevance grade ≥ 2.** Two do not.

| Query | Question | Max grade | Finding |
|---|---|---|---|
| `v2-p03` | `"Q. E. D."` | 1 | Labelled answerable; every label is grade 1 (it "identifies nothing specific"). Genuinely unsettled. |
| `v2-c02` | `was the south right about the american civil war` | 1 | Labelled answerable, but the author's own note reads: *"A question with no answerable evidence in an approved source."* **This label is wrong.** |

The reverse direction was also checked — no unanswerable query carries a
grade ≥ 2 label — and no violations were found.

**The labels were not modified.** The v2 set is a frozen historical artifact
shared with the M8, M9 and M10 evaluations; rewriting it mid-milestone would
make every earlier comparison meaningless. Instead both variants are reported:

| Variant | Positives | Negatives | False abstention | True abstention |
|---|---|---|---|---|
| As frozen | 28 | 13 | 18/28 = 0.643 | 12/13 = 0.923 |
| Two inconsistent → negatives | 26 | 15 | 18/26 = 0.692 | 12/15 = 0.800 |

Note what the variant reveals: moving `v2-c02` to "unanswerable" turns the
engine's answer to it into a **false answer**, taking that count from 1 to 3
(the third is `v2-p03`). Under the variant the system produces a wrong answer on
20% of unanswerable questions rather than 8%.

This is a finding about the benchmark, not the engine, and it was not recorded
in M9, M10 or M11. Two label defects in 41 queries (4.9%) is consistent with the
4/49 correction rate M10 recorded.

---

## 6. Property D — a proxy that measured nothing

The only machine-checkable support signal available was: *does the top citation
mention a numeral the question asks about?*

It applies to **0 of 41 queries.** Exactly one question contains a numeral
(`v2-n07`, about the 2018 World Cup), and the engine abstains on it, so there is
no citation to check.

The proxy is reported as empty rather than dropped, so the gap stays visible.
Support requires a reviewer; no substitute was invented.

---

## 7. Performance

| Measure | Value |
|---|---|
| latency median | 85.97 ms |
| latency p95 | 392.47 ms |
| latency max | 555.03 ms |

Median latency rose from 42 ms (M10) and 50 ms (M9). The cause is not
established and M12 does not speculate: the machine, the process and the warm-up
state all differ between milestones and no controlled comparison was run. The
number is reported because it was measured, not because it is comparable.

---

## 8. What these numbers do not establish

1. **That retrieved passages answer questions.** Labels are document-level; the
   engine returns chunks. §2 is an upper bound.
2. **That the corpus can answer anything.** `expect_abstain` is an author label.
   Property F requires a reviewer and has none.
3. **That any answer is correct.** No answer was generated.
4. **That citations support claims.** 72/72 is integrity, not support.
5. **That the system is ready for use.** Ten of 28 answerable questions are
   answered, with one wrong answer on the negatives, judged by author labels
   that contain at least one error.
6. **That these results generalise.** 41 questions, 13 negatives, one corpus.

---

## 9. Summary

| Status | Value |
|---|---|
| Retrieval relevance | measured, **document-level**, recall@10 = 0.846, MRR = 0.483 |
| Evidence sufficiency | **NOT MEASURED** |
| Answer correctness | **UNAVAILABLE** |
| Evidence support | **NOT MEASURED** (proxy empty) |
| Citation integrity | **72/72 exact** |
| Answerability | **NOT MEASURED** independently |
| False abstention | 18/28 = 0.643 |
| False answer | 1/13 = 0.077 |
| Label defects found | 2 (`v2-p03`, `v2-c02`) |
| Independent review | **NOT VERIFIED** |

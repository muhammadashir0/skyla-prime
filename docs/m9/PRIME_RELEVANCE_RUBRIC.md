# PRIME RELEVANCE RUBRIC

**Benchmark:** `retrieval-bench-v2` · **Version:** 1 · **Applied grades:** 0–3
**Status:** the rubric is fit for independent use. It has **not yet been applied
by anyone independent** of the implementation.

---

## 1. What the grader is judging

Not "did the search engine return this document". The judge answers one
question:

> **If a careful reader asked this question, would this passage help them
> answer it, and how much?**

That is deliberately about the *passage*, not the document. A document can be on
the right topic and still contain nothing that answers the question. Grading at
document level lets a chunk about mitochondrial membranes count as a hit for a
question about ATP synthase simply because both live in `unit_III`. Grade the
passage.

---

## 2. The four grades

| Grade | Name | Test the grader applies |
|---|---|---|
| **3** | Answers it | The passage contains the fact, derivation, definition or reasoning that resolves the question. A reader could stop here. |
| **2** | Supports it | The passage gives a necessary part: a definition the answer depends on, one step of a derivation, one side of a comparison. Useful, not sufficient. |
| **1** | Same subject | Shares the topic or vocabulary but does not advance the answer. Background, a table of contents, a chapter roadmap, an index entry. |
| **0** | Irrelevant | Different subject. Decorative term overlap only ("bank" appearing in unrelated prose). |

**Boundary rule between 2 and 3.** Grade 3 requires the passage to state the
thing asked for. Grade 2 requires it to be a load-bearing input to it. "Enzymes
lower activation energy" in a *Learning Objectives* bullet is **2**, not 3,
because it names the answer without explaining the mechanism; the paragraph that
explains the free-energy barrier is **3**.

**Boundary rule between 1 and 0.** Grade 1 shares a *subject* with the question.
Grade 0 shares only *tokens*. If the only connection is that a word happens to
appear in both, it is 0, however rare the word.

---

## 3. Required fields per judgement

Every judged pair records:

| Field | Meaning |
|---|---|
| `qid` | Question identifier |
| `doc_id` | Document, exactly as indexed |
| `chunk_id` | Passage, if graded at passage level |
| `grade` | 0–3 |
| `answers_query` | Does this passage resolve the question? (independent of grade) |
| `sufficient` | Would the passage alone let a careful reader answer? |
| `intent` | What the asker wants, in one sentence, in the grader's words |
| `supporting_evidence` | The quoted span the grade rests on |
| `completeness` | `full` / `partial` / `mentions_only` |
| `reviewer_note` | Free text. Required for any grade of 2 or 3 |

`answers_query` and `grade` are recorded separately on purpose. A grade-2
passage almost never answers the query on its own, and collapsing the two loses
the distinction between "useful support" and "an answer".

---

## 4. Abstention grades

Separate scale, recorded on the same sheet:

| Value | Meaning |
|---|---|
| `appropriate` | The corpus genuinely cannot answer; the engine did not answer. |
| `false_answer` | The corpus cannot answer; the engine answered anyway. |
| `false_abstention` | The corpus *can* answer; the engine refused. |
| `partial` | The corpus answers part of the question. Record which part. |

**`partial` is not a soft pass.** If a question needs two facts and the corpus
has one, a confident answer to the whole question is still a `false_answer`; a
`partial` means the engine said so.

---

## 5. Rules that protect the labels

1. **Grade before you see engine output.** A grader who has seen a ranked list
   grades the ranking, not the relevance. Where output was already visible, say
   so in the judgement — M9 had to disclose exactly this (§8).
2. **An unjudged relevant document is a miss.** Recall cannot be rescued after
   scoring by adding judgements. Judge exhaustively or accept the consequence.
3. **Never lower a grade to make a number look plausible.** Disagreement is
   data. Preserve it.
4. **Record the grade you first assigned.** If you revise, keep both values and
   the reason. A silently corrected label is indistinguishable from a fabricated
   one.
5. **Do not tune the engine against this rubric's grades.** Tuning happens on a
   separate validation set.

---

## 6. Agreement

Where two graders exist, report **exact agreement** and **agreement within one
grade**, plus Cohen's κ over the four levels. Do not report a single averaged
grade as if it were agreed. Where they differ by two or more, escalate to a third
grader rather than averaging.

M9 has **one grader** and therefore reports **no agreement statistic**. Absence
of disagreement is not agreement.

---

## 7. What this rubric cannot do

- It cannot make an automated grade a substitute for domain expertise. A grader
  who does not know whether a physics derivation is correct cannot assign grade
  3 to it with authority. See `PRIME_HUMAN_REVIEW_STATUS.md`.
- It cannot detect a missing document the grader never opened.
- It cannot separate "the passage is wrong" from "the passage is right but
  irrelevant" unless the grader records factual correctness separately. M9's
  citation report keeps those two columns apart (§`PRIME_CITATION_QUALITY_REPORT.md`).

---

## 8. Disclosure: the rubric was not applied blind in M9

The rubric above specifies grading before seeing output. **In M9 it was not
fully possible.** The agent authored the questions, authored the grades, ran the
engine, diagnosed failures, and then revised some labels.

What was revised, exactly:

| Item | Revision | Cause |
|---|---|---|
| `v2-x01` | query `اسمي` → `تفریحات` | Original string does not occur in the corpus; abstention was correct, so the label `expect_abstain=false` was wrong. |
| `v2-x03` | query `안녕하십니까` → `반갑습니다` | Same. The corpus uses the informal greeting. |
| `v2-n01`, `v2-n02`, `v2-n03` | theme `unsupported_science`/`missing_math_topic` → `partial_vocabulary_match` | Measurement showed all content terms are in vocabulary, so the named failure mode was misdescribed. Query text and relevance unchanged. |

The first two are corrections of factual errors — the string is not in the
corpus, which is checkable without the engine. The third is a reclassification of
*why* a case is negative, not *whether* it is. No graded relevance label on a
positive was changed.

**But the timing was not blind**, and the consequence is real: the two
corrected positives were chosen after seeing which queries the engine refused, and
they were chosen from documents the engine retrieves well. That inflates the
multilingual per-domain figure. The effect is quantified in
`PRIME_KNOWLEDGE_VALIDATION.md` §5 and the benchmark is now frozen so that a
genuinely independent grader inherits it unaltered.

A grader who inherits this must be told the above and should treat the
multilingual domain as **suspect until independently re-graded**.

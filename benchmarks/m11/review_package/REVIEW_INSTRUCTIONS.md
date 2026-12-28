# Independent Review Instructions — SKYLA PRIME KNOWLEDGE

Thank you for agreeing to assess this system. Your judgement is the point of
this exercise: the engine's authors cannot validate their own retrieval, and
everything you record will be published as data, including where you disagree
with them.

**Time estimate:** 60–90 minutes for 41 queries and 175 candidate passages.

---

## What you are given

| File | What it is |
|---|---|
| `queries_blind.json` | 41 questions, each with 2–6 candidate passages. **This is the file you grade.** |
| `disagreements.json` | Where you record cases you think are mislabelled or contentious. |
| `REVIEW_INSTRUCTIONS.md` | this file |
| `key.json` | **DO NOT OPEN.** It maps candidates to retrieval methods. Opening it before you finish invalidates the blindness of the assessment. |

Candidates are shuffled across the whole package and carry opaque ids
(`C-0000` … `C-0174`). Position tells you nothing about which method found a
passage, and neither does the source identifier — `SRC-XXXXXX` is a hash, so the
same source gets the same code throughout, which is what you need in order to
notice a source repeating itself, and nothing more.

**A small number of candidates are deliberate unrelated controls** drawn from a
different subject area. They are in the pool to test the sheet, not to trick you.
Grade them honestly; if you find yourself giving them 2s or 3s, please note it in
`disagreements.json`, because that means my scale is unclear rather than that the
passage is relevant.

---

## The relevance scale (0–3)

Judge **the passage**, not the document it came from. A document can be about the
right subject and contain nothing that answers the question.

| Grade | Name | Apply this test |
|---|---|---|
| **3** | **Answers it** | The passage contains the fact, definition, derivation or reasoning that resolves the question. A reader could stop here. |
| **2** | **Supports it** | The passage supplies a load-bearing part: a definition the answer depends on, one step of a derivation, one side of a comparison. Useful, but not sufficient alone. |
| **1** | **Same subject** | Shares the topic or vocabulary but does not advance the answer. Background, a table of contents, a chapter roadmap, an index entry, a figure caption. |
| **0** | **Irrelevant** | A different subject. Vocabulary overlap only. |

**Border between 2 and 3.** Grade 3 requires the passage to *state the thing
asked for*. Grade 2 requires it to be a load-bearing *input* to it. If a passage
names the answer without explaining it, that is 2, not 3.

**Border between 1 and 0.** Grade 1 shares a *subject* with the question. Grade 0
shares only *words*. If the only connection is that a term appears in both, it is
0, however rare that term is.

---

## Fields to complete, per candidate

| Field | Type | Meaning |
|---|---|---|
| `grade` | 0 / 1 / 2 / 3 | relevance, per the scale above |
| `answers_query` | true / false | does this passage, on its own, resolve the question? |
| `sufficient` | true / false | could a careful reader answer from this passage alone? |
| `reviewer_note` | text | **required for any grade of 2 or 3.** Quote the span your grade rests on. |

`answers_query` and `grade` are recorded separately on purpose. A grade-2 passage
usually does not answer the query on its own, and collapsing the two would lose
the difference between "useful support" and "an answer".

---

## Fields to complete, per query

| Field | Meaning |
|---|---|
| `intent` | One sentence, in **your** words, describing what the asker wants. This is deliberately left blank: the author's framing of intent is exactly the thing an independent assessment exists to check. |
| `corpus_can_answer` | true / false — **in your judgement**, ignoring what any method retrieved, could this corpus answer the question at all? |
| `abstention_appropriate` | true / false — should a system using only this corpus decline to answer this question? |

`corpus_can_answer` is the single most important field in the package. The engine's
authors measured that they decline 18 of 28 questions the corpus *can* answer.
Your independent judgement of that question is what decides whether that number
reflects a real limitation or a miscalibrated gate.

---

## Rules

1. **Grade before you open anything else.** Do not look at the engine, its
   reports, or `key.json` while grading.
2. **Do not infer intent from the candidates.** Read the question, decide what a
   person wants, then grade. Deciding intent from what was retrieved turns the
   assessment into a description of the retrieval.
3. **Never raise a grade to make the system look better, or lower one to make a
   point.** If a passage genuinely answers the question, it is a 3.
4. **Record disagreements rather than resolving them silently.** If a candidate
   seems mislabelled, put it in `disagreements.json`. Disagreements are kept as
   data; they are never averaged away.
5. **You may stop at any time.** A partial sheet from an independent reviewer is
   worth more than a complete one from someone who felt obliged to finish, and
   the report will state how many queries were covered.

---

## When you are done

Submit `queries_blind.json` and `disagreements.json` **before** opening
`key.json`. After submission you may open it; at that point the author will
report, per method: precision, recall, and how often a method's top candidate was
graded 2 or above.

If something in these instructions is unclear, say so rather than guessing. An
instruction that cannot be followed is a defect in the package.

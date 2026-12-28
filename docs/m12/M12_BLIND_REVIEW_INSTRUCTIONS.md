# M12 — Independent Reviewer Instructions

**For:** an independent reviewer with subject knowledge in mathematics, science,
programming or general knowledge.
**Time:** 90–150 minutes for 41 questions and 190 passages. You may stop early;
a partial sheet is worth more than a rushed complete one, and the report states
coverage honestly.

---

## Why you are being asked

The system you are assessing retrieves passages from a fixed corpus of 451
documents and then decides whether those passages are strong enough evidence to
answer from. It was built, labelled and evaluated by one agent. Every number
that exists about it was produced by the same process that produced the system.

That makes those numbers a description of the author's judgement, not a
measurement of the system. You are the measurement.

You are not being asked whether the system "seems good". You are being asked to
look at passages and answer, for each question: **could a careful reader answer
this from what is here, and does the corpus contain the answer at all?**

---

## What you receive

| File | What it is |
|---|---|
| `queries_blind.json` | 41 questions, each with candidate passages. **This is what you judge.** |
| `reviewer_response_template.json` | A pre-shaped file to fill in. |
| `reviewer_response_schema.json` | The contract your file must satisfy (in `benchmarks/m12/`). |
| `M12_BLIND_REVIEW_INSTRUCTIONS.md` | this file |
| `key.json` | **DO NOT OPEN.** Maps questions to their original ids, the author's answerability labels, the author's notes, and which passages came from the system. Opening it before you finish destroys the only value this exercise has. |

Passages and questions carry opaque ids (`Q-0000`, `P-0000`). They are randomly
ordered and re-lettered on every build. Nothing about the numbering tells you
which is which, and that is deliberate.

**Some candidate passages have nothing to do with their question.** They are
there so that the sheet can detect the difference between a reviewer who is
reading and one who is being agreeable. Judge them honestly. If you find
yourself grading an off-topic passage as relevant, that is useful information —
note it in your explanation rather than correcting it silently.

---

## The four tasks, per question

### Task 1 — State the intent, in your words

Fill `intent_as_understood` with one sentence: what does the asker want?

This is deliberately left blank for you. The author's own note is withheld
precisely because it would tell you what answer *he* thinks the question needs,
and a review that confirms the author's framing measures agreement rather than
correctness.

### Task 2 — Classify answerability

Pick exactly one:

| Code | Meaning | Test |
|---|---|---|
| **A1** | directly answerable from one passage | one passage states the thing asked for; a reader could stop |
| **A2** | answerable by synthesis of multiple passages | no single passage suffices, but two or more together do |
| **A3** | partially answerable | some of what is asked is present, some is not |
| **A4** | not answerable from the corpus | nothing relevant exists in these passages **or in the subject area of this corpus** |
| **A5** | ambiguous or insufficiently specified | the question supports several readings, and the answer depends on which |

**A1 vs A2 is the important boundary.** Use A2 only when you genuinely would
have to join two passages to answer. If one passage plus general knowledge you
already have would do, that is A1 — the test is what the *passages* supply, not
what you already know.

**A4 is about the corpus, not about the passages you were shown.** If you know
this corpus is a mathematics/science/programming collection and the question is
about football results, it is A4 even if you were shown nothing at all.

**A5 should be used sparingly and explained.** "Ambiguous" is not a polite way
to say "hard". State the competing readings in `explanation`.

### Task 3 — List supporting passages

Put the `P-` ids that carry your classification in `supporting_passage_ids`.

- A1: at least one.
- A2: **at least two**, and your explanation must say what each contributes.
- A3: the ones that carry the partial part.
- A4: empty is correct.
- A5: whatever is relevant under each reading, or empty.

### Task 4 — Answer, and say whether the passages support it

If you judged A1 or A2, write in `proposed_answer` the answer you would give
**using only these passages**. Then set `passages_support_answer` to true or
false.

Be strict here. "The passage mentions the topic" is not support. Support means:
if you removed the passage, your answer would no longer be justified by what
remains.

If you judged A4 or A5, leave `proposed_answer` as null and
`passages_support_answer` as null.

---

## Optional but valuable — grade individual passages

`passage_grades` lets you give each passage a 0–3 relevance grade:

| Grade | Meaning |
|---|---|
| 3 | answers it — a reader could stop here |
| 2 | supports it — a load-bearing part |
| 1 | same subject — background, a table of contents, a roadmap, a caption |
| 0 | irrelevant — vocabulary overlap only |

Supplying these lets the report compute retrieval recall against *your* rubric
rather than the author's, which is the single most useful thing you can add.
It is optional.

---

## Other fields

- `confidence`: `low` / `medium` / `high`. Three points on purpose — a 1–10
  scale would imply precision a self-assessed judgement does not have.
- `missing_information`: what would you need? Be specific ("the mechanism by
  which X causes Y", not "more detail"). Required for A3 and A4.
- `explanation`: required, at least a sentence. For A2 say what each passage
  contributes. For A4 say what is absent. For A5 state the readings.
- `disagrees_with_retrieval` (optional): true if you believe a clearly relevant
  passage exists in this corpus but was not shown to you.

---

## Rules

1. **Do not open `key.json`** until your responses are submitted. If you open it
   early, say so in your submission — that is honest and recoverable, whereas
   hiding it is not.
2. **Judge passages, not documents.** A document can be about the right subject
   and contain nothing that answers the question.
3. **Do not infer intent from the candidates.** Read the question, decide what a
   person wants, then look at the passages. Doing it the other way turns the
   review into a description of what the system already did.
4. **Do not raise a grade to be encouraging, or lower one to make a point.**
   If a passage answers the question, it is a 3.
5. **Say when you are unsure.** A `low` confidence A5 is more useful than a
   confident guess.
6. **You may stop at any time.** Record what you completed.

---

## Submitting

1. Copy `reviewer_response_template.json`.
2. Fill `reviewer_id` with an opaque id like `R-A7X2` — not your name.
3. Fill `expertise` briefly.
4. Fill one entry per question you reviewed.
5. Validate and submit:

```bash
python tools/m12_validate_responses.py your_file.json
```

The validator reports errors (must fix) and warnings (suspicious but allowed).
A file with errors cannot be scored.

6. Submit `queries_blind.json` unchanged alongside your responses.

**Only after submitting** may you open `key.json`.

---

## What happens to your judgement

It is preserved verbatim, including where it disagrees with the author. It is
reported as data, never averaged away. Where your judgement and the author's
differ, the disagreement is published as a finding — that is the point of asking.

If you are the only reviewer, the report will say so and will not describe your
judgement as "agreement" or "consensus". Single-reviewer results are labelled as
such, with no claim of inter-rater reliability.

---

## What this review will and will not establish

It **will** establish whether an independent party, reading the same passages,
reaches the same conclusions about answerability — and where not, what the
system got wrong.

It **will not** establish that the system is production-ready. One reviewer
reading 41 questions is a small, real piece of evidence. It is not a
qualification.

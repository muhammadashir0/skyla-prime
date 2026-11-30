# PRIME HUMAN REVIEW STATUS

**Milestone 9 · status of every review the milestone requires**

## Summary

| Review required | Required reviewer | Obtained? | Status |
|---|---|---|---|
| Independent benchmark authoring | person independent of implementation | **NO** | **NOT VERIFIED** |
| Relevance judging | independent grader, blind to method | **NO** | **NOT VERIFIED** |
| Source quality | domain expert | **NO** | **NOT ASSESSED** |
| Technical accuracy | subject specialist | **NO** | **NOT ASSESSED** |
| Mathematical correctness | mathematician | **NO** | **NOT ASSESSED** |
| Scientific reliability | scientist | **NO** | **NOT ASSESSED** |
| Translation quality | native speaker (fa/ko/hi/th/ru/de) | **NO** | **NOT ASSESSED** |
| Completeness of evidence | domain expert | **NO** | **NOT ASSESSED** |
| Domain classification | domain expert | **NO** | **NOT ASSESSED** |
| Conflict adjudication | domain expert | **NO** | **NOT ASSESSED** |

**No human reviewer of any kind has examined this system in Milestone 9.**

---

## 1. Why there is no reviewer

The milestone anticipates this: *"If independent review is unavailable, do
technical preparation but classify independent validation as NOT VERIFIED."* No
qualified reviewer was available to this agent. No review was simulated, inferred
or attributed to a persona, and no external service was consulted — third-party AI
APIs are prohibited by the milestone and would not constitute independent human
review in any case.

**What was done instead** is technical preparation only:

- `tools/blind_review.py` builds a review package whose candidate lists are
  labelled **A–D**, with scorer names, scores and ranks removed. Verified by
  inspection: `queries_blind.json` contains none of the strings `bm25`, `tfidf`,
  `phrase`, `exact`, and no `score` or `rank` field. The mapping lives in
  `key.json`, which the reviewer is instructed not to open until grading is
  complete.
- `docs/m9/PRIME_RELEVANCE_RUBRIC.md` defines a 0–3 scale with boundary rules,
  required fields, an abstention scale, and the disagreement-preservation rule.
- A disagreement template (`disagreements.json`) records `qid`, `doc_id`,
  author grade, reviewer grade, and a required rationale — so a reviewer's
  disagreement is captured as data rather than averaged away.
- `benchmarks/v2/queries.json` is **frozen** with a self-describing digest so that
  a future reviewer grades exactly the artifact that produced the M9 numbers.

**The package is ready. It has not been used.**

---

## 2. What the agent's own reading can and cannot support

The agent that wrote the benchmark also read the corpus and judged passages. That
is recorded, honestly, as `label_type = "automated-authored-relevance"` and
`label_status = "author-evaluated"`. It is not independent review, and it must not
be described as such.

Specifically it **cannot** support:

- Any claim about factual correctness of a passage.
- Any claim that a mathematical derivation in the Euclid text is valid.
- Any claim about translation quality for Persian, Korean, Hindi, Thai or Russian.
- Any claim that a document is a good or authoritative source.
- Any claim about completeness.

It can support, weakly, the mechanical claims: that a phrase occurs, that a
document is indexed, that a citation resolves. Those are checkable without
expertise and were checked.

---

## 3. The specific places expertise is load-bearing

These are the questions M9 hit that cannot be settled by measurement. They are
listed so a reviewer knows where to start.

**a) The Euclid passage.** For "why does an angle in a half circle always come
out as a right angle", the engine returned `heath/III/37.md` and `heath/II/10.md`,
not the enunciation of III.31 (Thales' theorem). A mathematician would say whether
III.37 is a legitimate route to the answer or a near-miss, and whether grading it
3 was correct. The agent graded it 2 and is not confident.

**b) The enzyme passages.** Graded 3 for the paragraph on free-energy barriers and
2 for the Learning Objectives bullet. Whether a *Learning Objectives* bullet should
carry grade 2 or 1 is a rubric question, but whether the thermodynamics content is
*correct* is a biologist's question and was not asked.

**c) `v2-n01`, `quantum chromodynamics coupling constant`.** The label says the
corpus cannot answer it. That is verified only in the weak sense that
`chromodynamics` does not occur. A physicist should confirm no approved passage
answers it indirectly.

**d) Translation quality.** Two multilingual queries were **re-authored** during
M9 after discovering the strings were absent from the corpus. A native speaker
should confirm `تفریحات` and `반갑습니다` are natural, correctly-scoped queries and
that the graded documents actually answer them. The agent verified only that the
substrings occur.

**e) The detected conflict.** `asymmetric_negation`, `shared_term_fraction 0.368`,
between a Learning Objectives bullet and a chapter roadmap. The agent believes
this is a false positive. Adjudicating it needs someone who knows whether the two
passages disagree.

**f) Source quality.** The corpus mixes a modern CC-BY-4.0 biology textbook, a
1908 Euclid translation, Python algorithm code, and a chatterbot dialogue corpus
(trivia, film questions, celebrity facts). Whether those are appropriate sources
for a knowledge system — and whether the dialogue corpus should be weighted
alongside a textbook — is a judgement no metric in M9 makes.

---

## 4. A finding that needs expertise, not measurement

The dialogue corpus deserves separate mention because it is where several false
answers originate. `chatterbot_corpus/data/english/trivia.yml` is a list of
quiz-style questions and answers:

> A: Canberra is the capital city of which country? B: Australia
> A: What is the largest planet in our solar system? B: Jupiter

When `what is the capital of Mongolia` is asked, this chunk is retrieved because it
contains "capital". The chunk is *about* capitals in the quiz sense and contains
many correct answers to other questions — but not this one. Whether a trivia corpus
belongs in a knowledge system at all is a **sourcing decision**, and it is the
decision most responsible for the system's out-of-domain behaviour. M9 records the
observation; it does not make the decision.

---

## 5. Verdict

| Claim | Status |
|---|---|
| An independent reviewer examined the benchmark | **FALSE** |
| An independent reviewer judged relevance | **FALSE** |
| Blind review package exists and is verified clean | **TRUE** |
| Rubric is fit for independent use | **TRUE (self-assessed)** |
| Source quality assessed by a domain expert | **NOT ASSESSED** |
| Technical/mathematical/scientific accuracy assessed | **NOT ASSESSED** |
| Translation quality assessed | **NOT ASSESSED** |
| Completeness assessed | **NOT ASSESSED** |

**Human review: NOT ASSESSED.**
**Independent validation: NOT VERIFIED.**

No automated score in this milestone substitutes for any of the above, and none
should be read as if it did.

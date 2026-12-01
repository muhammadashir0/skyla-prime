# M13 — Citation Factual-Support Assessment

**Artifact:** `benchmarks/m13/support_audit.json`
**Reproduce:** `python tools/m13_support_audit.py --out benchmarks/m13`

---

## 1. The distinction this document is about

M12 measured **citation integrity** at 72/72: every citation resolved to real
text at the quoted offset with the quoted hash. M12 also said, repeatedly and
correctly, that this proves nothing about whether the passage supports a claim.

The milestone states the test plainly:

> A valid citation pointing to an irrelevant passage must be classified as
> unsupported.

This document reports an attempt to apply that test, and is candid about the
fact that the attempt is a heuristic rather than a judgement.

---

## 2. What could actually be measured, and what could not

| Question | Measurable here? |
|---|---|
| Does the citation resolve to the quoted text? | **Yes** — exact, mechanical (M12: 72/72) |
| Does the passage contain the fact the question asks for? | **Partly** — a heuristic, below |
| Does the passage support *the system's answer*? | **No** — there is no system answer; generation is unavailable |
| Is the passage sufficient to answer? | **No** — requires a reviewer |

The third row is the one that matters most, and it cannot be filled. The system
retrieves and cites; it does not produce answers. There is therefore no claim for
a citation to support. What M13 can assess is the weaker, still-useful property:
**does the cited passage contain what the question asks about, in a form that
resolves it?**

---

## 3. Method, and its bias

Four verdicts per citation:

| Verdict | Rule applied |
|---|---|
| `direct` | binds ≥80% of the question's content terms **and** contains an explanatory connective (*because, therefore, since, means, defined as, results in…*) |
| `partial` | binds ≥80% but asserts without explaining, **or** binds 40–80%, **or** is navigational text (heading, learning objectives, caption, table of contents) |
| `absent` | binds 1–40% — on-topic at most |
| `unsupported` | binds 0% of the question's content terms |

Navigational text is separated deliberately: M9's rubric already established that
a "Learning Objectives" bullet naming a concept is grade 2, not grade 3, because
it names the answer without explaining it.

---

## 4. Results

| Measure | Result |
|---|---|
| Citations assessed | **27** (from 11 of 41 queries; 30 queries abstained and cite nothing) |
| Verdict distribution | direct 3 · partial 24 · absent 0 · unsupported 0 |
| **Top citation per answered query** | **direct 1/11**, partial 10/11, absent or unsupported **0/11** |

**Read this carefully.** No answered question's top citation was irrelevant —
that is a genuine, if modest, positive result, and it is the specific failure
the milestone asked to be checked for. But only **1 of 11** answered questions
had a top citation that both bound the question's terms and explained the
relation. Ten of eleven pointed at something on-topic that does not resolve the
ask.

That is consistent with the M12 finding: the system retrieves *relevant*
material and then often cannot use it as *evidence*.

---

## 5. Calibration against the author's labels — and why they were not used

The heuristic was checked against the author's own grade-3 relevance labels. It
disagreed on **all four** cases where a grade-3 label exists:

| Query | Heuristic | Author | Passage |
|---|---|---|---|
| `v2-m02` | partial | grade 3 | Euclid, Proposition 32: *"if one of the sides be produced, the exterior angle is equal to…"* |
| `v2-m07` | partial | grade 3 | Book III, Definitions: *"Equal circles are those the diameters of which are equal…"* |
| `v2-x01` | partial | grade 3 | Persian dialogue |
| `v2-x03` | partial | grade 3 | Korean dialogue |

On inspection the disagreements are **the heuristic's fault, and they are
systematic**:

1. **Mathematical propositions state results without connectives.** Euclid
   writes "the exterior angle is equal to the two interior and opposite angles",
   not "because…". The heuristic searches for English explanatory words and
   finds none, so it calls a complete statement `partial`.
2. **Non-English passages contain no English cue words at all.** Both
   multilingual cases score 1.00 on term binding and 0 on connectives, so they
   fall to `partial` or `navigational`.

So the heuristic is **biased toward English expository prose** and
**under-rates mathematics and every non-English domain**. That is stated in the
artifact and belongs in any use of these numbers.

**The heuristic was not tuned to agree with those labels.** Doing so would be
optimising against unverified author labels — the exact failure M13 exists to
catch. The calibration is reported as a finding about *the instrument*, not used
as a training signal. `test_support_audit_declares_its_limitations` asserts that
`action_taken` begins with "none".

---

## 6. What this establishes, and what it does not

**Establishes:**
- No citation in the answered set points at an irrelevant passage (0/11 absent
  or unsupported on the top citation).
- Most citations (10/11) point at on-topic material that does not by itself
  resolve the question.
- The heuristic is unusable for mathematics and non-English material without
  modification, and this is measured rather than suspected.

**Does not establish:**
- That any citation supports a *correct answer*. There are no answers.
- That the passages are sufficient. Sufficiency requires a reviewer.
- That the `direct` verdict is right. It was right on `v2-c01` (ATP synthase
  proton rate, stated plainly) and is a heuristic everywhere else.

---

## 7. Why this is not a substitute for review

A reviewer answering `passages_support_answer` for each question in the booklet
produces exactly the judgement this document cannot. The booklet asks it
directly:

> **Do these passages support the whole answer?** (Yes, entirely / Only partly /
> No, they do not)

Until that field is filled in by someone who is not me, the support of SKYLA's
citations is **characterised, not verified**.

# M13 — Independent Review Plan

**Objective:** obtain genuine independent human validation of SKYLA's knowledge
engine and its benchmark. **Not** a model-building milestone.

**Status at time of writing:** the *process* is complete and tested. The
*participation* is zero. `INDEPENDENT_REVIEW_STATUS: NOT VERIFIED`.

---

## 1. The problem this milestone has to solve

M9, M10, M11 and M12 all ended with the same disclosure: the benchmark was
written by the system's author, so evaluating against it measures agreement with
the author. M12 built a mechanically blind package and could not get it used.

M13's job is to close that gap — or to prove, honestly, that it cannot be
closed from this environment.

**It cannot be closed from this environment.** The agent has no messaging
capability, no contact list, no institutional affiliation and no authorization
to contact anyone. Recruitment requires the project owner to send a message.

What M13 *can* do — and did — is remove every reason a volunteer would say no
except lack of time, and make the time cost small enough to be a reasonable
favour.

---

## 2. What changed from M12, and why

M12's package was correct and unusable. 41 questions, 190 passages, 15,449
words, ~77 minutes of reading before a single judgement is recorded. Volunteer
review of that size does not happen.

| Change | Rationale |
|---|---|
| **Core/extended split** (15 / 26) | 40 minutes is a normal favour between colleagues; 2 hours is not. The core set covers every failure category M12 found. |
| **Self-contained HTML booklet** | A reviewer opens a file in a browser, reads, clicks, exports JSON. No Python, no git, no account. |
| **Plain-text worklist** | For reviewers who prefer paper or email attachments. |
| **One-page briefing** | The M12 instructions are thorough and were written for the author. They are still shipped, but the briefing is what a reviewer actually reads first. |
| **Draft invitation** | Written to be sent *by the owner*, because the agent cannot send it. |

**Nothing about the questions, passages, ordering or identifiers changed.**
That is deliberate: M12's blindness audit (14/14 checks, 20 tests) still applies
unchanged to the content. M13 adds a *presentation* layer and its own 19 tests.

### The stratification disclosure

The core/extended split was chosen using M12's failure categories, which are
author-derived. A reviewer is told the core set "covers the full range of
question types"; they are **not** told which questions the system fails, and the
category is never shown.

This is a real, if small, bias: the core set over-represents categories the
system struggles with, because those are the informative ones. A reviewer who
completes only the core will see a harder sample than the full set. This is
disclosed in `package_meta.json` and in §7 of the final report, and the
comparison tool reports core and full sets separately rather than pooling them.

---

## 3. Reviewer selection criteria

| Criterion | Requirement | Why |
|---|---|---|
| Subject knowledge | First-year undergraduate competence in maths, biology, or programming | No question requires more; the corpus is introductory textbooks |
| Independence from SKYLA | Has not contributed to the corpus, the engine, or the benchmark | The entire point |
| Independence from the author | Not in a reporting relationship that would make disagreement costly | A reviewer who cannot say "you're wrong" is not a reviewer |
| Availability | ~40 minutes | Sized deliberately |

**Excluded:** anyone who has read `M12_FINAL_REPORT.md`, `M12_BASELINE_EVALUATION.md`,
`docs/m12/M12_FAILURE_ANALYSIS.md`, or any earlier milestone report — those
contain the author's labels and conclusions.

**Not required:** a PhD, an academic post, or any credential. The questions are
introductory. Requiring credentials would shrink an already-small pool without
improving the judgement.

---

## 4. Protocol

```
owner sends invitation + core_review.html + briefing
        |
reviewer works independently, no contact with author
        |
reviewer clicks Export -> R-XXXX_responses.json
        |
owner places file in benchmarks/m13/reviewer_responses/
        |
tools/m13_compare.py  -- validates, preserves originals, THEN reveals labels
        |
tools/m12_agreement.py -- pairwise kappa / Fleiss if >=2 reviewers
        |
adjudication, with originals preserved in a separate field
```

### Rules the tooling enforces

1. **Originals are never overwritten.** Adjudication writes
   `adjudicated_classification`; `classification` is untouched.
2. **Contamination is refused, not averaged.** A reviewer who declares having
   seen the key causes the comparison to return `CONTAMINATED` rather than
   silently degrading every agreement figure.
3. **Single reviewers are never called consensus.** With one reviewer, pairwise
   κ is not computed and Fleiss is `null`; the report says "one reviewer's
   judgement", never "agreement".
4. **Denominators are always reported.** `12/13`, never `0.92` alone.
5. **A3/A5 are excluded from author-vs-reviewer agreement**, because partially
   answerable and ambiguous sit genuinely between answerable and not; folding
   them either way would manufacture agreement. This exclusion is documented in
   the tool's output.

---

## 5. What is being measured, and against what

| Comparison | Method | Caveat |
|---|---|---|
| Reviewer vs author labels | proportion of A1/A2/A4 matching `expect_abstain` | author labels are the thing under test |
| Reviewer vs reviewer | raw agreement, pairwise Cohen's κ, Fleiss' κ (≥3) | needs ≥2 reviewers |
| Reviewer passage grades | Krippendorff's α (ordinal) | grading is optional, so pairs will be sparse |
| Reviewer vs engine | does the reviewer's classification imply the engine's decision? | the engine abstains; reviewers classify |

**What is not measured, and why:** factual correctness of *the system's* answers,
because there are none — generation is unavailable. Reviewers evaluate whether
*the passages* support an answer a human would give. That is a statement about
evidence, not about a model's output, and the final report says so.

---

## 6. Adjudication

When reviewers disagree with each other:

1. Record both originals verbatim.
2. Record `adjudicated_classification` with the adjudicator's identity and
   reasoning, in a separate field.
3. Report the disagreement itself as a finding — including when adjudication
   resolves it, because a question that required adjudication is a question
   whose label was not obvious.

**The author does not adjudicate.** An author resolving a dispute between two
reviewers reintroduces exactly the bias the review exists to remove. If
adjudication is needed beyond two reviewers' own reconciliation, it requires a
third independent party.

---

## 7. If nobody can be found

Legitimate and anticipated. The milestone completes with:

```
INDEPENDENT_REVIEW_STATUS:        NOT VERIFIED
NUMBER OF INDEPENDENT REVIEWERS:  0
INVITATIONS SENT:                 0
```

and the final report states plainly that independent validation did not occur,
why, and what is ready. That is a complete M13. It is not a partial one.

---

## 8. Deliverables and where they live

| # | Deliverable | Path |
|---|---|---|
| 1 | Review plan | `docs/m13/M13_REVIEW_PLAN.md` |
| 2 | Reviewer briefing | `docs/m13/M13_REVIEWER_BRIEFING.md` |
| 3 | Invitation draft | `docs/m13/M13_REVIEWER_INVITATION.md` |
| 4 | Review package | `benchmarks/m13/review_package/` |
| 5 | Response templates | `reviewer_response_template.json` (M12), booklet export (M13) |
| 6 | Status record | `benchmarks/m13/independent_review_status.json` |
| 7 | Label comparison | `tools/m13_compare.py` → `benchmarks/m13/comparison.json` (not produced: no responses) |
| 8 | Agreement analysis | `tools/m12_agreement.py` (ready, unused) |
| 9 | Support assessment | `benchmarks/m13/support_audit.json` + `docs/m13/M13_SUPPORT_ASSESSMENT.md` |
| 10 | Corrected benchmark | **not created** — see below |
| 11 | Failure analysis | `benchmarks/m13/failure_analysis.json` |
| 12 | Reproducibility manifest | `benchmarks/m13/reproducibility_manifest.json` |
| 13 | Checksums | `benchmarks/m13/SHA256SUMS.txt` |
| 14 | Deterministic tests | `tests/knowledge/test_m13_review.py` (19) |
| 15 | Final report | `docs/m13/M13_FINAL_REPORT.md` |

### Why no corrected benchmark (deliverable 10)

The milestone permits a corrected benchmark "only if justified and fully
documented". It is **not** created, for two reasons:

1. **The justification is not present.** M12 identified two suspect labels
   (`v2-p03`, `v2-c02`) from the author's own notes and label inconsistency.
   Correcting them now would be the author re-labelling the author's benchmark
   with no independent input — the exact failure this milestone exists to catch.
2. **The milestone forbids it as an ordering.** Labels must not change "before
   preserving the originals and obtaining independent judgments". The originals
   are preserved (`benchmarks/m12/`), but the independent judgements do not
   exist.

The two defects are documented, both variants of every affected statistic are
reported, and the correction is deferred to M14 — to be made *after* reviewers
have spoken, and to be published alongside the originals rather than replacing
them.

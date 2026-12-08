# M12 — Reviewer Agreement

**Status: NO REVIEWERS. NOT VERIFIED.**

---

## 1. Why this document is mostly empty

Reviewer agreement requires reviewers. None were available: I am the only agent
in this environment, I wrote the system, the corpus selection, all 41 questions
and every label. There is no second party to compare against.

The milestone forbids manufacturing reviewer identities or agreement scores, so
this document records:

1. what was **built** for agreement measurement (it is ready),
2. what would be **computed** when responses arrive, and
3. precisely what remains outstanding.

It does not report an agreement figure, because reporting one would require
inventing data.

---

## 2. What is ready

| Component | Path | State |
|---|---|---|
| Blinded package | `benchmarks/m12/review_package/` | built, 14/14 blindness checks, 20 tests |
| Response schema | `benchmarks/m12/reviewer_response_schema.json` | defined |
| Response validator | `tools/m12_validate_responses.py` | implemented and self-tested |
| Response template | `benchmarks/m12/review_package/reviewer_response_template.json` | generated per question |
| Response directory | `benchmarks/m12/reviewer_responses/` | **empty, as designed** |

The validator already handles the two-reviewer case: given multiple files it
reports how many questions every reviewer judged and how many only some did,
which is the denominator issue that silently corrupts agreement statistics.

---

## 3. What will be computed

When ≥2 response files exist, `tools/m12_agreement.py` computes:

| Measure | Method | Why |
|---|---|---|
| Raw agreement on classification | proportion of identical A1–A5 codes | the primary figure; interpretable without assumptions |
| Cohen's κ (A1–A5) | `(p_o − p_e) / (1 − p_e)` | chance-corrected, for two reviewers |
| Fleiss' κ | for ≥3 reviewers | generalises Cohen's |
| Agreement on grade ≥ 2 | binary collapse of the 0–3 grades | grade disagreement of 2 vs 3 is less serious than 0 vs 3 |
| Krippendorff's α (ordinal) | on `passage_grades` | handles missing data, which is certain here since grading is optional |
| Disagreement list | every case where codes differ | preserved verbatim for adjudication |

**Preservation rule, enforced in the implementation:** adjudicated labels are
written to a *separate* field (`adjudicated_classification`) with the original
`classification` untouched. Adjudication must never overwrite a reviewer's
original judgement, because the original is evidence about the question's
difficulty and the adjudicated value is evidence about agreement.

---

## 4. What agreement would and would not show

**Would show:** that two people reading the same passages reached the same
conclusions often enough for the labels to be usable as a measurement.

**Would not show:** that the labels are correct. Two reviewers can agree and
both be wrong. High κ with a systematically mistaken rubric is a well-known
failure mode, and it is why the rubric boundary rules are stated explicitly in
the instructions rather than left to taste.

**Would not show:** that the engine is good. Reviewer agreement measures the
*measuring instrument*, not the thing measured.

---

## 5. Outstanding work

| # | Item | Blocked on |
|---|---|---|
| 1 | Obtain ≥2 reviewers with relevant subject knowledge | availability of people |
| 2 | Reviewers complete `queries_blind.json` | item 1 |
| 3 | Validate submissions | item 2 |
| 4 | Compute agreement | item 3 |
| 5 | Adjudicate disagreements, preserving originals | item 4 |
| 6 | Compare engine behaviour to independent labels | item 5 |
| 7 | Restate `INDEPENDENT_REVIEW_STATUS` | item 6 |

Until all seven are done, the status is **NOT VERIFIED** and every M12 result
remains author-evaluated.

---

## 6. A note on self-review

I inspected the package during the blindness audit. That is author review. It is
recorded in `M12_BLINDNESS_AUDIT.md` under **human-confirmed blindness: NOT
VERIFIED**, and it is *not* independent validation. Describing author
self-review as independent would be the specific misrepresentation this
milestone exists to prevent.

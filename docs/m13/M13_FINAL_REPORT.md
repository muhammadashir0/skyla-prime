# M13 — Final Report
## Independent Ground-Truth Validation

**Branch:** `arena/2a497c0e-skyla-prime` · **Base:** `5843791` (M12 tip)
**Corpus:** `1bedd64a…52189` — 451 docs / 10,336 chunks, **unchanged**
**Engine:** **unmodified** — verified against the M12 frozen manifest

---

## 1. Verdict up front

M13 set out to obtain genuine independent human validation. **It did not get
any.** No reviewer was found, because no reviewer could be reached from this
environment — the agent has no messaging capability, no contact list, no
affiliation, and no authorization to contact anyone on the owner's behalf.

What M13 did instead is make that outcome *useful*: it built a review process
that a volunteer can actually complete, proved the process works, and measured
what can be measured without a human — then said plainly where the line is.

```
INDEPENDENT_REVIEW_STATUS:        NOT VERIFIED
NUMBER OF INDEPENDENT REVIEWERS:  0
INVITATIONS SENT:                 0
```

**The substantive finding.** M12 established that citation *integrity* is
perfect (72/72) and proves nothing about support. M13 tested the specific
failure the milestone names — *a valid citation pointing at an irrelevant
passage* — and found **zero** instances on the top citation of any answered
question. But only **1 of 11** top citations both bound the question's terms and
explained the relation. Ten of eleven point at material that is on-topic and does
not resolve the ask. The system reliably finds *relevant* text and rarely finds
*evidence*.

**The one-sentence version:** *the review process is ready and nobody has used
it; the engine's citations never point at irrelevant passages but usually point
at something that doesn't answer the question; and 15% of the benchmark's
questions are ones the system cannot answer in the words they are asked.*

---

## 2. Engineering status

| Item | Status |
|---|---|
| Implementation | **COMPLETE** — 4 tools, 19 tests, 8 artifacts, 6 documents |
| Production engine modified? | **No** — hash-verified against M12 manifest |
| Corpus modified? | **No** — fingerprint verified |
| Boundaries tuned? | **No** — 0.80 unchanged, asserted by test |
| New dependencies | **None** |
| Full regression suite | **1716 passed, 86 skipped, 0 failed** (1697 baseline + 19 M13) |
| Determinism | **VERIFIED** — booklet and artifacts byte-identical across rebuilds |
| Reproducibility | **VERIFIED** — documented regeneration order |
| Preservation | see §8 |

### What was added

| Path | Purpose |
|---|---|
| `tools/m13_review_package.py` | core/extended split + HTML booklet + text worklist |
| `tools/m13_compare.py` | label comparison, preserved originals, contamination refusal |
| `tools/m13_support_audit.py` | citation factual-support assessment |
| `tools/m13_failure_analysis.py` | 15-class taxonomy with per-class evidence |
| `tests/knowledge/test_m13_review.py` | 19 deterministic tests |

### The one design decision worth arguing about

M12's package was correct and unusable: 41 questions, 15,449 words, ~77 minutes
of reading before a judgement is recorded. Volunteer review of that size does not
happen.

M13 adds a **15-question core set** (~40 minutes) that covers every failure
category, plus a self-contained HTML booklet that needs only a browser. Content,
ordering and identifiers are **unchanged** from M12, so its blindness audit
(14/14 checks, 20 tests) still applies.

**The cost of that decision, disclosed:** the core set is stratified on M12's
failure categories, which are author-derived. A reviewer completing only the core
sees a sample weighted toward questions the system struggles with. That is
deliberate — those are the informative ones — but it means core-set results and
full-set results must not be pooled, and the comparison tool reports them
separately.

---

## 3. Reviewer participation

### What was sought

Six recruitment routes were specified by the milestone. **None was attempted**,
and the reason is the same for all six: no channel exists.

| Approach | Attempted | Why not |
|---|---|---|
| Academic contacts | No | no email, no affiliation, no address book |
| University research groups | No | unsolicited contact is prohibited without authorization |
| Subject-matter experts | No | same |
| Knowledge-engineering communities | No | posting the package publishes the benchmark; needs authorization |
| Research collaborators | No | the project has one contributor |
| Professional communities | No | same as communities |

An invitation was **drafted**, not sent: `docs/m13/M13_REVIEWER_INVITATION.md`,
in two registers (personal and academic). Sending it is the owner's decision and
the owner's action.

**What the owner needs to do** is described in §5 of that document and amounts
to: send it to someone you know who teaches or studied maths, biology or computer
science, who has not read the M12 reports.

### What is ready the moment someone says yes

| Component | State |
|---|---|
| Core booklet (15 Q, ~40 min) | `benchmarks/m13/review_package/core_review.html` |
| Full booklet (41 Q) | `full_review.html` |
| Paper worklist | `core_review.txt` |
| One-page briefing | `docs/m13/M13_REVIEWER_BRIEFING.md` |
| Full rubric | `docs/m12/M12_BLIND_REVIEW_INSTRUCTIONS.md` |
| Response schema | `benchmarks/m12/reviewer_response_schema.json` |
| Validator | `tools/m12_validate_responses.py` |
| Comparison + agreement | `tools/m13_compare.py`, `tools/m12_agreement.py` |

The booklet's Export button was verified end-to-end: its output shape validates
against the response schema (`test_booklet_export_shape_validates_against_schema`).
A reviewer's forty minutes will not be lost to a format error.

---

## 4. Independent validation status

```
MACHINE_TESTED_BLINDNESS:         PASS  (M12: 14/14 checks + 20 tests; M13: 3 files scanned clean)
HUMAN_CONFIRMED_BLINDNESS:        NOT VERIFIED
REVIEWER_INDEPENDENCE:            NOT VERIFIED  (no reviewers)
BENCHMARK_CREATION_INDEPENDENCE:  NOT CLAIMED   (author wrote all 41 questions)
INDEPENDENT_REVIEW_STATUS:        NOT VERIFIED
```

### What the blindness testing is worth

M13's reviewer-visible files were scanned for every label, method name, original
id and author note; all three are clean. That is a real guarantee about bytes.
It is **not** evidence that a reviewer would reach a different conclusion than
the author — only that they cannot read the author's conclusion off the file.

M12's audit found two genuine leaks this way, including one the prose audit
missed entirely. That is what machine-tested blindness buys, and it is all it
buys.

### What would change the status

Two valid, independent response files in `benchmarks/m13/reviewer_responses/`.
The tooling then produces `comparison.json` with author-vs-reviewer agreement,
pairwise κ, Fleiss' κ, and every disagreement preserved verbatim. Nothing else
is required, and nothing about that pipeline is untested.

---

## 5. Factual-support findings

Full detail: `docs/m13/M13_SUPPORT_ASSESSMENT.md` · artifact:
`benchmarks/m13/support_audit.json`.

| Measure | Result |
|---|---|
| Citations assessed | 27, from 11 of 41 queries (30 abstained) |
| Top citation **irrelevant** (`absent`/`unsupported`) | **0 / 11** |
| Top citation `direct` (binds ≥80% of terms **and** explains) | **1 / 11** |
| Top citation `partial` | 10 / 11 |

**The milestone's stated test passes:** no citation points at an irrelevant
passage. **The stronger reading does not:** ten of eleven answer no question.

### A measured bias in my own instrument

The heuristic was checked against the author's grade-3 labels and disagreed on
all four. Inspection showed the heuristic is at fault, systematically:

1. **Mathematics:** Euclid states results without explanatory connectives —
   "the exterior angle is equal to…", not "because…". The heuristic requires a
   connective, so it marks complete propositions `partial`.
2. **Non-English:** no English cue words exist, so every multilingual passage
   degrades to `partial` or `navigational`.

The heuristic is therefore **unusable for mathematics and non-English material**
without modification. It was **not tuned** against those labels — optimising
against unverified author labels is precisely the failure this milestone exists
to catch — and a test asserts the recorded action was "none".

---

## 6. Failure analysis

Full detail: `benchmarks/m13/failure_analysis.json`. Threshold unchanged at
0.80; `threshold_changed: false` asserted by test.

| Class | Count |
|---|---|
| `vocabulary_mismatch` | **15** |
| `insufficient_evaluation_data` | 13 |
| `no_failure` (agreement) | 8 |
| `incorrect_benchmark_label` | **2** |
| `corpus_knowledge_absent` | **2** |
| `chunking_failure` | **1** |
| `citation_support_failure` | **0** |
| `retrieval_failure` | 0 |
| `ranking_failure` | 0 |
| `evidence_admission_failure` | 0 |
| `unclassified` | 0 |

M12's numbers reproduce exactly, which is the point: two independently written
classifiers, same corpus, same conclusion.

**Three classes are declared blocked rather than dropped** — `question_ambiguity`
(needs a reviewer), `direct_reasoning_failure` and `synthesis_failure` (need
generation), and a fourth is structural: `reviewer_disagreement` (needs
reviewers). A test asserts each blocked class has zero cases, so a future run
cannot quietly file a case under an unmeasurable heading.

---

## 7. Corrected benchmark: deliberately not produced

Deliverable 10 permits a corrected benchmark "only if justified and fully
documented". It was **not** created.

1. **The justification is not present.** M12 identified two suspect labels
   (`v2-p03`, `v2-c02`) from the author's own notes. Correcting them now would be
   the author re-labelling the author's benchmark with no independent input.
2. **The milestone forbids the ordering.** Labels must not change "before
   preserving the originals and obtaining independent judgments". Originals are
   preserved; judgements do not exist.

Both defects remain documented, both variants of every affected statistic remain
reported (false answers: 1/13 as frozen, 3/15 corrected), and correction is
deferred to M14 — to be published *alongside* the originals, never replacing
them.

---

## 8. Git and preservation

| Item | Status |
|---|---|
| Commits | small, auditable, grouped by phase |
| Force-push | **never** |
| Remote publication | verified by querying the remote SHA via API, **not** by push exit code |
| Publication status | **PUBLISHED** — remote `a861bd4` matches local (§9) |

**Shallow-repository note.** This checkout is grafted at `cb4cfce`, so range
bundles cannot be cloned. M13 uses a `HEAD` bundle and **tests restoration by
cloning it and running the suite in the clone**.

---

## 9. Publication status — verified against the remote

```
LOCAL  HEAD:  a861bd440aa74173ae460dde193294c73f784bba
REMOTE HEAD:  a861bd440aa74173ae460dde193294c73f784bba
STATUS:       ALL M13 COMMITS PUBLISHED (4 commits, 5843791..a861bd4)
```

Verified by querying `gh api repos/.../git/ref/heads/arena/...` and comparing
to `git rev-parse HEAD`, not by trusting a push exit code — which is worth
stating because `git push` **exits 0 in this harness even when it fails**.

The first attempt timed out at 100 s with the remote still at `308a50c`. A
second attempt succeeded once `github.com` began responding (`api.github.com`
returned 200 throughout; `github.com` was returning nothing and later returned
200). This is the same intermittent block M11 and M12 recorded, and it is
reported rather than worked around: no firewall changes, no proxy tricks, no
history rewrite.

| Commit | Subject |
|---|---|
| `f44403a` | m13: practical review package, briefing and invitation draft |
| `49643fa` | m13: comparison tooling, support audit and evidence-based taxonomy |
| `d1daf7d` | m13: tests, review plan and final report |
| `a861bd4` | m13: checksums for the M13 artifact set |

---

## 10. Model capability

| Capability | Status | Evidence |
|---|---|---|
| Retrieve a relevant document | **DEMONSTRATED** | recall@10 = 22/26, document-level |
| Rank the best document first | **WEAK** | recall@1 = 8/26, MRR 0.483 |
| Cite text that resolves exactly | **DEMONSTRATED** | 72/72 (M12) |
| Cite an *irrelevant* passage | **NOT OBSERVED** | 0/11 top citations (M13) |
| Cite a passage that *answers* the question | **RARE** | 1/11 top citations (M13) |
| Decline unanswerable questions | **DEMONSTRATED** | 12/13 |
| Answer answerable questions | **POOR** | 10/28 |
| Determine evidence sufficiency | **NOT IMPLEMENTED** | requires a reviewer |
| Generate an answer | **UNAVAILABLE** | no model present |
| Reason over multiple passages | **UNAVAILABLE** | requires generation |
| Handle non-segmented scripts | **BROKEN** | Thai tokenises to character fragments |

No claim of semantic understanding is made anywhere in this report.

---

## 11. Production readiness

**Not production-ready.** Unchanged from M12's assessment, and M13 does not
strengthen it — a validation milestone that cannot validate cannot improve a
readiness case.

| Dimension | Assessment |
|---|---|
| Citation trustworthiness | **Sound** — 72/72 integrity, 0/11 irrelevant |
| Citation usefulness | **Weak** — 1/11 directly answers |
| Retrieval | **Marginal** — right document at rank 10 for 85%, rank 1 for 31% |
| Answer coverage | **Inadequate** — refuses 64% of answerable questions |
| Answer correctness | **Unknown** — never measured |
| Evidence sufficiency | **Unknown** — never measured |
| Independent validation | **None** |
| Benchmark validity | **Compromised** — author-written, 2 of 41 labels wrong |

Fit for: **retrieval with verifiable provenance**. Not fit for: **question
answering**.

---

## 12. Recommended next milestone — M14

**Proposal only. Not started.**

**Priority zero, blocking everything else: get a reviewer.** Every hypothesis
below is currently evaluated against labels written by the person proposing the
fix. Until that changes, further milestones produce more of the same. One
colleague, forty minutes, core set. That is the whole ask.

Then, in order of expected value:

**1. A generation model, so correctness becomes measurable.** Every correctness,
support and synthesis question is unanswerable *as a measurement problem*. M13
had to characterise support rather than verify it purely because there is no
answer to check. Without this, no future milestone can claim the system answers
anything.

**2. Question-side normalisation from question syntax.** 15 of 33 failures are
vocabulary mismatch; M11 refuted six statistical repairs. The remaining idea is
grammatical — strip imperatives and quantifier scaffolding — and it must be
validated on questions written *before* the rule, against a reviewer's labels,
not mine.

**3. Repair the support heuristic for mathematics and non-English text.** M13
measured that it fails there. That is a concrete, bounded, falsifiable fix.

**What not to do:** lower the coverage threshold. Three milestones of measurement
now agree that it cannot work: at the level needed to admit the mismatched
questions, the known-leaky negative is admitted too.

---

## 13. Summary

| | |
|---|---|
| **Engineering** | complete; 1716 tests pass; engine and corpus unchanged |
| **Reviewer participation** | **0 reviewers, 0 invitations sent, 2 drafted** |
| **Independent validation** | **NOT VERIFIED** |
| **Factual support** | 0/11 citations irrelevant; 1/11 answer the question |
| **Key finding** | citations are trustworthy and usually unhelpful |
| **Preservation** | bundle created, restoration tested by cloning |
| **Remote** | **published** — `a861bd4` confirmed via API |

M13's honest product is a working review apparatus that nobody has switched on,
plus one measured result about citations that the author could not have obtained
by asserting harder: **the system never cites garbage, and it usually cites
something that does not answer the question.** Those are different failures, and
only the first was previously understood to be fine.

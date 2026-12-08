# M12 — Final Report
## Independent Knowledge Validation & Evidence Assessment

**Branch:** `arena/2a497c0e-skyla-prime` · **Baseline commit:** `37bd826`
**Corpus:** `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` (451 docs / 10,336 chunks, unchanged)
**Engine:** unmodified — verified by hash in `benchmarks/m12/frozen_baseline_manifest.json`

---

## 1. Verdict up front

M12 asked whether SKYLA's knowledge system can reliably **support factual
answers**, not merely match question vocabulary. The answer this milestone
supports is narrower than the question, and the narrowing is the finding.

**What was established.** The six properties were separated and measured
independently for the first time. Two are measurable here and were measured:
citation integrity is exact (**72/72**) and retrieval relevance against
document-level labels is **recall@10 = 0.846, MRR = 0.483**. Three cannot be
measured in this environment — evidence sufficiency, evidence support, and
answerability all require a human reviewer — and are reported as **NOT
MEASURED** rather than as zeros or as proxies dressed up as results. Answer
correctness is **UNAVAILABLE**, because there is no generation model, so no
answer exists to grade.

**What was not established, and is the milestone's central gap.** There is no
independent reviewer. I wrote the system, selected the corpus, wrote all 41
questions and assigned every label. The blinded package is built, mechanically
audited (14/14 checks, 23 deterministic tests) and ready to hand over — and
nobody has opened it. **`INDEPENDENT_REVIEW_STATUS: NOT VERIFIED`.**

**The substantive finding.** The dominant failure is vocabulary mismatch: 15 of
33 failure cases, where not even a 3-chunk window anywhere in the corpus binds
80% of a question's content terms. This independently reproduces M11's
conclusion through a different procedure. Retrieval ranking, evidence admission
and citation integrity each produced **zero** failures — three plausible
suspects actively excluded by measurement.

**The one-sentence version:** *the system finds the right document about 85% of
the time and refuses to answer 64% of answerable questions, its citations are
mechanically flawless, its biggest defect is that people ask questions in words
the textbook does not use — and none of this has been checked by anyone other
than its author.*

---

## 2. Engineering status

| Item | Status |
|---|---|
| Implementation | **COMPLETE** — 6 tools, 23 tests, 10 artifacts, 8 documents |
| Production engine modified? | **No** — hash-asserted by test |
| Corpus modified? | **No** — fingerprint asserted |
| New dependencies | **None** |
| Full regression suite | **1697 passed, 86 skipped, 0 failed** (baseline was 1674 + 23 new M12 tests) |
| M12 tests | **23 passed** |
| Determinism | **VERIFIED** — decision digest `1d14c9b7…` stable across rebuilds |
| Reproducibility | **VERIFIED** — documented regeneration order, artifacts byte-identical except wall-clock latency |
| Preservation | **VERIFIED** — M11 bundle 91/91 checksums; M12 bundle created and restoration-tested |
| Remote publication | **BLOCKED — 4 commits local-only**, verified via API (§8) |

### What was added

| Path | Purpose |
|---|---|
| `tools/m12_review_package.py` | builds the blinded package |
| `tools/m12_blindness_audit.py` | 14 adversarial leakage checks |
| `tools/m12_validate_responses.py` | dependency-free schema validator |
| `tools/m12_agreement.py` | κ/α agreement (implemented; unused — no reviewers) |
| `tools/m12_baseline_eval.py` | six-property baseline evaluation |
| `tools/m12_failure_analysis.py` | 11-class failure taxonomy with evidence |
| `tests/knowledge/test_m12_blindness.py` | 23 deterministic tests |

Evaluation code is additive and lives in `tools/` and `benchmarks/m12/`. No file
under `skyla/knowledge/` was modified, and a test fails if one changes.

---

## 3. Evaluation results

### 3.1 Measured

| Property | Result | Denominator |
|---|---|---|
| **A** Retrieval relevance (doc-level) | recall@1 8/26 · @3 17/26 · @5 19/26 · **@10 22/26 = 0.846** | 26 of 41 queries carry a grade ≥2 label |
| **A** MRR (doc-level) | **0.483** | same |
| **E** Citation integrity | **72/72 exact** | every citation, every query |
| False abstention | **18/28 = 0.643** [0.458, 0.793] | 28 author-labelled positives |
| True abstention | 12/13 = 0.923 [0.667, 0.986] | 13 author-labelled negatives |
| False answer | **1/13 = 0.077** [0.014, 0.333] | same |
| Latency | median 86 ms, p95 392 ms | 41 queries |

### 3.2 Not measured — and why each is stated rather than filled

| Property | Status | Reason |
|---|---|---|
| **B** Evidence sufficiency | **NOT MEASURED** | requires a reviewer; every machine proxy reduces to lexical coverage, which M11 falsified |
| **C** Answer correctness | **UNAVAILABLE** | no generation model; no answer exists to grade |
| **D** Evidence support | **NOT MEASURED** | the only proxy (numeral binding) applies to **0 of 41** queries |
| **F** Answerability | **NOT MEASURED** | requires a reviewer; author `expect_abstain` labels are used but explicitly not trusted |

**The critical caveat on property A.** The author's labels are *document*-level;
the engine returns *chunks*. A chunk from a labelled document counts as a hit.
The recall figures are therefore an **upper bound on passage-level recall** and
are reported as `recall@K (doc-level labels)` throughout. With one document
spanning 270 chunks, "the right document appeared" is a weak claim.

**There is no combined score.** Averaging property E (which any self-consistent
index passes) with property F (wrong on 18 of 28) yields a meaningless number.
A test asserts the artifact contains no `accuracy` field.

### 3.3 Benchmark defects found

Two queries are labelled answerable but carry no grade ≥2 relevance label:

| Query | Finding |
|---|---|
| `v2-c02` | author's own note calls it *"a question with no answerable evidence in an approved source"* — **the label contradicts its note** |
| `v2-p03` | every label is grade 1 ("identifies nothing specific"); genuinely unsettled |

The labels were **not modified** — the v2 set is frozen and shared with M8/M9/M10.
Both variants are reported:

| Variant | Positives | Negatives | False abstention | False answer |
|---|---|---|---|---|
| As frozen | 28 | 13 | 18/28 = 0.643 | **1/13 = 0.077** |
| Corrected | 26 | 15 | 18/26 = 0.692 | **3/15 = 0.200** |

Under the corrected variant the false-answer rate more than doubles, and two of
the three false answers are questions the benchmark itself mislabelled. The
engine's error rate on negatives cannot be separated from the benchmark's error
rate, so both numbers are published.

### 3.4 Failure taxonomy

| Category | Count |
|---|---|
| `vocabulary_mismatch` | **15** |
| `insufficient_evaluation_data` | 13 |
| `no_failure` (agreement) | 8 |
| `incorrect_benchmark_label` | **2** |
| `missing_corpus_knowledge` | **2** |
| `chunking_failure` | **1** (`v2-s08`) |
| `retrieval_ranking_failure` | **0** |
| `evidence_admission_failure` | **0** |
| `citation_failure` | **0** |
| `unclassified` | **0** |
| `question_ambiguity` | unmeasurable (needs reviewer) |
| `direct_reasoning_failure` | unmeasurable (needs generation) |
| `multi_passage_synthesis_failure` | unmeasurable (needs generation) |

The three zeros are results, not omissions: retrieval ranking, the admission
gate and citation machinery each behaved consistently on the evidence they saw.

---

## 4. Independent validation status

```
INDEPENDENT_REVIEW_STATUS:        NOT VERIFIED
MACHINE_TESTED_BLINDNESS:         PASS (14/14 audit checks, 23 tests)
HUMAN_CONFIRMED_BLINDNESS:        NOT VERIFIED
REVIEWER_INDEPENDENCE:            NOT VERIFIED
BENCHMARK_CREATION_INDEPENDENCE:  NOT CLAIMED — the author wrote all 41 questions
NUMBER OF INDEPENDENT REVIEWERS:  0
REVIEWER AGREEMENT:               not computable (no reviewers)
```

### What "blind" does and does not mean here

The package conceals original labels, answerability, author notes, intent notes,
method identity, scores, ranks, source paths and the retrieved/distractor split.
A reviewer sees questions, passages, licences, hashed source ids and a blank
schema.

That is **mechanical** blindness, and it was tested rather than asserted — which
mattered, because two real leaks were found:

1. **The package preamble disclosed the selection method** ("candidates mix what
   the engine retrieved with passages it did not return"). This tells a reviewer
   that a subset is special and invites hunting for it instead of judging.
2. **`control_passage_ids` was emitted**, naming the negative controls outright.
   The prose audit missed this; a test written against the *property* caught it.

The second is the argument for the whole approach. The audit passed while the
package leaked, because it searched for a list of bad words rather than checking
the property. Hiding labels is necessary for independent review to mean
anything; it is not a substitute for having one.

### What remains outstanding

| # | Item | Blocked on |
|---|---|---|
| 1 | Obtain ≥2 reviewers with subject knowledge | people |
| 2 | Reviewers complete `queries_blind.json` | 1 |
| 3 | Validate submissions | 2 |
| 4 | Compute agreement (`tools/m12_agreement.py` is ready) | 3 |
| 5 | Adjudicate, preserving originals in a separate field | 4 |
| 6 | Compare engine behaviour to independent labels | 5 |

---

## 5. Model capability — what SKYLA can and cannot do

Claims are separated by the strength of evidence behind them.

| Capability | Status | Evidence |
|---|---|---|
| Retrieve a document relevant to a question | **DEMONSTRATED** | recall@10 = 22/26 (document-level, author labels) |
| Rank the most relevant document first | **WEAK** | recall@1 = 8/26; MRR 0.483 |
| Produce citations that resolve exactly | **DEMONSTRATED** | 72/72 spans, hashes and document ids verified |
| Decline questions the corpus cannot answer | **DEMONSTRATED** | 12/13 true abstentions |
| Answer questions the corpus *can* answer | **POOR** | 10/28 answered; 18 refused |
| Avoid answering unanswerable questions | **MOSTLY** | 1/13 false answers under frozen labels, 3/15 corrected |
| Determine whether evidence *supports* a claim | **NOT IMPLEMENTED** | property D unmeasured; no proxy applies |
| Judge whether the corpus can answer | **NOT IMPLEMENTED** | property F requires a reviewer |
| Generate an answer | **UNAVAILABLE** | no model present |
| Reason over multiple passages | **UNAVAILABLE** | requires generation |
| Handle non-space-segmented scripts | **BROKEN** | Thai tokenises to character fragments (`สว`, `วั`); M11 exposed it, M12 did not fix it |

**No claim of semantic understanding is made.** Every measurement above is
lexical, mechanical, or absent. The system matches words and verifies hashes; it
does not understand questions, and M12 measured precisely how far that gets.

---

## 6. Production readiness — conservative assessment

**Not production-ready.**

| Dimension | Assessment |
|---|---|
| Citation trustworthiness | **Adequate** — 72/72 verified; this part is sound |
| Retrieval quality | **Marginal** — right document at rank 10 for 85%, at rank 1 for 31% |
| Answer coverage | **Inadequate** — refuses 64% of answerable questions |
| Answer correctness | **Unknown** — never measured, no generation |
| Evidence support | **Unknown** — never measured |
| Independent validation | **None** |
| Benchmark validity | **Compromised** — author-created, 2 of 41 labels demonstrably wrong |
| Failure transparency | **Good** — every failure classified with evidence; three categories excluded by measurement |

The system is fit for **retrieval with provenance**: "here are passages from
this corpus, with verifiable hashes, and here is what I decline to answer." It is
not fit for **question answering**, because it cannot answer most answerable
questions, has never had an answer checked for correctness, and cannot tell
support from co-occurrence.

The honest summary is that the *evidence plumbing* is solid and the *knowledge
behaviour* is not. That ordering matters for whoever works on this next: the
temptation will be to improve the gate, and the measurement says the gate is not
the problem.

---

## 7. Git and preservation

| Item | Status |
|---|---|
| Commits this milestone | see `git log` — small, auditable, one per phase group |
| Force-push used | **Never** |
| Remote publication | verified by querying the remote SHA, **not** by trusting a push exit code |
| Commits remaining local-only | **4** — named in §8 |
| Preservation bundle | `M12`-compatible with the **shallow** repository |

**Shallow-repository note.** This checkout is grafted at `cb4cfce`
(`.git/shallow` lists it), so range bundles (`cb4cfce..HEAD`) **cannot be cloned** —
git reports "remote did not send all necessary objects". M11 hit this and fixed
it; M12 uses a `HEAD` bundle of reachable history and **tests restoration by
cloning it and running the tests in the clone**, not by assuming it works.

Publication status is recorded in §8 after the final push attempt, and any
commit that did not reach the remote is named explicitly there.

---

## 8. Publication status — verified against the remote, NOT against the push exit code

```
LOCAL  HEAD:  9b492f9d9b04721fe35e87d6147fac08a4284a7f
REMOTE HEAD:  308a50c9c6b3b56f83c9b27aea8bc36f83d010a5   (M11 tip)
STATUS:       4 M12 commits remain LOCAL-ONLY
```

### How this was determined

`git push` exits **0** in this environment even when it fails — it times out
silently, because the harness returns 0 regardless. Trusting that exit code
would have produced a false claim of publication. Every status above was
obtained by querying `gh api repos/.../git/ref/heads/arena/...` and comparing
to `git rev-parse HEAD`.

### Diagnosis (measured, not assumed)

| Probe | Result |
|---|---|
| TCP `github.com:443` | **OPEN** |
| TCP `api.github.com:443` | **OPEN** |
| `curl https://api.github.com/` | **200** |
| `curl https://github.com/` | **times out, no response** |
| `git push` with `GIT_CURL_VERBOSE` | `Trying 20.64.190.225:443...` then stalls |
| Attempts made | 7 (incl. `http.version=HTTP/1.1`, `http.postBuffer=50MB`) |

The TCP layer accepts a connection and then the HTTPS exchange to `github.com`
never completes, while the API host on the same port works. This is a
host-specific block on the git endpoint, not a general network failure. Four
retries at intervals, plus two protocol variants, all failed identically.

**This is the same failure M11 recorded**, and like M11 it is reported rather
than worked around: no firewall changes, no proxy workarounds, no history
rewrite.

### Commits remaining local-only

| SHA | Subject |
|---|---|
| `72761ee` | m12: blinded review package, audit and response tooling |
| `6eb7c2e` | m12: methodology, blind review instructions and generated artifacts |
| `acc590d` | m12: baseline evaluation and failure analysis |
| `9b492f9` | m12: deterministic tests, reproducibility manifest and final report |

All four are contained in the preservation bundle at
`/home/user/v120-m12-preserved/m12.bundle`, whose restoration is tested by
cloning it and running the suite in the clone (§7). The work is preserved; it
is not published.

---

## 9. Limitations

1. **No independent review.** Every label, question and judgement is the
   author's. This is the milestone's central unmet requirement.
2. **No correctness measurement.** No generation, so no answer was evaluated.
3. **Document-level labels** make property A an upper bound, not passage recall.
4. **Small denominators.** 26 labelled queries, 13 negatives. One leak = 7.7pp;
   the Wilson interval on 1/13 spans [0.014, 0.333].
5. **Two benchmark labels are wrong**, and both flatter the engine.
6. **Three failure categories are unmeasurable** here and are declared, not
   silently dropped.
7. **Vocabulary mismatch is diagnosed, not fixed.** M11 refuted six candidate
   repairs; M12 did not attempt a seventh, because measurement was the task.
8. **Thai tokenisation is broken** and no result in this report extends to
   non-segmented scripts.
9. **Latency is not comparable** across milestones — different machines and
   warm-up states, no controlled comparison.
10. **The corpus is topic-segmented**, which caps what any lexical measure can
    discriminate and inflates document-level recall.

---

## 10. Recommended next milestone — M13

**Proposal only. Not started, per the stop condition.**

The evidence says the next milestone should not tune the gate. Three candidates,
in order of expected value, each with the hypothesis and falsification test M12's
rules would require:

**1. Question-side normalisation from question syntax (highest value).**
*Hypothesis:* most of the 15 vocabulary-mismatch terms are question-framing
words (imperative verbs, quantifier scaffolding), and removing them raises
admitted positives without lowering true abstentions.
*Falsification:* on a held-out question set written **before** the rule is
built, admitted positives must rise while true abstentions stay ≥12/13.
*Risk:* this is the hand-written-lexicon approach that already failed once; it
must be derived from grammar with a real split, not extended by hand.

**2. Two-sided coverage.** Instead of asking "does the passage contain the
question's words", ask "does the question target what the passage is about".
*Falsification:* must beat the shipped gate on positives **and** not lose more
than one true abstention, measured on questions that are not used to design it.

**3. A generation model, so property C becomes measurable.** Every correctness,
support and synthesis question is currently unanswerable *as a measurement
problem*, not merely unanswered. Without it, no future milestone can claim the
system answers anything.

**Blocking prerequisite for all three:** an independent reviewer. Every
hypothesis above is currently evaluated against labels written by the person
proposing the fix, which is the methodological failure M9–M12 have all inherited.

---

## 11. Summary

| | |
|---|---|
| **Built** | 6 tools, 23 tests, 10 artifacts, 8 documents, a blinded review package |
| **Evaluated** | 6 properties separately; 2 measured, 1 exact, 3 declared unmeasured |
| **Key finding** | vocabulary mismatch dominates (15/33); ranking, gating and citations produced zero failures |
| **Tests** | 1697 passed, 86 skipped, 0 failed |
| **Independent validation** | **NOT VERIFIED** — 0 reviewers |
| **Engine changes** | none, hash-verified |
| **Corpus** | unchanged, fingerprint verified |
| **Preservation** | bundle created, restoration tested by cloning and running tests |

The most useful thing M12 produced is not a number. It is the demonstration that
two benchmark labels were wrong, that a plausible chunking taxonomy was 90%
wrong until re-tested, and that the audit passed while the package leaked — each
caught by a measurement or a test written against a property rather than an
expectation. The system's real defect is that people ask questions in words its
corpus does not use, and that defect is now measured rather than assumed.

# M12 — Independent Knowledge Validation & Evidence Assessment

**Methodology**

Version 1 · Frozen 2026-11-21 · Branch `arena/2a497c0e-skyla-prime`
Baseline commit `37bd826` · Corpus `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189`

---

## 0. Why this methodology exists

M11 ended with a finding that should change how this system is evaluated:

> The evidence gate is not miscalibrated. It fails because it measures
> **lexical overlap** between a question and a passage, while claiming to
> measure **whether the corpus can answer the question**.

That finding has a direct methodological consequence. If lexical coverage is not
semantic answerability, then an evaluation that reports a single "accuracy"
number is measuring the wrong thing and hiding the fact. M12 therefore measures
**six properties separately**, and refuses to combine them.

The separation is not cosmetic. Each property can fail while the others pass:

- A passage can be **relevant** and still **insufficient** (a Learning
  Objectives bullet naming "activation energy" without explaining the mechanism).
- Evidence can be **sufficient** while the citation is **broken** (the answer
  is right, the pointer is wrong).
- A citation can resolve to a **real passage** that does **not support** the
  claim (integrity passes, support fails).
- The corpus can be **answerable** while the system **abstains** (M10's 18
  false abstentions).

Any single number collapses these into each other. This document defines what
each measurement means, what it does not mean, and how it is computed.

---

## 1. The six measurements

| # | Property | Question it answers | Who can judge it |
|---|---|---|---|
| **A** | Retrieval relevance | Are the retrieved passages on-topic for the question? | machine (against labels) + reviewer |
| **B** | Evidence sufficiency | Do the retrieved passages contain enough information to answer? | **reviewer only** |
| **C** | Answer correctness | Is the proposed answer factually correct? | **reviewer only** — and unavailable, see §5 |
| **D** | Evidence support | Does the cited passage actually support the answer? | machine (span check) + **reviewer** |
| **E** | Citation integrity | Does the citation resolve to the correct source and passage? | **machine, exactly** |
| **F** | Answerability | Can the question be answered from this corpus at all? | **reviewer only** |

### What each measurement is NOT

These negations are the substance of the methodology. Each one corresponds to a
specific error this project has already made or nearly made.

**A citation resolving to a valid source is NOT proof that the answer is
supported.** Property E is machine-checkable and property D is not. A system can
score 100% on E while every answer is unsupported, because E only verifies that
a passage exists at the quoted offset with the quoted hash. E is necessary and
nowhere near sufficient.

**Vocabulary overlap is NOT proof of semantic relevance.** This is M11's
headline finding. `v2-n12` (a question about *banks*) shares its single content
term verbatim with the corpus and is unanswerable; `v2-s03` (sodium and membrane
voltage) shares only 43% of its terms with the best passage in the corpus and
*is* answerable. A lexical score cannot distinguish these, so no M12 metric may
be labelled "semantic relevance" when it is computed from term overlap.

**Failure of lexical coverage is NOT proof that the corpus cannot answer a
question.** Property F is a judgement about the corpus, not about the engine.
The engine abstaining is evidence *about the engine*; it is not evidence about
the corpus. M12 records these as separate fields and never infers one from the
other.

---

## 2. Property A — Retrieval relevance

### Definition

A passage is **relevant** to a question if a careful reader, having asked the
question, would find it useful in constructing an answer. Relevance is graded
0–3 on the rubric in `docs/m9/PRIME_RELEVANCE_RUBRIC.md`, unchanged:

| Grade | Meaning |
|---|---|
| 3 | answers it — a reader could stop here |
| 2 | supports it — a load-bearing part |
| 1 | same subject — shares the topic, does not advance the answer |
| 0 | irrelevant — vocabulary overlap only |

### Why the rubric is reused rather than rewritten

The rubric was written in M9 and has not been independently applied. Rewriting
it for M12 would reset the clock on that debt and produce a document that looks
authoritative while having exactly the same status. Reuse means M12's reviewer
can also assess the M9 labels as a by-product.

### Computation

- **Recall@K** — fraction of questions with at least one passage graded ≥2 in
  the top K. Denominator: questions with ≥1 relevance judgement. K ∈ {1,3,5,10}.
- **MRR** — reciprocal rank of the first passage graded ≥2, averaged over the
  same denominator.
- **nDCG@K** — graded gain, using grade as the relevance label directly.

**Critical denominator note.** Only 28 of 41 v2 queries carry any relevance
judgement, and those judgements are at **document** level (`doc_id`), while the
engine returns **chunks**. Computing chunk-level recall against document-level
labels silently converts "the right document appeared" into "a relevant passage
appeared", inflating recall. M12 therefore reports recall at both levels and
labels which is which. Where a document-level label is mapped onto a chunk, the
result is reported as `recall@K (doc-level labels)` and never as passage recall.

### What A does not measure

It does not measure whether the answer is *in* those passages (that is B), nor
whether the corpus is *capable* of answering (that is F).

---

## 3. Property B — Evidence sufficiency

### Definition

The retrieved set is **sufficient** for a question if the passages, taken
together, contain the information needed to produce a correct answer.

New in M12, because M10 and M11 both measured relevance and then spoke as though
they had measured sufficiency.

### Why only a reviewer can judge it

Sufficiency is a claim about *information content relative to a question*, and
the engine has no model (generation is unavailable — §5). Any machine proxy
would be lexical coverage, which M11 falsified: coverage ≥0.80 exists on 10 of
28 answerable questions, so a coverage-based sufficiency score would report that
64% of answerable questions are unsupported — a statement about the *gate*, not
about the *evidence*.

### Computation

Reviewer-assigned, per question:

| Value | Meaning |
|---|---|
| `sufficient_direct` | one passage alone suffices |
| `sufficient_synthesis` | ≥2 passages jointly suffice, none alone |
| `partial` | some needed information present, some absent |
| `insufficient` | nothing needed is present |

Machine proxy (reported **separately and labelled a proxy**): for each question,
whether any retrieved passage scored ≥2 under the author rubric. This is
reported as `proxy_support_rate` and is explicitly not a sufficiency measure.

---

## 4. Property D — Evidence support and E — Citation integrity

These are adjacent and must not be confused.

### E — Citation integrity (machine, exact)

Every `Citation` carries `chunk_id`, `char_start`, `char_end`, `text_sha256`,
`quote_sha256`, `doc_id`, `path`, `licence`. M12 verifies, for every citation:

1. `chunk_id` resolves to a chunk in the index;
2. `[char_start, char_end)` is within the document's bounds;
3. `text_sha256` equals the SHA-256 of the cited text;
4. `quote_sha256` equals the SHA-256 of the quote actually rendered;
5. the cited spans fall inside the chunk's own char range;
6. `doc_id` matches the chunk's document.

This is fully deterministic and admits no judgement. A citation either resolves
or it does not.

**E is measured at 100% and this is not a success claim.** It is the easiest
property in the set. Any system that slices text from an index it built will
pass E. Reporting "citation integrity: 100%" as an achievement would be
misleading, so M12 reports E alongside D and states the pairing explicitly.

### D — Evidence support (reviewer, plus a span proxy)

**Definition:** the cited passage actually contains the claim being made.

Because generation is unavailable (§5), there is no *proposed answer* to check
support against. What M12 can measure is the weaker, still-useful property:

> Does the citation point at a passage that contains the fact the question asks
> for?

Three-valued, per citation:

| Value | Meaning |
|---|---|
| `supported` | passage states the asked-for fact |
| `partial` | passage states part of it |
| `unsupported` | passage does not state it |

Machine proxy (labelled as such): does the citation's text contain a
numeral/entity from the question when the question contains one? This catches
the specific failure where a citation is numerically unrelated to the question.

---

## 5. Property C — Answer correctness: UNAVAILABLE, and why that is reported as a finding

The knowledge system contains a generation layer with a hard gate
(`AbstentionViolation`, `assert_admissible`), but **no model is present in this
environment**. Generation returns `UNAVAILABLE`.

Therefore:

- **No answer was generated. No answer was evaluated. No correctness metric is
  reported.**
- Any report claiming answer correctness for this system at this commit would be
  fabricated.
- M12 measures the *preconditions* for correctness — relevant retrieval (A),
  sufficient evidence (B), supported citations (D) — and states that these are
  prerequisites, not correctness itself.

This is not a gap in M12's execution. It is the true state of the system, and
reporting it as a limitation rather than an omission is the point.

**What would change this:** a local model capable of generating an extractive or
abstractive answer under the existing gate. That is a future-milestone proposal
(§9), not an M12 deliverable.

---

## 6. Property F — Answerability

### Definition

A question is **answerable** if the corpus contains enough information to
answer it. This is a property of *(question, corpus)*, not of the engine.

### The five-way classification (Phase 3)

| Code | Class | Test |
|---|---|---|
| `A1` | directly answerable from one passage | one chunk states the asked-for fact |
| `A2` | answerable by synthesis of multiple passages | no single chunk suffices; ≥2 jointly do |
| `A3` | partially answerable | some of what is asked is present, some is not |
| `A4` | not answerable from the corpus | nothing relevant exists |
| `A5` | ambiguous / insufficiently specified | the question admits multiple readings |

### The separation that matters

`A4` (corpus cannot answer) and "engine abstained" are **different fields**,
recorded independently, and never derived from each other. M10 collapsed them
and that collapse is the origin of the 18 false abstentions being described as a
threshold problem.

### Machine-side evidence for F, and its limits

M11 established a **ceiling** measure: the maximum fraction of a question's
content terms found in *any* single chunk. M12 keeps this as
`lexical_ceiling`, and states its limitation precisely:

- `lexical_ceiling ≥ 0.80` means lexical evidence exists. It does **not** mean
  the question is answerable, because overlap ≠ semantic relevance.
- `lexical_ceiling < 0.80` does **not** mean the corpus cannot answer, because a
  question can be answered from passages that share few of its words (M11's
  `v2-s03`).

So `lexical_ceiling` is reported as a **descriptive statistic about this corpus
and this tokenizer**, never as an answerability classifier. F itself is a
reviewer judgement.

---

## 7. Independence — what is and is not claimed

Three distinct things are called "independence" in evaluation writing, and
conflating them is how author-built benchmarks acquire the appearance of
validity.

| Kind | What it means | M12 status |
|---|---|---|
| **Machine-tested blindness** | a script can prove the package leaks no labels | **ACHIEVED**, tested deterministically |
| **Human-confirmed blindness** | a person inspected the package and found no leak | **NOT VERIFIED** [^1] |
| **Reviewer independence** | reviewers do not report to the system's author | **NOT VERIFIED** |
| **Benchmark-creation independence** | the questions were written by someone who did not build the system | **NOT ACHIEVED** — I wrote them |

[^1]: I inspected the package myself. That is *author* confirmation, not human
confirmation by an independent party, and M12 does not record it as the latter.

**The central claim of M12 is therefore:** the package is *mechanically* blind
and *structurally* ready for independent review, and it has **not** been
independently reviewed. `INDEPENDENT_REVIEW_STATUS: NOT VERIFIED`.

A package does not become validated because a script hid some metadata. Hiding
labels is necessary for an independent review to mean anything; it is not a
substitute for having one.

### What the benchmark's non-independence does and does not invalidate

It does **not** invalidate: property E (mechanical), the ceiling statistic
(arithmetic over a fixed corpus), or the failure taxonomy (derived from
disagreements with labels, which is a real observation about real cases).

It **does** invalidate: any claim that the system's accuracy has been confirmed
by a party other than its author. Every relevance label, every answerability
label and every question in the benchmark is author-produced. M11 found 4 of 49
M10 labels wrong on re-inspection; that correction rate should be assumed to
apply here too.

---

## 8. Statistical treatment

Sample sizes are small and M12 does not pretend otherwise:

- 41 questions (28 positives, 13 negatives), 451 documents, 10,336 chunks.
- One leak among 13 negatives = 7.7 percentage points. Differences below ~15pp
  on these denominators are not interpretable.

**Rule:** every rate is reported with its denominator (`12/13`, not `0.92`).
Where a proportion is reported, M12 gives a Wilson 95% interval, because normal
approximation is inappropriate at these sizes.

**Rule:** no metric is compared across benchmarks with different composition.
M8/M9/M10/M11 results are preserved but are **not** placed in the same table as
M12 results without a composition note.

**Rule:** no combined score. There is no "overall accuracy" in M12. There are
six properties, each with its own denominator, and a reader who wants one number
will have to choose which property they care about.

---

## 9. Constraints observed

Per the milestone's engineering requirements, and verified in §11:

- Production engine **not modified**. Engine file hashes are frozen in
  `benchmarks/m12/frozen_baseline_manifest.json` and asserted by a test.
- Corpus **not changed** — fingerprint asserted.
- No training, no new model, no GPU, no cloud, no external AI API, no
  third-party weights, no purchased data.
- All M12 tooling lives in `tools/m12_*` and `benchmarks/m12/`; evaluation
  modules are additive (`skyla/knowledge/eval/m12_*.py`) and change no
  production behaviour.
- Historical M9/M10/M11 artifacts unmodified, digests asserted by test.

---

## 10. Deliverables map

| Phase | Deliverable | Path |
|---|---|---|
| 1 | Methodology | `docs/m12/M12_METHODOLOGY.md` |
| 2 | Blind review instructions | `docs/m12/M12_BLIND_REVIEW_INSTRUCTIONS.md` |
| 2 | Blinded package | `benchmarks/m12/review_package/` |
| 3 | Reviewer response schema | `benchmarks/m12/reviewer_response_schema.json` |
| 4 | Blindness audit | `docs/m12/M12_BLINDNESS_AUDIT.md` |
| 5 | Frozen baseline manifest | `benchmarks/m12/frozen_baseline_manifest.json` |
| 5 | Baseline evaluation | `docs/m12/M12_BASELINE_EVALUATION.md` |
| 5 | Retrieval relevance eval | `benchmarks/m12/retrieval_relevance.json` |
| 5 | Evidence support eval | `benchmarks/m12/evidence_support.json` |
| 5 | Citation verification | `benchmarks/m12/citation_verification.json` |
| 6 | Failure analysis | `docs/m12/M12_FAILURE_ANALYSIS.md` |
| 7 | Reviewer agreement | `docs/m12/M12_REVIEWER_AGREEMENT.md` |
| 7 | Independent results | **NOT VERIFIED** — `benchmarks/m12/reviewer_responses/` empty |
| 11 | Reproducibility manifest | `benchmarks/m12/reproducibility_manifest.json` |
| 11 | Checksums | `benchmarks/m12/SHA256SUMS.txt` |
| 11 | Final report | `docs/m12/M12_FINAL_REPORT.md` |

---

## 11. Verification obligations

Every claim in the M12 reports must be traceable to one of:

1. a **deterministic test** (`tests/knowledge/test_m12_*.py`),
2. a **reproducible artifact** under `benchmarks/m12/`, regenerable from a
   documented command with a fixed seed, or
3. an explicitly-labelled **reviewer judgement** that has not been obtained
   (`NOT VERIFIED`).

A number with none of these is not reported.

---

## 12. Known limitations, stated up front

1. **No independent reviewer.** Everything is author-evaluated.
2. **No answer generation**, so no correctness metric exists.
3. **Document-level relevance labels** for 28 of 41 questions; chunk-level
   recall must be reported as derived, not measured.
4. **13 negatives is a small denominator**; one leak is 7.7pp.
5. **The corpus is topic-segmented**, which caps what any lexical measure can
   discriminate (M11 §4.3).
6. **Vocabulary mismatch is unfixed** — M11 refuted six candidate repairs and
   M12 is a measurement milestone, not a repair milestone.
7. **Tokenization for non-segmented scripts (Thai) is broken** and M11 exposed
   it; M12 does not fix it, and multilingual results should be read with that
   in mind.
8. **Benchmark authorship is not independent** of the system's authorship.

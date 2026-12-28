# PRIME CITATION QUALITY REPORT

**Milestone 9 · `retrieval-bench-v2` · as-shipped engine**

## Headline

| Layer | Result |
|---|---|
| **Mechanical source-reference integrity** | **PASS** — 345/345 citations verified, 0 failures |
| **Provenance completeness** | **PASS** — every citation carries fingerprint, version, span, hash, URL, licence |
| **Does the quotation answer the question?** | **FAIL** — see §3 |
| **Does the passage support the claim?** | **MIXED**, and there is no claim to check |
| **Conflicting evidence exposed?** | **YES**, mechanically, with no review |
| **Summaries adding unsupported facts?** | **N/A** — no summaries are generated |

The headline is that **the citations are mechanically impeccable and
substantively unhelpful in the one case that matters most.** A user cannot tell
the difference from the output, because the format is identical.

---

## 1. Mechanical verification — retained from M8

Every returned citation was re-verified against the corpus:

- `doc_id` resolves to an indexed document
- `chunk_id` resolves to an indexed chunk
- `text_sha256` matches the chunk text in the corpus
- `char_start` / `char_end` and `byte_start` / `byte_end` are within bounds
- `dataset_fingerprint` and `dataset_version` match the loaded corpus
- `url` and `licence` present and non-empty

**Across all 41 v2 queries and four scorers: 345 citations checked, 0 failed.**

This is the same result M8 reported (accuracy 1.0), independently re-derived here
on a different and larger query set. The citation layer has never been the
problem, and it is not the problem now.

## 2. Provenance — verified

Sampled a 12-citation response and checked each field:

```
citations=12  missing_provenance=0  duplicate_chunk_ids=0
```

Every citation carries: `dataset_version`, `dataset_fingerprint` (64-hex),
`source_id`, `path`, `url` (pinned to a commit SHA), `licence` with
`licence_id`/`attribution_required`/`verified`, `char`/`byte` spans,
`text_sha256`, `quote_sha256`, `score`, `rank`, `explanation` with per-term
scores. **Provenance is complete enough to re-derive any citation byte-for-byte
from the source repository.**

## 3. Does the quotation answer the question?

This is the layer M8 did not assess, and it fails.

`engine.ask()` returns `mode='evidence_context'` with a `GroundedAnswer` whose
body is the retrieved passages verbatim, under a header:

> *Retrieved passages (verbatim from approved sources):*

There is no generated prose, so no claim is asserted and no citation is attached
to a claim. **The citations are the answer.** That design makes citation
*fabrication* structurally impossible — there is nothing to fabricate — but it
moves the entire risk onto selection: **if the retrieved passages do not answer
the question, the response is a confidently formatted non-answer.**

Measured on the 10 false-answer cases from the abstention evaluation:

| Query | Top citation | Answers the question? |
|---|---|---|
| `who won the 2018 world cup` | `active_inference.md` — "The blanket itself is the union b = s ∪ a…" | **No.** Free-energy principle. |
| `who won the 2018 world cup` | `microbial_ecology.md` — "**UniFrac distance**: Incorporates phylogenetic information…" | **No.** Microbial phylogenetics. |
| `how do I reverse a linked list in place` | `antimicrobial_resistance…` | **No.** |
| `how do I reverse a linked list in place` | `prime_numbers.py` — sieve of Eratosthenes | **No.** Matched "list". |
| `bank` | `dna_replication_and_cell_cycle.md` | **No.** Matched "bank" in prose. |
| `bank` | `active_inference.md` | **No.** |
| `what is the Persian word for entertainment` | `bacterial…` hydrocarbon architecture | **No.** Then `dutch/emotion.yml`. |
| `how do I reverse a linked list` | `prime_numbers.py`, `primelib.py` | **No.** |

**Every quoted passage is a real, faithfully attributed, byte-verified excerpt
from an approved source, and none of them answers the question.** The citation
layer reports this perfectly. It has no way to flag it.

### Contrast: where retrieval works, the quotations are excellent

| Query | Top citation | Answers? |
|---|---|---|
| `why do enzymes lower activation energy` | `enzymes_and_kinetics.md` — "…lower activation energy without changing the thermodynamics of a reaction" | **Yes.** |
| | same document — "Enzymes do not alter this difference… they provide an alternative kinetic pathway with a lower activation free-energy barrier" | **Yes — grade 3.** |
| `why does an angle in a half circle come out right` | `heath/III/37.md` — "therefore the angle DBF is also right. And FB produced is a diameter…" | **Yes**, the right proposition, though not III.31 verbatim. |

The system's failure is **not** in citation construction. It is in **retrieval
selection**, and it is total: when retrieval picks wrong, the citation machinery
makes the wrong answer look maximally trustworthy.

## 4. Completeness

Not assessed. Judging whether the retrieved set is *complete* requires knowing
what the full answer needs, which is a domain judgement. The one measurable proxy
— source diversity — is poor:

```
unique_sources averaged 1.34 across 41 queries
duplicate passages suppressed: 71 total
```

For a `multi_document` question, 1.34 distinct sources means the evidence is
almost always drawn from a single document. **Multi-document synthesis is not
happening**, whether or not the corpus supports it.

## 5. Source trustworthiness

Recorded per citation and **verified**: `licence.verified = true`,
`confidence = 1.0`, `requires_review = false`, `commercial_use = true`,
`attribution_required = true`, with the licence ID and URL. For the biology
textbook: `CC-BY-4.0`. For the Euclid text: public domain (Heath 1908).

Trustworthiness **of the content** is a different question and is
**NOT ASSESSED** — see `PRIME_HUMAN_REVIEW_STATUS.md`. A verified CC-BY-4.0
licence says the text may be used, not that it is correct.

## 6. Conflicting evidence

The engine detects possible conflicts mechanically and **preserves both sides
without choosing**. Observed in the enzyme query:

```
NOTE: 1 possible disagreement(s) between sources were detected.
Both sides are preserved below and neither is preferred.
```

with:

```
signals: ["asymmetric_negation"]
shared_term_fraction: 0.368
verdict: "possible disagreement, unreviewed"
resolution: "both passages are preserved; no automatic choice is made between them"
```

The behaviour is right in principle — no silent resolution, both passages
retained, verdict explicitly marked **unreviewed**. But the detector fires on
`asymmetric_negation` between a *Learning Objectives* bullet and a *chapter
roadmap table*, which is **not a disagreement**. On this evidence the signal is a
false positive, and `unreviewed` is doing real work: **nothing in M9 has ever
confirmed that a detected conflict is a real conflict.**

## 7. Summaries adding unsupported facts

**Not applicable, and this is the strongest safety property in the system.**
`notes` says `'no model was used; the answer is the retrieved evidence'` and
`generation` is empty on every response. There is no summarisation step, so there
is no pathway for a summary to introduce an unsupported fact.

This is also why the milestone's instruction **"do not claim knowledge-grounded
generation"** is satisfied trivially: there is no generation. `engine.capability()`
reports:

```
mode = model
status = UNAVAILABLE
detail = no deployable SKYLA checkpoint exists in this workspace.
         The model registry records withdrawn checkpoints…
```

## 8. Separation of the two questions

The milestone requires citation integrity and factual correctness be assessed
separately. They are separated here, and they point in opposite directions:

| | Citation integrity | Factual correctness |
|---|---|---|
| Method | mechanical, reproducible | requires domain expertise |
| Result | **345/345 PASS** | **NOT ASSESSED** |
| Confidence | high | none |

**A high citation-integrity score must not be read as evidence of factual
correctness.** In this system it is close to the opposite: integrity is
guaranteed by construction (verbatim quoting, byte hashes), while correctness
depends entirely on retrieval choosing the right passage — and retrieval chose
wrong on 10 of 13 unanswerable questions and on `language` (R@5 0.000) and
`programming` (no graded cases).

## 9. Verdict

| Claim | Status |
|---|---|
| Citations are mechanically verifiable | **TRUE.** 345/345. |
| Every citation is traceable to a pinned source | **TRUE.** |
| Citations are attached to the claims they support | **TRUE by construction** — the citation *is* the answer. |
| The quoted evidence answers the question | **FALSE for 10/13 negatives and for the `language` domain.** |
| The citation layer would reveal a bad answer | **FALSE.** A wrong answer carries the same provenance, hashes and licence as a right one. |
| Conflicting evidence is exposed | **TRUE mechanically; no conflict has been confirmed real.** |
| Summaries introduce unsupported facts | **N/A — no generation.** |

**Citation and evidence integrity (mechanical): VERIFIED.**
**Evidence adequacy (does it answer the question): FAILED.**
**Factual correctness: NOT ASSESSED.**

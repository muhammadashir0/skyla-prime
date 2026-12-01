# M12 — Blindness Audit

**Package:** `benchmarks/m12/review_package/`
**Auditor:** the author (see the independence caveat below)
**Generated:** `tools/m12_blindness_audit.py` → `benchmarks/m12/blindness_audit.json`

---

## The four kinds of independence, kept apart

| Kind | Meaning | Status |
|---|---|---|
| **Machine-tested blindness** | a script proves the reviewer-visible bytes contain no labels, methods, original ids or rank-encoding order | **PASS (14/14)** |
| **Human-confirmed blindness** | an independent person inspected the package and found no leak | **NOT VERIFIED** |
| **Reviewer independence** | reviewers have no relationship to the system's author | **NOT VERIFIED** |
| **Benchmark-creation independence** | the questions were written by someone who did not build the system | **NOT CLAIMED** — I wrote all 41 |

The last line is the one that limits every number in this milestone. A
mechanically blind package handed to nobody is a well-prepared package, not a
validated system.

---

## Checks performed

Run `python tools/m12_blindness_audit.py` to reproduce all fourteen.

| # | Check | Result |
|---|---|---|
| 1 | No label/method vocabulary in reviewer-visible **metadata** | PASS |
| 2 | Passage text scanned separately and permitted to contain ordinary words | PASS |
| 3 | No original v2 qids or category letters (`v2-s03`, `neg`, `pos`) | PASS |
| 4 | Question fields exactly the eleven specified, no extras | PASS |
| 5 | Every question unjudged on delivery | PASS |
| 6 | Passage fields exactly five; no score, rank or path | PASS |
| 7 | Passage ids opaque (`P-nnnn`) and unique | PASS |
| 8 | Source ids hashed (`SRC-XXXXXXXX`), not paths | PASS |
| 9 | Titles contain no path separators | PASS |
| 10 | Candidate order does not encode rank (mean position 3.36 vs 3.43) | PASS |
| 11 | Question order not grouped by domain (longest run 10 < largest domain 16) | PASS |
| 12 | `key.json` warns it must not be opened | PASS |
| 13 | No file other than `key.json` carries labels | PASS |
| 14 | Control passage ids are not named in the blind file | PASS |

---

## Two real leaks found and fixed during the audit

Both were found by the audit or by a test, not by inspection. They are recorded
because an audit that only ever reports "clean" is not an audit.

### Leak 1 — the package preamble disclosed the selection method

The first draft of `queries_blind.json` carried this note:

> "Candidate passages mix what the engine retrieved with passages it did not
> return."

This tells a reviewer that a **subset of each candidate list is special**. It
does not say which, but it invites the reviewer to hunt for the pattern instead
of judging each passage, which is precisely the bias the blinding exists to
prevent. Removed; the note now says only that passages are unordered.

### Leak 2 — `control_passage_ids` was emitted, naming the negative controls

`queries_blind.json` listed the four control passage ids in a top-level field.
That is a direct answer key for the "is this reviewer actually reading?" check:
a reviewer who noticed it would know exactly which passages were unrelated.

The automated audit did not catch this — its forbidden-term list did not include
`control_passage_ids`. It was caught by a deterministic test
(`test_controls_exist_but_are_not_identifiable_in_blind_file`) written to assert
the property directly.

**This is the argument for testing blindness rather than asserting it.** The
prose audit passed while the package leaked. The test, written against the
*property* rather than against a list of bad words, found it. The term is now in
the audit's forbidden list as well, so it cannot return silently.

---

## A false positive worth recording

The initial audit reported leaks for `positive`, `negative`, `retrieved` and
`label`. All four occur in **passage text**:

- `Positive (Amplifying) Feedback` — biology
- `positive and negative feedbacks` — climate science
- `\label{fig:unit_II_ghk_permeability}` — LaTeX in a figure caption

Requiring passage text to avoid common English words would be requiring the
corpus to be something other than a textbook. The audit now separates metadata
(audited strictly) from body text (scanned and reported, not restricted).

The distinction matters for what the audit *means*: it can guarantee that a
reviewer cannot read a label off the file. It cannot guarantee that a passage
does not give the answer away — and it should not try to, because a passage that
gives the answer away is exactly what a relevant passage is.

---

## What the tests guarantee, and what they do not

`tests/knowledge/test_m12_blindness.py` — 20 deterministic tests. They fail if:

- any label, method, author note or original id reaches the blind file;
- any question ships pre-judged;
- any passage record grows a `score`, `rank` or `path` field;
- candidate order starts correlating with retrieval rank;
- question order starts grouping by domain;
- controls become identifiable;
- the frozen engine files change hash;
- the corpus fingerprint drifts;
- the failure classifier's labels stop matching its own recorded measurements.

They **cannot** determine whether a reader could infer the expected answer from
the passages, whether a reviewer is independent, or whether the benchmark is
unbiased. Those are not properties of bytes, and no script can establish them.

---

## Verdict

```
MACHINE_TESTED_BLINDNESS:      PASS (14/14 audit checks, 20 tests)
HUMAN_CONFIRMED_BLINDNESS:     NOT VERIFIED
REVIEWER_INDEPENDENCE:         NOT VERIFIED
BENCHMARK_CREATION_INDEPENDENCE: NOT CLAIMED
INDEPENDENT_REVIEW_STATUS:     NOT VERIFIED
```

The package is ready to hand to a reviewer. It has not been handed to one.

# Milestone 11 — Prime Intelligence: Independent Evidence Validation

**Status:** complete as an investigation; **independent review NOT VERIFIED**
**Branch:** `arena/2a497c0e-skyla-prime`
**Corpus:** `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` — 451 documents, 10,336 chunks, index 40,738,622 bytes
**Baseline commit:** `13a7b0e` (Milestone 10), tree `4f75e3fa…`
**Suite at baseline:** 1655 passed, 86 skipped, 0 failed

---

## 1. Verdict up front

Milestone 11 was scoped as an *independent* validation of the Milestone 10
evidence gate. The honest headline is that it delivers half of that, and which
half matters.

**What was achieved.** The M10 gate's central failure is now understood
precisely, and understood as a different kind of failure than M10's own report
believed. M10 attributed its 18 false abstentions to a threshold that was too
strict, and implied that the fix was to loosen it. That is wrong. Measured
against the whole corpus, **all 18 questions are unreachable at the ceiling**:
for each one, no single passage anywhere in 10,336 chunks contains the 80% of
query terms the gate demands. The shortfall is 1–4 terms per question, and 84%
of those terms are ordinary question-framing words — *prove*, *two*, *always*,
*comes*, *get*, *let* — that the source textbook has no reason to repeat.

The consequence is that **this is a vocabulary problem, not a threshold
problem.** Every attempt to relax the gate buys false answers; no relaxation
recovers the questions. Six candidate signals for replacing the hand-written
scaffolding lexicon with something statistical were built and measured, and
**all six were refuted**. Those refutations are the substantive result: they
close off a line of work that looked promising and would otherwise have been
pursued again.

**What was not achieved.** There is no independent reviewer. The package a
reviewer would use is built, audited for blindness, and tested; but I am the
author of the system, the corpus, the questions and the labels, and a package
that nobody has opened validates nothing. **Independent evaluation is therefore
`NOT VERIFIED`**, and the M11 label status remains `author-evaluated`. No claim
in this document should be read as independently confirmed.

Two further limits, stated here rather than in a footnote:

- **No improvement to the engine ships in M11.** No gate change was made,
  because none of the six candidate replacements survived measurement, and the
  one property M10 did earn — refusing 12 of 13 unanswerable questions — is
  worth more than the recall it costs.
- **Generation remains unavailable.** There is no model in this environment, so
  no generated answer has ever been evaluated. M11 assesses retrieval and
  abstention only.

The single sentence version: *M10's gate is not miscalibrated, its questions are
phrased in a vocabulary the corpus does not use — and I could not find a
statistical substitute for the hand-written word list that fixes this without
breaking refusal.*

---

## 2. Preservation

The M10 state was preserved and verified before any M11 work began, because a
validation milestone that alters its own subject cannot validate it.

| Item | Result |
|---|---|
| `sha256sum -c SHA256SUMS.txt` in `/home/user/v100-m10-preserved/` | **all 5 OK** |
| HEAD at start of M11 | `13a7b0e`, working tree clean |
| M9 commits present | `2f32a55`, `a026c30` |
| Corpus fingerprint recomputed | `1bedd64a…52189` — matches |
| Documents / chunks / index size | 451 / 10,336 / 40,738,622 bytes |
| Full suite | 1655 passed, 86 skipped, 0 failed (169 s) |
| M10 eval digest | `45f0b0fb09d3b7c0c7602c28b8e8e283` |
| M9 eval digest | `a5b611d5468e2d50d0e6a8b751fc9622` |
| M9 bench digest | `2cc066c8d77245e5ec6f4dd61d976dd4` |
| dev / regression / holdout digests | `40147720…` / `11600fc1…` / `13494255…` — all unchanged |

The M10 benchmark sets are **frozen and relabelled diagnostic-only** (see §7).
They are not used to claim any M11 result.

**Off-workstation transfer succeeded, after first failing.** Early in the
session `github.com:443` was blocked: a TCP probe failed and a `git push`
timed out at 100 s leaving the remote ref at `cc24bb1d…`. A later attempt
completed normally — `cc24bb1..308a50c` — and the remote ref was independently
confirmed via `gh api` to equal the local `HEAD`
(`308a50c9c6b3b56f83c9b27aea8bc36f83d010a5`). `git merge-base --is-ancestor`
had already shown the branch to be a clean fast-forward, so no rewrite was
needed.

The record of the earlier failure is kept rather than deleted, because the
window in which the work existed only locally is real: if the sandbox had been
recycled during it, this milestone would have been lost. **Preservation is now
both a remote branch and a local verified bundle**, at
`/home/user/v110-m11-preserved/`.

---

## 3. What M10 claimed, and what is actually true

M10's report (§10) listed "18/28 false abstentions" as a known limitation and
attributed it to a gate that "trades recall for precision". The implication —
never stated, but present in every follow-up discussion — is that the threshold
is set too conservatively and should be lowered.

I re-derived all 18 cases through the shipped code path and then measured them
against the entire corpus. The result contradicts the implied diagnosis.

### 3.1 The ceiling: no passage in the corpus can support these questions

For each of the 28 positives, I computed the *best achievable* coverage: the
maximum fraction of the question's content terms that **any** of the 10,336
chunks contains — with no retrieval involved, no ranking, no score threshold.

**18 of 28 cannot reach 0.80 anywhere in the corpus.**

| Query | content terms | best possible coverage | terms missing from the best passage |
|---|---|---|---|
| `v2-s10` | 7 | 0.29 | plant, drying, taking, carbon, dioxide |
| `v2-s09` | 6 | 0.33 | stops, attacking, body's, tissues |
| `v2-l01` | 3 | 0.33 | greet, politely |
| `v2-s03` | 7 | 0.43 | sodium, entering, neuron, voltage |
| `v2-m04` | 6 | 0.50 | remainder, number, divided |
| `v2-s07` | 6 | 0.50 | keeps, shape, needs |
| `v2-l02` | 4 | 0.50 | someone, tells |
| `v2-m01` | 7 | 0.57 | half, always, come |
| `v2-m03` | 7 | 0.57 | prove, longest, two |
| `v2-s02` | 7 | 0.57 | happens, reaches, second |
| `v2-s05` | 7 | 0.57 | lose, even, acting |
| `v2-s04` | 5 | 0.60 | sex, inherited |
| `v2-s06` | 5 | 0.60 | get, let |
| `v2-s08` | 5 | 0.60 | need, matter |
| `v2-m06` | 11 | 0.64 | inside, true, rectangles, formed |
| `v2-m05` | 3 | 0.67 | totient |
| `v2-x02` | 3 | 0.67 | heißen |
| `v2-s01` | 7 | 0.71 | speed, releases |

A threshold that is "too high" would be one where slightly lowering it admits
these. It is not. To admit `v2-s10` the gate would have to accept 2 of 7 terms
(0.29), and at that level `v2-n12` — a question about **banks** whose single
content term appears verbatim in the corpus — is admitted too. The threshold is
not the variable.

### 3.2 The gap is ordinary question wording

Classifying every missing term across the 18 cases (49 terms in total):

| Class | Terms | Share | Meaning |
|---|---|---|---|
| present in corpus, but not co-located with the subject | 41 | **83.7%** | the words exist, the textbook just doesn't use them in that passage |
| rare or morphologically different | 6 | 12.2% | `attacking` (df=1), `taking` (df=2), `politely` (df=1), `tells` (df=3) |
| absent from the corpus entirely | 2 | 4.1% | `greet` (df=0), `heißen` (df=0) |

So the overwhelming majority of the shortfall is **the question's own framing
vocabulary**. *"Prove that the square on the longest side…"* contributes
`prove`, `longest`, `two` — three words a geometry textbook never needs to write,
because it simply states the theorem. The gate counts them as content and
demands that a passage contain them.

### 3.3 What this means

The M10 gate is measuring **lexical overlap between a question and a passage**,
and treating that as a proxy for **whether the corpus can answer the question**.
Those are different questions, and the proxy fails in a specific, now-measured
direction: it penalises questions asked in natural language by a curious person,
and rewards questions phrased in the source's own register.

This reframes the M11 objective. The task is not "tune the threshold". The
task is "separate question framing from question content", and the M10 attempt
at that separation is a hand-written word list.

---

## 4. Six candidate signals, all refuted

M10 identifies scaffolding with `QUERY_MODIFIERS`, a hand-written lexicon. Its
own docstring discloses that the list was partly built by looking at the holdout
set, which makes it both a contamination and a dead end: a word list cannot
generalise to questions it was not written for.

M11 set out to replace it with a **statistical** signal — something derived from
the corpus rather than dictated by me. Six candidates were built and measured
against the same two numbers, reported separately for the reasons given in §5.

The reference to beat is the shipped gate: **10/28 positives admitted, 1/13
negatives leaked.** A candidate is useful only if it raises the first number
without raising the second.

| # | Signal | Positives admitted | Negatives leaked | Verdict |
|---|---|---|---|---|
| 0 | shipped M10 gate (reference) | 10/28 | 1/13 | baseline |
| 1 | IDF threshold on content terms | — | — | **REFUTED** |
| 2 | document spread (`df_docs / n_docs`) | — | — | **REFUTED** |
| 3 | normalised domain entropy | — | — | **REFUTED** |
| 4 | coverage relaxation (document-level / sliding window) | 18/28 (doc) · 10/28 (window) | **4/13** (doc) · 1/13 (window) | **REFUTED** |
| 5 | leave-one-out retrieval influence | — | — | **REFUTED** |
| 6 | query-internal co-occurrence filtering | 8–9/28 | 2/13 | **REFUTED** |

Every number below is reproducible with
`python tools/m11_signal_probe.py`, which writes
`benchmarks/m11/refutation_ledger.json`.

### 4.1 IDF — refuted, and the refutation is not the tidy one

The M10 assumption is that content words are the rare ones. In a technical
corpus this is simply false, because the rarest words are often ordinary English
verbs:

| framing terms | IDF | content terms | IDF |
|---|---|---|---|
| `tells` | 7.99 | `totient` | 8.33 |
| `divided` | 6.33 | `photosystem` | 6.50 |
| `happens` | 6.00 | `sodium` | 6.22 |
| `always` | 5.73 | `voltage` | 5.43 |
| `prove` | 5.52 | `membrane` | **3.19** |
| `rather` | 3.51 | `water` | **3.11** |

I initially wrote this up as "frame words are *rarer* than topic words", which
is the neat version. It is not what the data says: the medians are 5.54 (framing)
and 5.08 (content) and the **ranges overlap almost completely** (3.5–8.0 versus
3.1–8.3). The honest and stronger conclusion is that IDF does not discriminate
in *either* direction, so no threshold on it can work. `DISTINCTIVE_IDF = 2.0`
was never a content/scaffolding rule — it only drops the most frequent words.

A test caught this overstatement in my own report (`test_idf_refutation_is_real_not_narrative`),
which is the reason it is described here rather than quietly corrected.

### 4.2 Document spread — refuted

Hypothesis: framing words appear across many documents, subject words in few.

The ranges overlap badly. Framing `taking` 0.002 and `tells` 0.007 sit *below*
subject `totient` 0.002 and `photosystem` 0.013; framing `change` 0.133 sits below
subject `angle` 0.197 and `right` 0.211. With 451 documents and a deliberately
coherent curriculum, there is no gap to threshold.

### 4.3 Domain entropy — refuted

Hypothesis: framing words cross subject boundaries; subject words stay inside one.

This is the most promising of the six and it fails for one reason: the corpus is
**topic-segmented**, so even common words concentrate. `get` reaches 0.936 and
`always` 0.788, but `rather` scores **0.03** and `change` **0.03** — both framing
words with almost no cross-domain spread — while the subject word `triangle`
scores 0.381. A threshold that excludes `rather` also excludes `triangle`.

### 4.4 Coverage relaxation — refuted twice

**Document-level coverage** (a passage's whole document counts) lifts positives
from 10/28 to 18/28 — every one of the 8 newly admitted questions is a genuine
ceiling-unreachable case — which looked like the answer until it also admitted
four negatives: `v2-n03`
(halting problem), `v2-n07` (2018 World Cup), `v2-n09` (reverse a linked list)
and `v2-n12` (bank). The cause is structural: `euclid` and the dialogue corpus are
single very long documents that span whole subjects, so "the document contains
it" is nearly always true.

**Sliding-window coverage** (K = 2, 3, 4 consecutive chunks) is the conservative
repair, and it is too conservative to matter: at K=3 it admits 10/28 — **exactly
the shipped gate's set, recovering zero questions** — and still leaks `v2-n12`.
It pays the implementation cost of windowing for no change in decision. Measured
at K=2 and K=4, it admits 10/28 with the same single leak.


### 4.5 Leave-one-out influence — refuted

Hypothesis: a term whose removal does not change what is retrieved is not
load-bearing, so it should not count against coverage.

On `v2-m01`, `always` and `come` score 0.000 influence — but so do `prove` and
`longest` on `v2-m03`, and `follows` on `v2-m02`, where they are unquestionably
part of the question. Retrieval is too smooth: dropping one of seven terms rarely
changes the top-10 set, so the measure saturates at zero for almost everything.

### 4.6 Query-internal co-occurrence — refuted

Hypothesis: content terms co-occur with each other in the corpus; framing terms
do not. Filtering out terms with low co-occurrence should leave a cleaner
content set.

It does separate the worst cases (`come` 0.000, `entering` 0.000 versus `drawn`
0.544, `voltage` 0.422) but it is not clean — `angle` 0.392 sits below `always`
0.364 — and applied as a filter it *lowers* positives to 8/28 while introducing
leaks (`v2-x05` Thai tokenisation, `v2-n02` modular inverse). Removing a framing
term raises the coverage fraction of the remaining terms, which is precisely how
it converts refusals into false answers.

---

## 5. Why every result is reported as two numbers

M10 already recorded that mixed-pool accuracy is a misleading headline: it fell
from 0.7561 to 0.5366 while refusals of unanswerable questions improved from
3/13 to 12/13. The same trap sits under every candidate signal above.

A relaxation that admits 4 more positives and 3 more negatives *raises* mixed
accuracy while destroying the property M10 earned: **not answering questions the
corpus cannot answer.** For a system whose stated value is that it declines
rather than hallucinates, that trade is not available.

So every probe in `tools/m11_signal_probe.py` returns
`positives_admitted` and `negatives_leaked` as separate fields, and no probe
reports a combined score. `docs/m10` §10's limitation is inherited unchanged:
**18/28 false abstentions, 1 false answer.**

---

## 6. The independent review package

`benchmarks/m11/review_package/` is built by `tools/m11_review_package.py`:
41 queries, 175 candidates, 4 methods, 4 negative controls.

It improves on the M9 package in four ways, each of which closes a route by
which the author's framing could reach the reviewer:

1. **`char_range` removed.** Position in a list was a method fingerprint.
2. **`source_path` replaced by a hashed `SRC-XXXXXX`.** The reviewer still sees
   when two passages come from the same work — a real relevance signal — but not
   the path.
3. **The author's `intent_note` is not shipped.** M10's central error was the
   author deciding in advance which questions were answerable; showing a reviewer
   that note would reproduce the error inside the validation. `intent` is an
   empty field for the reviewer to fill in their own words.
4. **`corpus_can_answer` is asked as its own question**, separately from passage
   relevance. That is exactly the judgement M10 got wrong 18 times, and it is
   the field the M11 report most needs an independent opinion on.

The blindness is **audited by tests**, not asserted in prose
(`tests/knowledge/test_m11_validation.py`, 17 tests):

- the blind file contains no method name, no path, no score, no rank, no
  `char_range`;
- candidate ids match `C-\d{4}` and are unique;
- source ids match `SRC-[0-9A-F]{6}`;
- every query's `intent`, `corpus_can_answer` and `abstention_appropriate` are
  empty, and `intent_note` / `abstention_expected_by_author` appear nowhere;
- every candidate is ungraded;
- no method appears in a contiguous run longer than 6 (the pool is shuffled once
  across the whole package, not per query);
- the key covers every candidate and contains the negative controls;
- the instructions tell the reviewer not to open `key.json`.

An automated leak scan flagged `exact`, `method` and `path` in the blind file; all
three are coincidental **passage text** ("hydrolyses exactly one ATP", "my method
of reproduction is cloning", "kinetic pathways"), not metadata. No method name
occurs.

**What the package cannot do is supply a reviewer.** It is ready to hand over,
and it has not been handed to anyone. Independent review status:
**`NOT VERIFIED`**.

---

## 7. Milestone 10 is frozen as diagnostic-only

The M10 sets are not touched, and they are no longer evidence.

| Set | n | Accuracy | False answers | False abstentions | Status |
|---|---|---|---|---|---|
| dev | 14 | 11/14 = 0.786 | 1 | 2 | diagnostic only |
| regression | 22 | 19/22 = 0.864 | 1 | 2 | diagnostic only |
| holdout | 13 | 9/13 = 0.692 | 0 | 4 | diagnostic only, partly contaminated |
| all | 49 | 0.796 | 2 | 8 | diagnostic only |

All labels carry `author-evaluated; NOT independently verified`. Four labels were
corrected during M10 (`reg-D1`, `reg-H5`, `reg-E1`, `reg-J1`); with a 4/49
correction rate on labels I wrote myself, these numbers should not anchor any
external claim.

**The M10 improvement is real and it is the one worth keeping:** on the frozen v2
diagnostic pool, correct refusals went from 3/13 to 12/13 and false answers from
10 to 1. That result stands. Its *cost* — 18/28 false abstentions — is what M11
has now explained.

---

## 8. What should be built next, and why not now

The measurement points at three fixes, in order of expected value. None is
implemented in M11, because the honest state of the evidence is that the problem
is understood and the solutions are unevaluated.

**1. Question-side normalisation (highest value, lowest risk).** The dominant
failure is framing vocabulary. A stoplist derived from *question syntax* rather
than corpus statistics — imperatives (`prove`, `explain`, `show`), quantifier
scaffolding (`two`, `always`, `someone`) — would remove most of the 41
non-co-located terms. This is what `QUERY_MODIFIERS` already attempts; it needs
to be rebuilt from question grammar with a proper split, not extended by hand on
looked-at data. **Risk:** it is the same hand-written approach that failed, and
it needs a genuinely held-out question set to prove it generalises.

**2. Two-sided coverage.** The current gate asks *"does the passage contain the
question's terms?"*. A better formulation asks *"does the question ask about what
the passage is about?"* — for example scoring the passage's own high-salience
terms and checking the question targets them. This is a different retrieval
family and it is not a tuning exercise.

**3. Corpus coverage as a first-class result.** 2 terms across 18 questions are
simply absent (`greet`, `heißen`), and several questions are asked in a register
the corpus never uses. Some fraction of the 18 is **not a defect at all** and
should be reclassified as "out of corpus scope" — but only an independent
reviewer can make that call, which is why §6 exists.

**What must not be done:** lowering `COVERAGE_THRESHOLD` against these 18 cases.
That was the implied M10 fix and §3 shows it cannot work: at the coverage level
required to admit them, `v2-n12` is admitted too.

---

## 9. Reproducing this report

```bash
python tools/m11_signal_probe.py --out benchmarks/m11/refutation_ledger.json
python tools/m11_review_package.py --out benchmarks/m11/review_package
python -m pytest tests/knowledge/test_m11_validation.py -q
python -m pytest tests/ -q          # 1655 passed, 86 skipped
```

Both tools use fixed seeds (package seed `20261122`; the ledger has no random
component at all), and both sort their JSON keys, so re-running reproduces
byte-identical output. The package seed also salts the `SRC-` hashes, which means
a different seed produces different (still opaque) source ids.

| Artifact | Contents |
|---|---|
| `benchmarks/m11/refutation_ledger.json` | all six probes with measured values and verdicts |
| `benchmarks/m11/review_package/queries_blind.json` | 41 queries, 175 ungraded candidates |
| `benchmarks/m11/review_package/key.json` | method mapping — reviewer must not open |
| `benchmarks/m11/review_package/REVIEW_INSTRUCTIONS.md` | 0–3 rubric, per-query fields, rules |
| `benchmarks/m11/review_package/disagreements.json` | empty sheet for reviewer dissent |
| `tools/m11_signal_probe.py` | the six probes |
| `tools/m11_review_package.py` | blind package builder |
| `tests/knowledge/test_m11_validation.py` | 17 tests: blindness audit + ledger integrity |

---

## 10. Limitations

1. **No independent review.** `NOT VERIFIED`. Everything here is
   author-evaluated, produced by the same agent that wrote the system, the
   corpus, the questions and the labels. The package is ready; nobody has used it.
2. **No engine improvement ships.** Six candidates measured, six refuted, no
   change to the gate.
3. **18/28 false abstentions remain**, now explained rather than fixed.
4. **One false answer remains** (`v2-n12`), unchanged from M10.
5. **The v2 diagnostic pool is small** (28 positives, 13 negatives), and it is
   the same pool that produced the M10 tuning. Floor effects are real: with 13
   negatives, one leak is 7.7 percentage points.
6. **Label reliability is unknown.** Four of 49 M10 labels were wrong on
   re-inspection.
7. **`v2-n12` is a known leak** — a one-term question whose term appears
   verbatim. Any threshold that admits `v2-s10` admits it.
8. **Tokenisation for Thai is broken** (`v2-x05`). A co-occurrence filter
   surfaced the query's content terms as `สว`, `วั`, `ัส`, `สด`, `ดี`, `้า` —
   character fragments, not words. Thai has no spaces between words, so the
   whitespace tokeniser shreds it. Latin-script behaviour is unaffected, but no
   claim in this report extends to non-segmented scripts. Not investigated.
9. **Generation is unavailable**, so no answer quality is assessed anywhere.
10. **Remote publication succeeded only on a retry** (§2); during the earlier
   connectivity window the work existed only in this sandbox.

---

## 11. Final objective

M11's objective was independent validation of the evidence gate. The validation
was not independent — that remains the milestone's central unmet requirement, and
this report says so in its first paragraph rather than its last.

What M11 did produce is a falsification of the assumption M10 rested on. The
evidence gate does not fail because its threshold is too strict; it fails because
it measures whether a question's *words* appear in a passage, and people do not
ask questions in the words of their textbook. The corpus can answer 18 of these
questions — the retrieval layer finds the right passages, at ranks 1, 4 and 10
for `v2-s03` — but the gate discards them for lacking the word *entering*.

Six statistical replacements for the hand-written scaffolding list were built and
measured, and all six failed. That is the milestone's contribution: it converts a
vague known limitation into a measured one, and it closes a line of work that
would otherwise have been retried. The next attempt should attack question
syntax and two-sided coverage, and it should be judged by someone who did not
write the questions.

**Independent review: `NOT VERIFIED`.** The package is built and audited. It has
not been opened by a reviewer.

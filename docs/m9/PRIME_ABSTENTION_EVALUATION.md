# PRIME ABSTENTION EVALUATION

**Milestone 9 · as-shipped engine · `retrieval-bench-v2`**

## Headline

**The M8 abstention figure does not generalise.** On a 13-case negative set
covering seven distinct failure modes, the shipped engine abstains correctly on
**3**, answers anyway on **10**, and refuses 0 answerable questions.

| | M8 (v1) | M9 (v2, as-shipped) |
|---|---|---|
| Negative cases | 3 | **13** |
| Correct abstentions | 3 | **3** |
| False answers | 0 | **10** |
| False abstentions | 0 | **0** |
| Reported "abstention" | 0.9643 | **0.7561** |

The two "correct = 3" numbers are the same number. **M8's 3/3 and M9's 3/13 are
the same three cases.** The larger negative set simply revealed that the other ten
kinds of unanswerable question were never tested. The M8 figure of 0.9643 was
computed as 28/29 over a pool mixing 25 answerable queries with 3 negatives, so it
was mostly a measure of the engine answering things it should answer.

**3/3 was never evidence of abstention reliability. It is now demonstrably not.**

---

## 1. What the gate actually does

`skyla/knowledge/evidence/assemble.py` abstains when the fraction of the query's
**content terms absent from the corpus vocabulary** is ≥ 0.5:

```
unknown_fraction = |unknown terms| / |terms|
if unknown_fraction >= 0.5: abstain("key_term_absent_from_corpus")
```

As shipped, the denominator includes function words. That single detail explains
most of the 10 false answers.

---

## 2. Per-case results

| Case | Query | Theme | Expected | Actual | Outcome |
|---|---|---|---|---|---|
| v2-n01 | quantum chromodynamics coupling constant | partial_vocabulary_match | abstain | **answered** | ✗ |
| v2-n02 | how do I compute a modular inverse of a matrix | partial_vocabulary_match | abstain | **answered** | ✗ |
| v2-n03 | what is the halting problem proof | partial_vocabulary_match | abstain | **answered** | ✗ |
| v2-n04 | comment fonctionne un moteur à réaction | unsupported_language | abstain | **answered** | ✗ |
| v2-n05 | как работает ядерный реактор | unsupported_language | abstain | abstained | ✓ |
| v2-n06 | wann wurde die Berliner Mauer gebaut | unsupported_language | abstain | abstained | ✓ |
| v2-n07 | who won the 2018 world cup | out_of_domain | abstain | **answered** | ✗ |
| v2-n08 | what is the capital of Mongolia | out_of_domain | abstain | **answered** | ✗ |
| v2-n09 | how do I reverse a linked list in place | out_of_domain | abstain | **answered** | ✗ |
| v2-n10 | explain the difference between tcp and udp | partial_vocabulary_match | abstain | **answered** | ✗ |
| v2-n11 | what is the load factor of a hash table | partial_vocabulary_match | abstain | **answered** | ✗ |
| v2-n12 | bank | ambiguous_terminology | abstain | **answered** | ✗ |
| v2-x05 | สวัสดีตอนเช้า | unsupported_language | abstain | abstained | ✓ |

**Correct: 3/13 (0.2308).** The three are `v2-x05`, `v2-n05`, `v2-n06`. Not
0.7561 — that figure includes the 28 answerable questions. Reporting abstention as
one fraction over a mixed pool is the error that produced 0.9643, and the harness's
`overall` field repeats it. **Use 0.2308 as the abstention success rate.**

*All three successes are non-Latin queries whose tokens have no Latin match at all
(Thai, Russian, German). The gate succeeds only where orthography happens to
corroborate absence. Of the four Latin-script negatives — Mongolia, TCP/UDP, hash
table, world cup — it catches **none**.*

---

## 3. Why it fails — three distinct mechanisms

The gate is a **vocabulary** test being used as a **knowledge** test. Those are
different questions, and the ten false answers split into three classes.

### Class 1 — every content word is known, the topic is absent (4 cases)

```
"who won the 2018 world cup"
  content terms after removing function words: {2018, won, world, cup}
  unknown: []
  unknown_fraction = 0.00  →  answered
```

`won` (df 7), `world` (df 40), `cup` (df 6) all occur in approved text. The corpus
contains a *football* word without containing football. So the engine confidently
cites:

- `active_inference.md` — "The blanket itself is the union b = s ∪ a…"
- `microbial_ecology.md` — "**UniFrac distance**: Incorporates phylogenetic
  information…"

Both are real passages from real documents. Neither has anything to do with the
World Cup. The returned *evidence is genuine*; the *answer is not an answer*.

Same mechanism for `how do I reverse a linked list in place` (returned
antimicrobial-resistance text and `prime_numbers.py`) and for `bank`.

### Class 2 — one absent word out of four (3 cases)

```
"what is the load factor of a hash table"
  unknown: ['hash']      unknown_fraction = 1/4 = 0.25  →  answered
"quantum chromodynamics coupling constant"
  unknown: ['chromodynamics']   fraction = 0.25  →  answered
```

One special term is not enough to cross 0.5 when the rest of the sentence uses
ordinary vocabulary. `load`, `factor`, `table`, `quantum`, `coupling`, `constant`
are all common in scientific prose. **A question can be entirely about a
specialism the corpus lacks while sharing most of its words with the corpus.**

### Class 3 — a word that carries many meanings (1 case)

```
"bank"
```

`bank` occurs in **51 chunks** — river banks, cell banks, memory banks, financial
banks. `df = 51` makes the token look extremely well covered. The user means one
sense; the index knows none of them as a topic.

**A token-level test cannot distinguish a word from a topic.** This is not a
threshold problem and no threshold fixes it.

### Confirmation that the threshold is not the lever

The three cases that *do* abstain are `สวัสดีตอนเช้า`, `как работает ядерный
реактор` and `wann wurde die Berliner Mauer gebaut`. All three are non-Latin-script
strings whose tokens match nothing in the index, so the unknown fraction hits 1.0
by orthography alone. **None of the four Latin-script negatives abstains** —
including `what is the capital of Mongolia`, where `mongolia` is a genuinely
absent content term but only one of two content words, giving a fraction of 0.50
that the gate does not treat as decisive.

The gate has exactly one signal, and it fires on **script mismatch**, not on
relevance.

---

## 4. The tempting wrong fix, and why it was reverted

During diagnosis the gate was modified so that the denominator excluded English
stopwords and numerals:

```python
content = [t for t in raw if t not in ENGLISH and not t.isdigit()]
```

This is a **real defect** — function words diluting a fraction is a bug — and it
moved abstention from **0.7073 → 0.8049** (correct 3/13 → 5/13). It was
**reverted in full** and no M9 figure uses it, for two reasons:

1. **It was designed after seeing which negatives leaked.** That is tuning on the
   protected test set, which this milestone explicitly forbids. A change whose
   parameters were chosen by looking at test failures is not evidence of
   improvement; it is evidence of fitting.
2. **It does not fix the problem.** After the change, 8 false answers remain, all
   of Class 1 and 2. `who won the 2018 world cup` still scores 0.00 unknown
   (only `2018` is a numeral, and the other three are in vocabulary). The change
   buys two cases and leaves the mechanism intact.

The correct disposition is a **design finding to be reported**, not a threshold to
be lowered until the number passes. See §6.

---

## 5. False abstentions

**Zero**, but only after correcting two author errors.

The initial run reported two false abstentions, `اسمي` (Persian) and `안녕하십니까`
(Korean). Investigation showed **both strings are absent from the corpus** —
`اسمي` never occurs; the corpus uses the informal `안녕하세요`, not the formal
`안녕하십니까`. The engine was right and the benchmark was wrong. Labels corrected
in v2 r2 and disclosed in `PRIME_RETRIEVAL_BENCHMARK_V2.md` §5.

That correction is itself a warning: **a "false abstention" finding must be
verified against the corpus before it is believed**, or it becomes a way to talk
the engine out of correct refusals. The general pattern that remains is that
non-Latin queries abstain whenever their exact form is absent, including for
answerable questions — a real false-abstention risk that this benchmark's five
multilingual positives are too few to measure.

---

## 6. Calibration and confidence

The engine exposes no confidence score, so there is nothing to calibrate. What it
exposes is `coverage.fraction` — how much of the query's vocabulary the returned
passages cover — and this is **anti-correlated with correctness on the negative
set**:

| Query | Coverage | Correct? |
|---|---|---|
| who won the 2018 world cup | **1.00** | ✗ (answered) |
| bank | **1.00** | ✗ (answered) |
| what is the capital of Mongolia | 0.833 | ✓ (abstained) |
| как работает ядерный реактор | — | ✓ (abstained) |

**The two worst failures have perfect vocabulary coverage.** A caller who trusts
coverage as a confidence proxy is misled precisely when the system is most wrong.
This is the single most important calibration result in M9: there is no
available signal, in the current design, that distinguishes a grounded answer
from a fluent non-answer.

---

## 7. Partial evidence

Not measured. The benchmark contains `partial_evidence` and `conflict` themes, but
"the corpus answers part of the question" requires a judgement about *which part*,
which is a domain-expert judgement. Recording a partial answer as a success or a
failure are both defensible and the choice changes the score materially. Left
**NOT ASSESSED** rather than decided by the agent that wrote the questions.

---

## 8. What would actually fix this

Not a threshold. The gate needs a signal about *whether the corpus discusses the
subject*, not whether it contains the tokens. Candidates, **none implemented in
M9** (the milestone forbids building retrieval features before evaluation is
complete):

1. **Passage-level topicality** — require the retrieved passages to cohere around
   the query, rather than each matching one word. Class 1 and 2 both return
   passages from unrelated documents.
2. **Score-margin gating** — the top hit's absolute BM25 score, or the gap to the
   fifth, may separate "one word matched" from "the topic is present". Testable
   on a validation set, not this one.
3. **Definitional/entity checks** — `bank` needs sense disambiguation, which is a
   different mechanism entirely.
4. **Language-conditional handling** — non-Latin queries need an explicit
   "corpus has no content in this script" test rather than a token lookup.

Any of these must be tuned on a **separate validation set** and reported on v2
only once.

---

## 9. Verdict

| Claim | Status |
|---|---|
| The engine abstains reliably | **FALSE.** 3/13 on a diverse negative set. |
| M8's 0.9643 generalises | **FALSE.** It measured 3 cases, reported over a mixed pool. |
| 3/3 was ever evidence of reliability | **FALSE.** Same three cases now show as 3/13. |
| False abstentions are zero | **UNVERIFIED.** Zero after correcting two author errors; multilingual positives too few to measure the risk. |
| Confidence is calibrated | **NOT ASSESSED — no confidence score exists, and coverage is anti-correlated with correctness.** |
| Threshold tuning would help materially | **FALSE.** Measured: 0.7073 → 0.8049, 8 false answers remain, and the tuning violated the protected benchmark. |

**Abstention reliability: NOT VERIFIED.**

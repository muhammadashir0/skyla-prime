# SKYLA PRIME — Model Evaluation (PRIME EVAL, Milestone 2)

> ## ⚠ SUPERSEDED — SEE `CORRECTED_EVALUATION.md`
>
> This report's *methodology* stands and its *measurements of the defect* stand,
> but two numbers in it are **wrong** and must not be quoted:
>
> | Field | Value here | Status |
> |---|---|---|
> | Original published bits/byte | 0.6422 | **invalid** — defect is real |
> | "Corrected" bits/byte | 3.2050 | **also unreproducible** |
> | Nats/token | 4.4110 | **unreproducible** |
> | Perplexity | 82.4 | **unreproducible** |
>
> Re-measured against the live checkpoint `14ee6821…` (112,560 params, 500
> steps) with byte accounting applied, the honest figures are:
>
> | Region | Scored tokens | Scored bytes | Nats/token | Perplexity | bits/byte |
> |---|---|---|---|---|---|
> | val tail 10% | 99,933 | 198,425 | 5.2772 | 195.82 | **3.8343** |
> | test tail 5% | 49,966 | 100,067 | 5.2941 | 199.15 | **3.8137** |
>
> **v0.1 is worse than this report claims.** The correct figure is 3.8343, not
> 3.2050. The relationship between the defect and the correction (a ~5× inflation
> in the denominator) is real and unchanged; the specific nats figure this report
> attributes to the defect is not reproducible from any preserved artifact.
>
> The text below is preserved unmodified as historical evidence. Nothing in it
> has been edited to look better.


**Status:** built, tested, run. Complete.
**Branch:** `arena/2a497c0e-skyla-prime`
**Base commit:** `8fd3623` (Stage 1/2 model preserved)
**Model under test:** SKYLA v0.1, 112,560 parameters, fingerprint `14ee6821204c5162…`
**Evaluation code:** `skyla/evaluation/`, tests `tests/evaluation/` (124 tests, passing)
**Full suite:** 796 passed, 85 skipped

This document reports negative results in full. Two of them are corrections to
numbers this project previously published, and they are the most important
content here.

---

## 0. Headline

| Finding | Result |
|---|---|
| **Previously published 0.6422 bits/byte was wrong** | Correct value **3.2050**. Error was **4.99x**, in the model's favour. |
| **v0.1 loses to a bigram** | 3.9505 vs 3.9186 bits/byte on matched documents (+0.8%) |
| **v0.1 loses to a trigram badly** | 3.9505 vs 3.1129 (-21%) |
| On provably unseen documents, v0.1 ties the bigram | 3.8757 vs 3.8755 (+0.005%) |
| Generation output is not memorised | 0 of 5 prompts produced a long verbatim copy |
| Generation output is not coherent | 2 of 5 outputs had broken structure; samples below |

The honest summary: **SKYLA v0.1 is roughly at the level of a bigram model and
well below a trigram.** It is not close to useful. This evaluation exists to make
that measurable rather than arguable.

---

## 1. Preserved starting point

Verified before any change was made:

| Item | Value |
|---|---|
| Branch | `arena/2a497c0e-skyla-prime` |
| HEAD | `8fd3623` |
| Working tree | clean |
| Checkpoint | `skyla/prime/artifacts/checkpoint/params.json` |
| Recomputed fingerprint | `14ee6821204c5162b92dc7ac62d8e35d9198d7ff2a3ccb26e1777a05cfec0ff5` |
| Metadata fingerprint | identical |
| Tokenizer | `skyla/prime/artifacts/tokenizer.json`, 512 vocabulary |
| Corpus manifest | 220 files, commit `7f9893d`, MIT |

**Independent preservation:** `/home/user/v027-prime-v0.1-preserved/` holds the
checkpoint, tokenizer, corpus manifest and run log, with `SHA256SUMS`
(all verified OK). The original was never overwritten.

Firewall remediation work: untouched. No file under `deploy/`, no host firewall
script, and no systemd unit was read for writing, modified or executed. `git
status` shows no firewall path among the changes.

---

## 2. What PRIME EVAL provides

```
skyla/evaluation/
    datasets.py     document-separated splits, deduplication, provenance
    baselines.py    uniform / unigram / bigram / trigram, byte-level
    metrics.py      cross-entropy, perplexity, bits/byte, stability, generation
    runner.py       checkpoint validation, scoring, comparisons, bounded runtime
    reports.py      deterministic Markdown + JSON reports
    generation.py   fixed-prompt generation, structure and memorisation checks
    demo.py         end-to-end run producing this document's tables
tests/evaluation/   124 tests
```

---

## 3. Dataset integrity

Splits are **document-separated**: a document is the atomic unit, and its
windows never cross into another document. Assignment is by
`sha256(seed, duplicate-group id)`, so it is reproducible on any machine and
independent of filesystem ordering.

| Split | Documents | Characters |
|---|---|---|
| Train | 155 | 1,533,216 |
| Validation | 32 | 259,767 |
| Test | 32 | 267,550 |
| **Excluded** | **18** | — |

**Dataset snapshot at run time:** `f541aa287e5508e504b317151001e915b5088e993bc8d3e609d12298d6d8ba4d`
(219 documents). Every number in this document comes from that snapshot.

**A self-reference worth stating plainly.** The corpus is built from the
repository, so **PRIME EVAL is evaluating text that includes its own source
code.** Writing this document into the tree changes the corpus again: rebuilding
the dataset on the committed tree yields fingerprint
`9a3021735e4896a25544ed95…` and 220 documents, one more than at run time,
because `PRIME_MODEL_EVALUATION.md` did not exist when the run started. This is
not a defect to hide — it is a real property of an evaluation harness that lives
inside the thing it measures, and it has two consequences:

1. Numbers must always be quoted with the dataset fingerprint they came from, or
   they cannot be reproduced. That is why the fingerprint is in the context
   table of every generated report.
2. Future training runs on this corpus will train on the evaluation code and on
   this document. A model that has read its own rubric is not a clean evaluation
   subject. Before any future model is trained, `skyla/evaluation/` and
   `PRIME_MODEL_EVALUATION.md` should be excluded from the training corpus —
   `datasets._EXCLUDED_DIRS` is the place to do it. **This was not changed
   here**, because changing the exclusion set would change the dataset under
   this already-completed run.

Excluded: 4 files containing credential patterns, 14 empty files. The credential
scanner caught three real cases:

- `STAGING_ACCEPTANCE_REPORT.md` line 18 — a literal staging password value
- `EGRESS_GATEWAY_DEPLOYMENT.md` line 54 — credential assignment
- `tests/security/test_auth_mfa.py` lines 16, 83 — the published RFC 4226 TOTP
  test vector `JBSWY3DP…`. Not a live secret, but excluded on the
  conservative rule.

Only line numbers are recorded, never matched values, so the manifest is
publishable.

**Leakage control.** Near-duplicate documents are grouped *before* splitting, so
a copy cannot land on the opposite side from its original. Six near-duplicate
pairs were detected, including `skyla/integrations/calendar.py` ↔ `gmail.py`
(Jaccard 0.16) and `scripts/run.sh` ↔ `test.sh`. The leakage check passes and is
mutation-tested (see §8).

**A defect in the original v0.1 split.** v0.1 was trained on the first 90% of
*tokens* of one concatenated corpus, not on document boundaries. This means:

- 24 of the 208 documents start entirely after its training boundary and are
  **provably unseen**.
- 1 document, `tests/security/test_firewall_recovery.py`, **straddles** the
  boundary: 9,889 of its 48,518 characters (20.4%) were in training.
- The rest were seen in full.

Scores on the dataset's test split are therefore potentially contaminated for
v0.1. The provably-unseen subset is the only clean figure, and it is reported
separately rather than folded into the main table.

---

## 4. Metrics, and the formula

```
cross_entropy (nats/token) = NLL / N_tokens
perplexity                 = exp(cross_entropy)
bits/token                 = cross_entropy / ln 2
bits/byte                  = NLL / (N_bytes × ln 2)
```

`N_bytes` is the raw UTF-8 byte count of **exactly the region scored**. It is
never taken from the document's total length, and never derived by scaling a
token figure. The anchor: a uniform model over a 256-symbol byte alphabet scores
exactly 8.0000 bits/byte, and there is a test that asserts it.

Only bits/byte is comparable across the n-gram baselines (256-symbol byte
alphabet) and SKYLA (512-token BPE). The tables mark bits/token as
**not comparable** on those rows rather than omitting the column.

---

## 5. Results — matched documents

SKYLA and every baseline were scored on the **same 5 test documents**
(29,202 bytes). Baselines were refitted on the train split; none saw test data.

| Model | bits/byte | Δ vs bigram | perplexity | params | vocab | bits/token | comparable |
|---|---|---|---|---|---|---|---|
| trigram | **3.1129** | -0.8057 (better) | 8.7 | 0 | 256 | 3.1129 | yes |
| bigram | 3.9186 | 0.0000 | 15.1 | 0 | 256 | 3.9186 | yes |
| skyla-v0.1 | 3.9505 | +0.0319 (worse) | 182.1 | 112,560 | 512 | 7.5085 | no |
| unigram | 4.9738 | +1.0552 (worse) | 31.4 | 0 | 256 | 4.9738 | yes |
| uniform | 7.2288 | +3.3102 (worse) | 150.0 | 0 | 256 | 7.2288 | yes |

**skyla-v0.1 loses to bigram**: 3.9505 vs 3.9186 bits/byte (+0.8%).

Every figure is independently recomputable from the derivation lines:

| Model | NLL (nats) | scored bytes | bits/byte |
|---|---|---|---|
| uniform | 146,320.6 | 29,202 | 7.2288 |
| unigram | 100,676.2 | 29,202 | 4.9738 |
| bigram | 79,318.4 | 29,202 | 3.9186 |
| trigram | 63,009.4 | 29,202 | 3.1129 |
| skyla-v0.1 | 79,930.7 | 29,190 | 3.9505 |

SKYLA's byte count is 12 lower because its final partial window is dropped. That
is the only legitimate reason for the two to differ, and a test asserts the
denominator can never exceed the documents' total bytes.

---

## 6. Results — provably unseen documents

The only clean generalisation figure available for v0.1: 6 documents that start
entirely after its training boundary, with every baseline refitted and rescored
on the same 6.

| Model | bits/byte | Δ vs bigram | perplexity |
|---|---|---|---|
| trigram | **3.0222** | -0.8533 (better) | 8.1 |
| bigram | 3.8755 | 0.0000 | 14.7 |
| skyla-v0.1 | 3.8757 | +0.0002 (worse) | 202.7 |
| unigram | 4.9194 | +1.0439 (worse) | 30.3 |
| uniform | 7.2288 | +3.3533 (worse) | 150.0 |

**v0.1 and bigram are effectively tied** (3.8757 vs 3.8755 — a 0.005%
difference, far inside what one document would move).

Note the perplexity column: 202.7 for SKYLA against 14.7 for the bigram. These
are *not* contradictory, and the reason is important — perplexity is per BPE
token, and SKYLA's vocabulary is 512 while the baselines work in bytes. A
512-way choice is inherently more uncertain per step than a 256-way one, so
per-token perplexity across different tokenisations is meaningless. bits/byte
measures the same underlying compression of the same text and is the only fair
comparison. This is exactly the trap the milestone required flagging.

---

## 7. Correction: the previously published 0.6422 bits/byte was wrong

The Stage 1/2 report claimed **0.6422 bits/byte** for SKYLA v0.1. That number is
wrong by **4.99x**, in the model's favour.

**Cause.** `cmd_eval` in `skyla/prime/cli.py` computed the byte denominator as:

```python
val_bytes = len(text[split:].encode())     # WRONG
```

`split` is a **token** index (899,400), but `text` is a **character** string of
1,888,822 characters. Slicing at a token index used as a character offset
returned 990,264 bytes, when the tokens actually scored cover only **198,426**
bytes. `cmd_train` had the same bug.

**Effect.**

```
reported  = 440,708 nats / (990,264 bytes × ln2) = 0.6422
corrected = 440,708 nats / (198,426 bytes × ln2) = 3.2050
```

**What was not affected.** nats/token (4.4110) and perplexity (82.4) were
computed correctly; only the bits/byte normalisation was wrong.

**Why it matters beyond the arithmetic.** The wrong number made it *look* as
though v0.1 was already competitive with a bigram (0.6422 vs 0.5727 was a
narrower gap than 3.2050 vs 2.9478). Correcting it makes the model look worse,
which is the direction that has to be reported without hesitation.

**Fixed properly.** PRIME EVAL recomputes the denominator from the tokens
actually scored, never from a character offset. Two regression tests pin it, and
`skyla/prime/RESULTS.md` and `ARCHITECTURE.md` now carry a correction notice. The
bug in `cli.py` itself is **left in place and documented** rather than quietly
patched, because the milestone freeze is on preserving the original model and its
recorded results; fixing it is Milestone 3 work.

---

## 8. Generation evaluation

Fixed prompts, fixed settings (temperature 0.8, 60 tokens, seed 0). Output is
reproducible for a given seed; greedy decoding at temperature 0 does not consult
the RNG at all.

| Measure | Value |
|---|---|
| mean distinct 3-gram ratio | 1.000 |
| mean token entropy | 5.47 bits |
| broken text (invalid UTF-8 / replacement chars) | 0 |
| broken structure | 2 of 5 |
| memorised outputs (≥40-char verbatim from training) | 0 |
| mean per-token probability | 0.0112 |

**Verbatim, uncurated outputs:**

```
# SKYLA
")\n    NERNarlrethmovP**`Csuno ched<enul| P-TY.\n\nSSP) D` T y s")o\nRok=F) <]ASSvernCGR|---0Tres
```

```
def validate(request):
urchumerta pe ropoymfitiked.\n. \n            _. \n            , inaythvi` | ced m|\nT ` O(),
```

```
The firewall must
ing atums sa oe stm ymprotimerno ceentois posee _wanboted yer lcon,  attatele\nvipisipestl" prore`]udocstunin
```

The model has learned **shape** — indentation, markdown markers, line breaks — and
none of the language. This is what 0.36 epochs of training looks like.

**These are lexical statistics, not intelligence.** The mean token probability of
0.0112 (about 1 in 89) quantifies how unconfident the model is. Nothing here
measures coherence, reasoning or capability, and nothing here should be reported
as if it did.

**Human review.** A blind rubric is defined with fixed dimensions
(syntactic validity, local coherence, prompt relevance, memorisation) and a
documented blinding protocol in `skyla/evaluation/generation.py`
(`HUMAN_REVIEW_PROTOCOL`). **It was not executed** — no human raters were
available, and reporting ratings without raters would be fabrication. Its
limitations are recorded there, including that a 3-point scale will not
discriminate between models at this size.

---

## 9. Resource use (measured, not estimated)

| Measure | Value |
|---|---|
| Hardware | 2 vCPU, 3,940 MB RAM, no GPU, no numpy/torch |
| Full evaluation run | **444 s** (budget 2,700 s) |
| Peak RSS | **339 MB** |
| SKYLA inference (batched forward) | 97.2 tokens/s for a pre-filled 64-token window |
| SKYLA scoring (per-window, doc by doc) | ~21 tokens/s effective |
| Baseline fitting (all four) | 4.5 s combined |
| Tokeniser encoding | ~700k chars/s |

The run is bounded: `Bounded.check()` raises before exceeding a declared budget,
and it demonstrably fired during development (a 900 s budget was hit at 915 s,
aborting rather than continuing). A full-corpus SKYLA pass would take ~4 hours,
so SKYLA is scored on a declared subset while baselines cover the full split —
and the report says which is which rather than implying a full evaluation.

---

## 10. Test coverage

124 evaluation tests. The ones that matter are the mutation tests — each injects
a defect and requires the harness to detect it:

| Injected defect | Detected by |
|---|---|
| Duplicate copy moved across split boundary | `leakage_check` reports "spans splits" |
| Document placed in two splits | `leakage_check` reports "in both" |
| Baseline fitted on the data it scores | mutation test shows the implausible margin |
| Tampered weight in a checkpoint | fingerprint mismatch |
| Wrong embedding rows / layer count | shape validation |
| Unigram silently degraded to uniform | explicit ordering assertion |
| Byte denominator double-counting | `n_bytes ≤ total document bytes` |
| Split that would be empty | raises instead of returning 0/0 |

Also covered: metric formulas against hand-computed values, the 8.0000 bpb
anchor, `bits/byte ≠ bits/token ÷ k`, comparability refusal across vocabularies,
report determinism, and generation reproducibility.

---

## 11. Known limitations

- SKYLA was scored on **5 of 32** test documents and **6** unseen documents. A
  full pass costs hours of pure-Python forward passes. Baselines in the headline
  table are scored on the **same** 5 documents, so the comparison is matched, but
  both are small samples.
- v0.1's test-split scores may be contaminated by its token-offset training
  split. Only the unseen table in §6 is clean.
- One corpus, one domain. Nothing here generalises to other text.
- One seed per run; seed variance is unmeasured.
- n-gram baselines use add-k smoothing with backoff, **not** Kneser-Ney. A better
  baseline would be lower, so the gap is understated.
- Perplexity is not comparable across tokenisations and is reported only with
  that caveat.
- No human evaluation was performed.
- The sample of 6 unseen documents is 5,068 bytes; a single unusual document
  could move that figure materially.

---

## 12. What this changes

Three things, in order of importance:

1. **The published bits/byte figure was wrong by 5x, and is now corrected
   downward.** The model is further from competitive than previously stated.
2. **v0.1 does not beat a bigram**, and loses to a trigram by 21%. The gap is not
   a normalisation artefact; it holds on provably unseen documents.
3. **The evaluation infrastructure now exists**, with leakage control, mutation
   tests and reproducible reports. That was the actual objective, and it is worth
   more than the model it currently measures.

The next step that would move the number is not a bigger model. It is more
training: v0.1 completed 0.36 epochs. At ~21 tokens/s per-window scoring a full
epoch of training (forward plus backward) is ~6 hours, so
ten epochs — the point at which a transformer should start to beat a trigram —
is several days on this hardware. That cost is the decision to make next, and it
requires authorisation this milestone does not have.

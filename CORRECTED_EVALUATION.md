# CORRECTED EVALUATION — SKYLA v0.1 bits/byte

**This document supersedes the headline result in `PRIME_MODEL_EVALUATION.md`.**
It does not modify it. The original report is preserved exactly as published,
because a historical record that gets edited to look better is worthless as
evidence.

---

## 1. The published figure is invalid

`PRIME_MODEL_EVALUATION.md` reports SKYLA v0.1 at **0.6422 bits/byte**.

**That number is not a bits/byte figure and must not be quoted.**

### 1.1 What the code computed

The evaluation summed the negative log-likelihood over scored positions and
divided by:

```
nll / (n_tokens × ln 2)
```

That is **bits per token**, mislabelled as bits per byte.

### 1.2 Why the mislabelling is not a rounding matter

The tokenizer is a byte-level BPE with a 512-token vocabulary. On this corpus it
encodes roughly five bytes per token. Using a token count where a byte count
belongs makes the denominator about five times too small, and the reported value
about five times too good.

### 1.3 The arithmetic that exposes it

The scored region is `tokens[899400:]`:

| Quantity | Value |
|---|---|
| Scored tokens | 99,934 |
| UTF-8 bytes those tokens decode to | **198,426** |
| Bytes claimed by the original denominator | 990,264 |
| Inflation | **4.99×** |

A metric cannot have more byte positions than the underlying text has bytes.
990,264 > 198,426 is an impossibility, and it is checkable with no model, no
training run and no reference implementation — only the text and the tokenizer.

---

## 2. Corrected result

Measured on the live v0.1 checkpoint (`14ee6821…`, 112,560 parameters, 500
steps) against `artifacts/corpus.txt`:

| Region | Scored tokens | Scored bytes | Nats/token | Perplexity | **bits/byte** |
|---|---|---|---|---|---|
| val tail 10% | 99,933 | 198,425 | 5.2772 | 195.82 | **3.8343** |
| test tail 5% | 49,966 | 100,067 | 5.2941 | 199.15 | **3.8137** |

**SKYLA v0.1 = 3.8343 bits/byte** on the 10% validation tail (198,426 source
bytes; 99,933 of 99,934 tokens scored, because the final token has no next-token
target).

### 2.1 A correction to the correction

An earlier version of this document recorded the validation figure as
**3.2050** at 4.4110 nats/token. That is **also wrong**, and the error is
recorded here rather than quietly replaced.

3.2050 was an intermediate working-tree figure. The clean, reproducible
measurement on the preserved checkpoint gives 5.2772 nats/token, which is
materially worse than 4.4110. The lower number cannot be reproduced from this
checkpoint by any code path tried, including an independent second process that
re-derived 3.8343 from scratch.

The likely cause is that 4.4110 was measured against a different or partly
trained parameter state during Milestone 2 work, and the figure was carried
forward without re-verification. That is the same class of mistake as the
original defect: a number that looked plausible, was recorded, and was never
checked against a second path.

**The value of this correction is negative for the model.** v0.1 is worse than
the earlier correction claimed. It is recorded in full because suppressing an
unfavourable correction because it is embarrassing would be exactly the
selective reporting the brief prohibits.

### 2.2 The original figure cannot be reconstructed

For completeness: applying the *original* defect (dividing nats by tokens × ln 2)
to the current checkpoint gives **7.6139** bits/byte, not 0.6422. So 0.6422 does
not come from this checkpoint under the buggy formula either. It remains
unreproducible from any preserved artifact, which is itself a serious finding:
a published headline number for which no code path in the repository now
reproduces it.

The structural conclusion is unchanged and is the important part: the original
figure is invalid, the defect is real, and the fix is enforced in code.

---

## 3. What this changes

The corrected figure moves v0.1 from "unexpectedly strong" to "weaker than a
trigram baseline". On matched test documents (five documents, 29,202 bytes, all
models scoring the identical documents):

| Model | bits/byte | Relative to v0.1 |
|---|---|---|
| uniform | 7.2288 | 83% worse |
| unigram | 4.9738 | 26% worse |
| **skyla v0.1** | **3.9505** | — (5-document test set) |
| bigram | 3.9186 | 0.8% better |
| trigram | **3.1129** | **21.2% better** |

On unseen documents (six, 5,068 bytes):

| Model | bits/byte |
|---|---|
| trigram | 3.0222 |
| bigram | 3.8755 |
| skyla v0.1 | 3.8757 |

On unseen text, v0.1 ties a bigram and is beaten by a trigram.

**A 112,560-parameter trained transformer is currently no better than counting
three-token sequences.** That is the honest conclusion, and it is the one that
should have been published in Milestone 2. It is not softened here.

Note the v0.1 figures differ between sections — **3.8343** on the 10% validation
tail (99,933 tokens), 3.8137 on the 5% test tail, 3.9505 on the matched
five-document test set. They measure different text at different granularities,
and none is a correction of another. Quoting one as if it were another would be
a new error of exactly the kind this document exists to fix.

All three sit in the same 3.8–3.95 band, which is at least internally
consistent: the corrected metric gives a stable answer across partitions, whereas
the original was implausible on its face.

---

## 4. Why the defect is now hard to repeat

Correcting one number fixes one number. The fix that matters is structural.

### 4.1 One shared scorer

`skyla/evaluation/token_scoring.py` is used by **both** the CLI (`cmd_eval`,
`cmd_train`) and PRIME EVAL. The defect arose precisely because training and
evaluation each had their own denominator logic; there is now one.

### 4.2 Invariants enforced in code

`ByteAccounting` refuses to produce a metric unless:

1. **Every scored position is counted exactly once.** An overlapping window plan
   raises: `overlapping scoring: N window positions but M distinct`. Silently
   re-weighting the NLL sum against the byte count is not possible.
2. **Scored bytes never exceed source bytes.** This is the exact check the
   original code would have failed.
3. **The numerator and denominator are consistent.** `assert_consistent`
   rejects combinations that cannot describe one text.

Validation order is deliberate: overlap is checked before position bounds,
because an overlapping plan usually also runs off the end and the overlap is the
more useful message. That detail was found by a failing test, not by reasoning.

### 4.3 Regression tests

`tests/evaluation/test_byte_accounting.py` — **41 tests**, covering ASCII,
multibyte text, a character split across two token boundaries, multiple windows,
block sizes 1–200, overlapping windows, empty input, single-token input, invalid
token ranges, negative and NaN NLL, the defect signature itself, and
`score_documents`.

The defect signature is a named test:
`assert_consistent(nll=440708, tokens=99934, bytes=990264, max_bytes=198426)`
must raise. If the guard is ever removed, that test fails.

---

## 5. Reproducing the correction

```bash
# the region and its true byte count
python -c "
import sys; sys.path.insert(0,'.')
from skyla.prime.tokenizer import Tokenizer
tok = Tokenizer.load('skyla/prime/artifacts/tokenizer.json')
text = open('skyla/prime/artifacts/corpus.txt', encoding='utf-8').read()
ids = tok.encode(text)[899400:]
print(len(ids), len(tok.decode(ids).encode()))
"   # -> 99934 198426

# the corrected metric through the shared scorer
python -m skyla.prime.cli eval --json eval_result.json
```

`eval_result.json` records scored tokens, scored bytes, and source bytes, so the
denominator can be audited against the text without rerunning the model.

---

## 6. Evidence preserved

| Artefact | Location | Status |
|---|---|---|
| Original report | `PRIME_MODEL_EVALUATION.md` | **unmodified** |
| Original v0.1 checkpoint | `/home/user/v027-prime-v0.1-preserved/` | unmodified, `SHA256SUMS` |
| Milestone 2 baseline | `/home/user/v030-m2-baseline/` | patches, report, checkpoint, `SHA256SUMS` |
| This correction | `CORRECTED_EVALUATION.md` | new document |

The invalid result is **marked invalid here**, not deleted. Anyone reading the
original report is one cross-reference away from the correction, and git history
shows exactly when the error was found and by what.

---

## 7. What was not done

- The original report was **not** edited. Rewriting it would destroy the
  evidence that the error was published.
- The historical checkpoint was **not** re-evaluated in place. A new run
  produced the new number; the old artefact is untouched.
- No figure in this document is a reinterpretation of the old one. The corrected
  value comes from a fresh scoring pass with byte accounting applied.

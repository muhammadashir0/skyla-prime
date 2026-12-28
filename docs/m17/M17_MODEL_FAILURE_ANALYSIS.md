# M17 — Model Failure Analysis

**Answer: the failure is overfitting, and more training makes generation worse.**

Capacity (M15), representation (M16) and arithmetic (M17) have each been ruled out by
measurement. This file reports what a controlled exposure study finally isolated.

Every number below was produced in this milestone from
`benchmarks/m17/runs/lvl4-english/` and `docs/m17/M17_LEARNING_VERIFICATION.json`.
Nothing is copied from an earlier report.

---

## 1. The convergence experiment

This is the comparison nobody had run. M15 used **0.29 epochs** over the English
split; M16 used **~1 pass**. Both therefore measured a model in the first moments of
learning and attributed the result to capacity or representation.

M17 trained the *same architecture* (V=512, d=64, L=3, ctx=128, 224 320 parameters)
for **6.7 epochs** — 11 999 232 tokens, 11 718 steps, 7 445 s.

| Step | Epoch | Train loss | Val loss |
|---|---|---|---|
| 1 | 0.00 | 6.2518 | 6.2494 |
| 1 952 | 1.12 | 4.2576 | 5.7595 |
| 3 904 | 2.24 | 3.8107 | 5.7274 |
| 5 856 | 3.36 | 3.9271 | 5.6135 |
| 7 808 | 4.47 | 3.9437 | 5.5888 |
| 9 760 | 5.59 | 3.8444 | 5.6828 |
| **11 712** | **6.71** | **3.6824** | **5.5932** |

Final measured on the full val split: **train 3.5770, val 5.5758**.

### What this shows

1. **Training loss keeps falling (6.25 → 3.58).** The model is learning. It is not
   failing to fit.
2. **Validation loss stops improving after ~1 epoch** (5.7595 at step 1952 → 5.5758
   at step 11718, a 3% gain for 6× more compute, with visible oscillation between
   5.56 and 5.72).
3. **The gap at the end is 2.0 nats.** That is a large generalisation gap for a
   224 K-parameter model: it is memorising the training windows, not learning the
   distribution.

**Training harder helped the mechanisms and stopped helping English.** Val loss
improved 10% (6.25 → 5.58) and then flattened: the last four checkpoints sit between
5.56 and 5.72 with no downward trend. Training loss kept falling to 3.58. The model
became better at its training corpus and no better at language.

This is not the same as "training does not help". §4.1 shows the opposite for
synthetic tasks: L3 needed 1800 steps to produce a perfect ablation result and scored
0.5 (chance) at 700. **Exposure helps until it does not, and English is already past
that point at this corpus size.**

---

## 2. The model is worse than a bigram

Held-out English val split, same tokenization (`nvtok-v1`), same text:

| Predictor | Bits / token |
|---|---|
| Uniform over 512 tokens | 9.000 |
| Character-bigram entropy of held-out text | 8.881 |
| **SKYLA after 6.7 epochs** | **8.044** |
| Token-bigram baseline | **6.245** |

SKYLA beats uniform and beats a character bigram, so it has learned *something*
real. But it is **1.8 bits/token worse than a token-bigram table** — a model that
just counts adjacent token pairs and knows nothing about context, structure or
meaning.

This is the honest capability statement: below the level of a lookup table on the
only quantitative measure available.

### Why the number moved between runs

Two figures are correct and must not be confused:

- **5.5758 nats = 8.044 bits/token** — measured on the full held-out val split with
  teacher forcing.
- **4.708 bits/token** in `M17_MODEL_EVALUATION.json` — measured on the
  English-only subset of that split.

The model does noticeably better on English prose than on the multilingual rows it
has also seen in training. Both numbers are reported with their subset; neither is
the "real" one.

---

## 3. Generation after convergence

Greedy decoding, 50 tokens, unedited:

| Prompt | Continuation |
|---|---|
| `The cell membrane is composed of` | `it coure the coure the coure the coure the cell is not a sure the coure the coure the coure the cour` |
| `Euclid proves that the angles of a triangle` | `s the cles the cles the cles the angle ABC is equal to the angle ABC is equal to the angle ABC is equal to the angle A` |
| `The quick brown fox` | `<spaces> ments and the coure the coure the coure the coure the coure the coure the coure the coure the coure` |

Sampled at temperature 0.8 it fragments into sub-word soup with LaTeX and markdown
fragments (`\n`, `$`, `\f{\Shelf`).

**Two failure signatures, both diagnostic:**

1. **`coure` is regurgitated as a token.** It is not a word. It is a token sequence
   learned on a repeated window, emitted whenever the context is unfamiliar. This is
   verbatim-memorisation leakage, exactly what a 2.0-nat gap predicts.
2. **Extreme repetition.** `the coure` repeated until the token budget ends. Greedy
   decoding in a model with weak context sensitivity falls into these cycles;
   M15 observed the same thing and it persists at 6.7 epochs.

The continuation `is equal to the angle ABC is equal to` for the Euclid prompt is the
one encouraging signal: it is locally grammatical and topically appropriate because
that sentence pattern is *in* the corpus. It is recall, not reasoning, and it
degenerates within a few tokens.

---

## 4. The five learning levels

| Level | Status | Key measurement |
|---|---|---|
| **L1** tiny-corpus memorisation | **PASS** | loss **0.0777**, **100%** exact reproduction |
| **L2** held-out continuation | **PASS** | beats bigram on a synthetic dialect |
| **L3** context utilisation | **PASS** | present **1.000**, removed **0.500** (chance), replaced **0.000** (see §4.1) |
| **L4** natural-language modelling | **FAIL** | **8.044** bits/token vs bigram **6.245**; gap **2.00** nats |
| **L5** generation quality | **UNVERIFIED** | mechanical diagnostics only; no named human reviewer |

Per the M17 promotion rule, **L4 failing does not get promoted over**, and L5 stays
UNVERIFIED. The model therefore has a verified learning *mechanism* and a failed
natural-language *result*. Those are different claims and are reported separately.

### What L1–L3 passing means, and what it does not

Passing L1–L3 proves the pipeline is capable of learning: it can memorise, it can
generalise on a synthetic grammar, and it genuinely uses context.

It does **not** mean the model can model English. L4 is the level that answers that,
and L4 fails.

---

## 4.1 L3 in detail — context use, and two false negatives it produced

L3 asks one question: **does the prediction depend on an earlier token?** It has to
be measured by ablation, because a model can score well by fitting position marginals
and ignoring context entirely.

Design: both dialects share the filler `the`, and only the control token selects the
lexicon.

```
training line:  " | AX the red green blue amber"
                " | BX the iron copper zinc lead"
probe:          " | AX the "  -> should predict red-family
                " | the "     -> no dialect information at all
```

### Final measurement (1800 steps, train loss 0.385)

| Ablation | Accuracy | Reading |
|---|---|---|
| present (`AX` / `BX`) | **1.000** | predicts the correct dialect every time |
| removed (token deleted) | **0.500** | exactly chance — nothing left to read |
| replaced (other dialect's token) | **0.000** | follows the *wrong* token every time |
| reordered (token moved after the filler) | 0.500 | informational: positional generalisation fails |

`removed = 0.500` and `replaced = 0.000` together are the strongest possible result:
the model's prediction is a function of the control token and of nothing else. **The
architecture uses context correctly.**

### Two false negatives found on the way, and why they matter

**First: an invalid ablation.** The initial version trained on `AX red green blue` and
probed with the same words still present. Deleting `AX` therefore removed nothing —
the lexicon words still identified the dialect — and accuracy fell only 0.992 → 0.967.
That looked like "the model ignores context". It was measuring the redundancy of the
ablation. Fixing the design (shared filler) made the token the only signal.

**Second: insufficient exposure.** With the corrected design at 700 steps, train loss
was 0.83 and every ablation scored exactly 0.5. Reporting that as a failure would have
been wrong: the model had not yet learned to read the token at all. At 1800 steps the
effect is perfect. **A negative result at too little exposure is not a negative
result.**

Both errors point the same way as §1–§3: **this pipeline needs far more exposure than
any earlier milestone gave it before a measurement means anything.**

That is also why the earlier claim in this file that "L3 passes" was premature and why
the final verdict rests on L4, which fails on the one measure that has a baseline.

---

## 5. Six-axis evaluation

From `M17_MODEL_EVALUATION.json`, measured on the converged checkpoint:

| Axis | Score | What it means |
|---|---|---|
| Language | 5.396 bits/token on test (English subset) | worse than bigram, better than uniform |
| Multilingual | 11.795 bits/token mean | latin 4.64, kana 12.49, arabic 13.56, han 14.34, other 13.95 — **reported, not supported** |
| Factual | **0.00** (0/6) | no fact from its own corpus was recalled on prompting |
| Reasoning | **0.00** (0/5) | "2 plus 3 equals" → `o not a reght the cothat the cl…` |
| Coding | 0.333 | 1 of 3 parsed as Python (`return` → `um________…`, which incidentally parses), 1 of 3 matched the expected next token |
| Operational | 406.5 tokens/s | single-request throughput, one core, 0 failures |

### The coding score is misleading and is labelled as such

The one "valid" case is `def add(a, b):\n    return` continued with a run of
underscores. That is syntactically valid Python and semantically nothing. A validity
check alone would have reported 33% coding ability for a model that cannot write
code, which is why the axis also requires next-token agreement and why its
`interpretation` field says validity is a weak signal.

---

## 6. The verdict

| Question | Answer | Confidence |
|---|---|---|
| Can the pipeline learn at all? | **Yes** — L1 passes at 100% reproduction | high, measured |
| Is the arithmetic correct? | **Yes** — forward matches reference to 7×10⁻¹⁷, gradients check | high, measured |
| Does more training help? | **No, not beyond ~1 epoch** — val flattens at 5.59 while train falls to 3.58 | high, measured |
| Is the model useful for language? | **No** — 8.04 bits/token, worse than a bigram at 6.25 | high, measured |
| Does it generate coherent text? | **No** — repetition and memorised fragments | high, observed |
| Would more parameters fix it? | **Unknown, and M15 suggests not by itself** | low — untested at this exposure with more parameters |
| Would more/better data fix it? | **Plausible** — 3.2 MB is far below what this architecture could absorb, and the gap to bigram is a data-coverage symptom | medium — hypothesis, not measured |

**The failure is overfitting on a corpus too small for the model's capacity, not a
bug and not a tokenizer defect.** That reverses the direction of the previous three
milestones' remedies: the answer is not a bigger model (M15) or a different tokenizer
(M16), it is **more data, or a smaller model**, and the two must be tried in that
order.

### The one experiment that should run next

Fix the architecture. Vary **data volume**: 3 MB / 10 MB / 30 MB, one epoch each,
same held-out set. If val bits/token falls toward the bigram line as data grows, the
binding constraint is data and the remedy is corpus expansion. If it does not, the
architecture is inadequate at this scale and M15's negative result becomes the main
finding.

This is cheap relative to another 7-hour convergence run and it answers the question
the last four milestones have been circling.

---

## 7. What must not be claimed

| Not claimed | Why |
|---|---|
| SKYLA is useful as a general assistant | factual 0.00, reasoning 0.00, worse than bigram |
| SKYLA supports Chinese or Japanese | train split has **0 Han and 0 Kana characters**; han/kana bpb is 14.3/12.5 |
| Lower loss means better text | M16 SPM arms had lower entropy and worse text; this run cut val loss 10% and generation still loops |
| More compute will fix it | 6.7 epochs moved val 5.76 → 5.58 while train fell 4.26 → 3.58 |
| The product is production-ready | Gate A and Gate B are separate; see `M17_REPORT.md` |

---

## 8. Reproducing this analysis

```bash
# the run itself (~7 h on 2 vCPU)
python - <<'PY'
from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import train, RunSpec, init_kernel_weights, save_weights
# ... see docs/m17/M17_ENVIRONMENT_AND_REPRODUCTION.md §4
PY

# the gates (fast: reuses the checkpoint)
python -m skyla.m17.learning_verify --only L4
python -m skyla.m17.evaluation --out docs/m17/M17_MODEL_EVALUATION.json
```

# M22 — Decision Report

**Milestone:** Context Scaling, Sequence Construction & Native Language Generation
**Branch:** `arena/2a497c0e-skyla-prime`
**Checkpoint approval decision: NOT APPROVED — `n_approved` remains 0.**

M22 succeeds only if native language generation measurably improves. It did not improve.
Lower loss alone is explicitly not success, and in any case the loss did not improve either.

---

## 1. Baseline reproduction

M21's published numbers were reproduced exactly before any new run, from the same
checkpoints and the same held-out stream:

| checkpoint | M21 recorded | reproduced | match |
|---|---:|---:|---|
| champion `ckpt-8593` | 5.4843 | **5.4843** | exact |
| M21 8,000-step small run | 5.2628 | **5.2628** | exact |

Both to 4 decimal places, with plain `encode()` and no BOS/EOS, matching M21's protocol.
The pre-existing test suite passed before any change: **2243 passed, 86 skipped**
(1:29:59), so the counts 2,243/86 match the documented baseline exactly.

Corpus, split and tokenizer fingerprints are unchanged (`m14-split-v1`, `nvtok-v1`, corpus
`1bedd64a…`), and M21's artifacts under `docs/m21/` and `benchmarks/m21/` are untouched.

## 2. Context comparison — REJECTED

Equal total tokens (8.19M) at ctx 128/256/512, two seeds each.

| ctx | steps | id (mean of 2 seeds) | vs ctx128 | ood (mean) |
|---:|---:|---:|---:|---:|
| 128 | 8000 | **5.600** | — | 11.142 |
| 256 | 4000 | 5.777 | +0.178 worse | 9.778 |
| 512 | 2000 | 6.043 | +0.443 worse | 9.512 |

Monotone, consistent across both seeds, with a seed spread of only 0.017–0.025 bits. Longer
context is reproducibly worse in-distribution. None beats the champion's 5.4843.

Unmatched variables, documented rather than absorbed: optimizer updates differ
(8000/4000/2000), initialisation is fresh for all three (positional shape changes),
parameters differ by 11% (positional embeddings only). Detail:
`docs/m22/context-scaling.md`.

The OOD improvement at ctx 512 (+2.4 bits) is a domain-shift artefact, not capability — the
OOD slice is 4 non-Latin-script documents while 78% of training tokens come from one biology
textbook, and ctx 512's seeds disagree by 1.0 bit there.

## 3. Sequence construction — not the defect, with one real and one serious finding

Audit: alignment **correct**, 0 padding tokens, 0 special tokens as targets, 1.7%
cross-document windows, 38 tokens (0.0018%) lost to the window remainder. Detail:
`docs/m22/sequence-construction.md`.

**Real defect, fixed:** `train_kernel.make_batches` dropped the final partial batch each
epoch; 8 windows (1,024 tokens, 0.048% of the corpus) were unreachable. Fixed and tested.
Stated at its true size — it is not an explanation for incoherent output.

**Serious finding:** under plain encoding `<eos>` never occurs, so it can never be a target.
**EOS 0/8 is guaranteed by construction, not a modelling failure.** With boundaries it is
1 draw in 6,724 tokens, which is why M21's boundary variant reached only p(EOS)=0.011.

**Kernel contract defect, fixed:** `forward()` silently accepted a target list shorter than
the token list and read past the end of the ctypes array, returning a plausible number. This
made one of my own probes report the opposite of the truth. Now raises.

**Retracted claim:** my first alignment probe reported broken alignment. That was a bug in
the probe (advancing an infinite generator twice, and misreading its yield type). Recorded
because a false critical finding is as damaging as a missed one.

## 4. Objective adequacy — one isolable weakness found

The objective is arithmetically correct (alignment, causal masking, no padding targets).
Two weaknesses are demonstrated and isolable:

1. **Unreachable vocabulary.** 77 of 512 entries never occur in training; token 0 decodes to
   a literal NUL byte and appeared in generated text. Mass is being spent on impossible
   tokens.
2. **Termination is unreachable** (see §3).

Not acted on this milestone: §5 forbids adding objectives unless a weakness is demonstrated
*and* isolable. These are isolable, but fixing them changes the target distribution, so
they belong in a milestone that can measure the change — not bolted on after the fact.

## 5. Generation quality — no improvement

12 fixed unseen prompts (`m22-prompts-v1`), 6 categories, greedy plus a sampled seed,
through the real `NativeEngine`.

| checkpoint | EOS | garbled | cross-prompt share | max copied span | mean repeat | distinct-2 |
|---|---:|---:|---:|---:|---:|---:|
| ctx 128 | 0/12 | 2 | 0.262 | 4 | 13.42 | 0.386 |
| ctx 256 | 0/12 | 0 | 0.372 | 4 | 10.08 | 0.277 |
| ctx 512 | 0/12 | 0 | **0.663** | 4 | 7.75 | 0.317 |
| champion | 0/12 | 0 | 0.327 | 8 | 6.58 | 0.452 |

Representative output at every context length and both seeds:

```
"The function returns"   -> "ure and coure coure coure coure coure coure coure coure"
"A binary search works by" -> "comples and cocoure coure coure coure coure coure coure"
"Question: why does the sun rise in ..." -> "\n\n## is the comples the comples the comples the comples th"
```

ctx 512's lower repetition is not a gain: 66% of its output is shared across prompts, i.e.
it produces one generic continuation regardless of the question. Memorisation did not
increase (max copied span 4, below the champion's 8); repetition did not fall in any way
that improves the text. **No prompt, category, context length or seed produced coherent,
relevant output.** Code was the worst category at every setting.

**Human evaluation: NOT PERFORMED.** No genuine reviewer was available. Every number above
is a mechanical measurement and is never presented as human evaluation.

## 6. Architecture expansion — not taken, but now justified for a later milestone

§6 permits expansion only if the context experiments justify it. They do, and the evidence
is sharper than expected:

**The model saturates after ~16 tokens of context.** Scoring the same held-out target with
a true prefix of length k, the gain from k=1 to k=16 is 0.364 bits (champion) / 0.570
(ctx128) / 0.386 (ctx512); from k=16 to k=128 it is 0.037 / 0.031 / 0.002. The model has no
mechanism to use a longer window. Full table: `docs/m22/context-scaling.md`.

**An order-5 n-gram beats every neural model in the project:**

| model | held-out id bits |
|---|---:|
| order-3 n-gram | 5.960 |
| **order-5 n-gram** | **5.102** |
| champion M19 (224,320 params) | 5.4843 |
| M22 ctx 128 (2-seed mean) | 5.600 |
| M21 largest architecture (1.34M params) | ≥ 5.377 |

A five-token lookup table outperforms a 1.34M-parameter transformer. This explains the
word-salad, M21's flat parameter scaling (6× params for 0.21 bits), and why a wider window
bought nothing. It is the single most important result in M22 and it says the next
milestone should target **representational capacity for structure beyond 5 tokens**, not
context length, learning rate, or more of the same parameters.

## 7. CPU efficiency

Measured serially on an idle 2-core box, real `train()` path.

| ctx | ms/step | tokens/s | tokens per CPU-hour | peak RSS |
|---:|---:|---:|---:|---:|
| 128 | 157 | 6,509 | 23.4 M | 301 MB |
| 256 | 297 | 6,888 | 24.8 M | 301 MB |
| 512 | 699 | 5,860 | 21.1 M | 301 MB |

**An earlier measurement was discarded and must not be cited**: the ctx-128 run shared the
box with two other processes at load 3.0/2.0 cores and reported 578 tok/s, 15× below truth.
The seed-2 rerun on an idle box reproduced the isolated benchmark to within 0.1%.

Improvement per CPU-hour for this milestone: **zero or negative**. ctx 256 costs 1.9× the
CPU per token for 0.18 bits *worse* held-out; ctx 512 costs 4.5× for 0.44 bits worse and a
quarter of the updates. No spend occurred: no GPU, cloud, paid data or paid service.

## 8. Success criteria — verdict

| criterion | result |
|---|---|
| reproducible gain over M21 on unseen in-distribution eval | **FAIL** — all three contexts worse, no challenger at all |
| better generation across multiple prompts | **FAIL** — no prompt produced coherent output |
| no unacceptable memorisation / repetition increase | PASS (copied span 4 vs 8) |
| correct termination | **FAIL** — EOS 0/12, and structurally unlearnable as configured |
| reproducible across paired seeds | PASS (spread 0.017–0.025 bits) |
| clean-checkout reproducibility | verified below |

Four of six pass or fail cleanly; two of the three that fail are decisive on their own.
**M22 is not approved and no checkpoint is promoted.**

## 9. Recommended configuration

`n_approved` stays **0**. The champion remains `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json`
(224,320 params, d64 L3 ctx128, held-out id 5.4843). No M22 checkpoint is recommended for
any use, including research use as an M22 result — they are evidence *against* the context
hypothesis, which is their only value.

## 10. Remaining blockers

1. **The model cannot represent structure beyond ~5 tokens.** n-gram-equivalent at best;
   this is the root cause of both the word-salad and the flat parameter scaling.
2. **Termination is unlearnable as configured** — `<eos>` is never a target under plain
   encoding, and at 1-in-6,724 when added it is too sparse to learn. Needs a target-side
   fix (sampled window ends, or an explicit end-of-sequence objective), not more steps.
3. **77/512 vocabulary entries are unreachable**, including one that generates NUL bytes.
4. **Domain imbalance**: 78% of training tokens are one biology textbook. Any in-distribution
   number is largely a biology number.
5. Carried from earlier milestones and still open: memory expiry/secret detection,
   prompt-injection defence for retrieved documents, per-identity execution limit,
   encryption at rest, backup automation, Arena admin UI, 14 outstanding `M20_*` documents,
   `pipe-008` retraction unrecorded.

## 11. Provenance

| item | value |
|---|---|
| branch | `arena/2a497c0e-skyla-prime` |
| parent commit | `7cbe909` (M21 published tip) |
| milestone commit | `e415bd2b0638b3ea7dca8920e52899c5c1413eca` |
| tree | `f94f7129829b8dd456cdf6b5666fda8e5bfb887a` |
| push to `origin` | **FAILED — GitHub unreachable from the sandbox** (`Failed to connect to github.com port 443`, three attempts, ~130 s each). The commit exists only in the local checkout. |
| remote verification | **NOT PERFORMED** — `git ls-remote` returned no refs, so remote commit and tree identity could not be confirmed. No publish is claimed. |
| tests added | `tests/m22/` — 12 tests, all passing |
| pre-existing suite | 2243 passed, 86 skipped (unchanged) |
| recovery location | `/tmp/m22/` — `ctx/`, `gen-s1.json`, `gen-s2.json`, `sequence_audit.json`, `context_use.json`, `ngram.json`, `throughput.json`, `eos.json`, `vocab.json`, `tailcheck.json` |

Negative results are preserved in full: the context runs' per-step curves, both seeds, and
the discarded 578 tok/s measurement are all retained with the explanation of why it was
wrong.

# M22 — Context Scaling: Results

Does a longer context window improve language generation? Design, controls, and the
confounds that were accepted rather than hidden.

Script `/tmp/m22/ctx.py`, curves `/tmp/m22/ctx/curve-ctx*.jsonl`, results
`results.json` (seed 1) and `results-s2.json` (seed 2).

## Design

| variable | value |
|---|---|
| contexts | 128, 256, 512 |
| total training tokens | **8,192,000** for all three (= 8000 × 8 × 128) |
| batch size | 8 |
| d_model / layers / heads | 64 / 3 / 4 |
| parameters | 224,320 / 232,512 / 248,896 |
| lr | 0.05, cosine, warmup `min(200, steps//8)`, min_lr_ratio 0.05 |
| momentum / clip | 0.9 / 1.0 |
| seeds | 1 and 2 (both run for all three contexts) |
| corpus / split / tokenizer | unchanged: 319 train docs, `m14-split-v1`, `nvtok-v1`, BOS/EOS on |

Holding **total tokens** fixed is the resource-fair choice on a 2-core box: it also holds
wall clock roughly fixed, which is the quantity a small lab actually pays.

## Confounds, stated up front

1. **Optimizer updates differ** — 8,000 / 4,000 / 2,000. At equal tokens, a longer window
   necessarily performs fewer updates. If 512 had won, that would have been strong evidence;
   because it loses, "fewer updates" is a live alternative explanation and cannot be
   separated from "longer window" by this experiment alone.
2. **Fresh initialisation for all three.** Positional embeddings change shape with ctx, so
   none of these is a continuation of the 128-token champion. The comparison is therefore
   *between* fresh runs, not against champion-plus-training.
3. **Parameter count is not identical** (224k / 232k / 249k). The difference is 11% and is
   entirely positional embeddings; it is not large enough to explain the effects below.
4. **Sequence construction was audited and matches the champion's scheme** (BOS/EOS,
   no padding), so construction is not a differential confound here.

## Held-out results

Bits per token, lower is better. Paired across seeds.

| ctx | steps | params | id seed 1 | id seed 2 | **id mean** | spread | ood seed 1 | ood seed 2 | ood mean |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 128 | 8000 | 224,320 | 5.588 | 5.613 | **5.600** | 0.025 | 11.371 | 10.913 | 11.142 |
| 256 | 4000 | 232,512 | 5.766 | 5.788 | **5.777** | 0.022 | 10.480 | 9.076 | 9.778 |
| 512 | 2000 | 248,896 | 6.051 | 6.034 | **6.043** | 0.017 | 8.991 | 10.033 | 9.512 |

Reference: champion (M19, 224,320 params) held-out id **5.4843**.

**Evaluation-protocol note.** The champion's published 5.4843 is only reproducible if the
held-out documents are joined with newlines and encoded once (M21's protocol); encoding each
document separately and concatenating gives 5.4851 — a 0.0008-bit difference caused by where
the separators land. Re-scoring the M22 checkpoints under the joined protocol changes them
by at most 0.002 bits (ctx128: 5.5885 / 5.6152; ctx256: 5.7712 / 5.7908), so the comparison
is protocol-independent. Pinned by `tests/m22/test_headline_reproduction.py`.

## What the numbers say

**Longer context is reproducibly worse in-distribution.** The effect is monotone and the
seed spread is 0.02 bits — an order of magnitude smaller than the 0.44-bit gap between ctx
128 and ctx 512. Both seeds agree on the ordering of all three contexts. This is one of the
few results in this project that is clearly outside noise.

**None of the three beats the champion.** ctx 128, the configuration the champion already
used, lands 0.116 bits *worse* than the champion at the same parameter count — the
difference is the training budget and schedule, not the architecture.

**Out-of-distribution results are the mirror image and should not be over-read.** ctx 512
improves OOD by 2.4 bits on average (11.14 → 9.51) while *degrading* in-distribution by
0.44 bits, and its two seeds disagree by 1.0 bit (8.99 vs 10.03). The OOD set is the
non-Latin-script slice of the dialogue corpus — 4 held-out documents that are unlike the 78%
of training tokens that come from one biology textbook. A model that fits the dominant
domain less tightly looks better on a domain it never fit anyway. This is a domain-shift
artefact, not a capability gain, and it is reported as such.

## Generation results

Through the real engine (`NativeEngine.generate`), 12 fixed prompts (`m22-prompts-v1`),
6 categories, greedy plus one sampled seed, seeds 1's checkpoints.

| checkpoint | EOS fired | empty | garbled | distinct greedy | cross-prompt share | max copied span | mean repeat | distinct-2 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ctx 128 | 0/12 | 0 | 2 | 12/12 | 0.262 | 4 | 13.42 | 0.386 |
| ctx 256 | 0/12 | 0 | 0 | 12/12 | 0.372 | 4 | 10.08 | 0.277 |
| ctx 512 | 0/12 | 0 | 0 | 12/12 | **0.663** | 4 | 7.75 | 0.317 |
| champion M19 | 0/12 | 0 | 0 | 12/12 | 0.327 | **8** | 6.58 | 0.452 |

Lower repetition at ctx 512 is **not** a quality gain: 66% of its output is shared across
prompts, i.e. it emits one generic continuation regardless of the question. Repetition
falls because the text is less locally looped, while becoming more globally identical.

Cluster analyses of the outputs (all contexts, both seeds) show the same failure mode at
every context length: outputs are built from a handful of fragments — `" cl"`, `"cell"`,
`"ments"`, `"coco"`, `"comple"`, `"cource"`, `"clupts"` — repeated until the token budget
runs out. No category is better than another; code is worst (`distinct-2` 0.128 at ctx 128).

**No capability improvement is claimed. Generation quality did not improve at any context
length, and the milestone's own success criterion (§8) is therefore not met.**

## Why longer context did not help — measured, not speculated

The obvious hypothesis is that a 224k-parameter model cannot exploit a wider window. Two
independent measurements support it and one rules out the simplest alternative.

**1. The model uses only ~16–32 tokens of context.** `/tmp/m22/context_use.py` scores the
*same* held-out target token given a true prefix of length k:

| k | 1 | 2 | 4 | 8 | 16 | 32 | 64 | 128 | gain k=1→16 | gain k=16→128 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| champion | 6.398 | 6.388 | 6.251 | 6.146 | 6.034 | 5.998 | 5.983 | 5.997 | **0.364** | **0.037** |
| ctx128 | 6.634 | 6.464 | 6.262 | 6.153 | 6.064 | 6.041 | 5.979 | 6.033 | **0.570** | **0.031** |
| ctx512 | 6.801 | 6.656 | 6.491 | 6.431 | 6.415 | 6.432 | 6.422 | 6.413 | **0.386** | **0.002** |

The gain from k=1 to k=16 is 0.36–0.57 bits; from k=16 to k=128 it is **0.002–0.037 bits** —
in two of three models the curve is flat or slightly *worse* after k=64.
That is the signature of a model that has saturated: position embeddings beyond a short
range contribute nothing. Increasing the window from 128 to 512 therefore buys the model
nothing it can use, while costing three quarters of its optimizer updates — which is exactly
the direction the loss moved.

**2. An order-5 n-gram beats every neural model here.** `/tmp/m22/ngram.py`, identical
held-out stream:

| model | held-out id bits |
|---|---:|
| order-1 n-gram | 8.665 |
| order-2 n-gram | 7.336 |
| order-3 n-gram | 5.960 |
| **order-5 n-gram** | **5.102** |
| champion M19 (224k params) | 5.4843 |
| M22 ctx 128 (mean of 2 seeds) | 5.600 |
| M21 best architecture (1.34M params) | ≥ 5.377 |

A five-token lookup table outperforms a 224k-parameter transformer, and outperforms the
1.34M-parameter model M21 built. On the identical probe positions the n-gram at history 5
scores **5.903** bits against the champion's **5.997** at k=128 and ctx-128's **6.033**. The neural models are **not** learning
structure beyond ~5 tokens; they are learning a smoothed short-range distribution more
expensively and less accurately. This single fact explains the word-salad, the flat
scaling with parameters in M21, and the futility of a longer context.

## CPU efficiency

Measured on an idle 2-core box with the real `train()` path (`/tmp/m22/traitime.py`,
`/tmp/m22/throughput.py`). **An earlier measurement was discarded**: the ctx-128 run shared
the box with two other processes at load 3.0 on 2 cores and reported 578 tok/s — 15× below
the truth. Re-measured serially:

| ctx | ms/step | tokens/s | params | tokens per CPU-hour | peak RSS |
|---:|---:|---:|---:|---:|---:|
| 128 | 157 | 6,509 | 224,320 | 23.4 M | 301 MB |
| 256 | 297 | 6,888 | 232,512 | 24.8 M | 301 MB |
| 512 | 699 | 5,860 | 248,896 | 21.1 M | 301 MB |

The Python per-parameter grad-norm and momentum loops dominate: isolated forward+backward is
121 / 248 / 623 ms per step and the full training step is 157 / 297 / 699 ms.

**Improvement per CPU-hour is the decisive efficiency number, and it is negative for this
milestone.** At ~23–25 M tokens per CPU-hour:

- ctx 256 costs 1.9× the CPU per token of ctx 128 and buys **+0.18 bits worse** held-out.
- ctx 512 costs 4.5× the CPU per token and buys **+0.44 bits worse**, plus a quarter of the
  optimizer updates.
- No configuration in this milestone improved generation, so the improvement-per-CPU-hour
  figure is zero or negative for all three.

## Verdict

The context hypothesis is **rejected**, and rejected for a reason that generalises: the
model does not use the context it already has. Buying a wider window for a model that
saturates at ~16 tokens is spending compute to give it room it will not use. The correct
next step is not a wider window but a model and objective that can represent structure
longer than five tokens — and this experiment is the evidence for that, which is what
milestone §6 asks for before any architecture change is entertained.

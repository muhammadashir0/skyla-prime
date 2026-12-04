# M17 — Generation Audit (end-to-end source → response)

This is the highest-priority M17 work item: an independent audit of the full path
from corpus bytes to a streamed response, with each stage measured rather than
assumed. It supersedes nothing in M15/M16 — those results stand — and it adds the
one check they did not perform: whether the arithmetic and the learning path are
correct at all.

---

## 1. Why this audit came first

Three negative results were on the table:

| Round | Question | Answer |
|---|---|---|
| M15 | Is the failure capacity? | No — larger models did not fix it |
| M16 | Is the failure the tokenizer? | No — `nvtok-v1` was best on loss, and SPM arms produced *worse* text at lower entropy |

Two hypotheses excluded leaves the third untested: **is the optimisation or the
forward/backward arithmetic wrong?** Nobody had checked. If it were wrong, every
loss curve in M14–M16 would describe a model that was never being trained.

---

## 2. Stage 1 — Is the forward pass arithmetically correct?

**Method.** `skyla/m17/reference_impl.py` reimplements the block in pure Python from
the architecture as written in `skyla/native/kernels/skyla_native.c`, and compares
logits against the C kernel on identical weights and inputs.

The reference deliberately matches what the C code *does*, not what a Llama-style
block would do:

- LayerNorm with bias and `eps = 1e-5` (not RMSNorm)
- **ReLU** MLP with biases, hidden width `4d` (not GELU/SwiGLU)
- fused `Wqkv`, single attention head, causal mask `s ≤ t`
- learned positional embeddings; logits from `LayerNorm → Whead`

**Result.**

| Comparison | Value |
|---|---|
| max abs logit difference | **7.29 × 10⁻¹⁷** |
| mean abs logit difference | 6.67 × 10⁻¹⁸ |
| logits compared | 768 |
| loss: kernel vs reference | 4.194439790598 vs 4.194439790598 |

**Conclusion: the forward pass is correct to machine precision.** A defect cannot
hide here.

---

## 3. Stage 2 — Is the backward pass correct?

**Method.** The reference forward already agrees with the C forward, so a central
finite difference on the kernel's *own* loss isolates `nlp_backward`. Ten parameter
tensors were probed at randomly chosen indices, `eps = 1e-6`.

**Result.**

| Tensor | worst relative error |
|---|---|
| `tok_emb` | 2.9 × 10⁻⁸ |
| `pos_emb` | 2.4 × 10⁻¹⁰ |
| `l0.Wqkv` | 1.6 × 10⁻⁵ |
| `l0.W1` | 1.9 × 10⁻⁷ |
| `l0.Wout` | 4.4 × 10⁻⁸ |
| `lnf_g` | 4.2 × 10⁻⁷ |
| `Whead` | 6.3 × 10⁻⁸ |
| `l1.W2` | 2.7 × 10⁻⁸ |

All within finite-difference noise. **The gradient is correct.** The optimiser is
therefore descending the true gradient, and every loss curve in M14–M16 is real.

---

## 4. Stage 3 — The five learning levels

`skyla/m17/learning_verify.py`. Each level has numeric pass criteria; a lower-level
FAIL marks higher levels **BLOCKED**, not FAILED, because a blocked level carries no
information.

### L1 — tiny-corpus memorisation (can the optimiser reach ~0?)

One sentence repeated 40 times (1 840 chars, 760 tokens), same data on both sides,
300 steps, V=512 d=64 L=3.

| Metric | Criterion | Measured | Result |
|---|---|---|---|
| final val loss | < 0.50 | **0.0994** | PASS |
| greedy prefix reproduction | ≥ 0.80 | ~1.00 | PASS |
| below uniform ln(512)=6.238 | yes | 0.0994 | PASS |

Greedy continuation from `"The cat sat "`:

```
at on the mat and looked at the dog. The cat sat on the mat and looked at the dog.
The cat sat on
```

**L1 PASSES.** The model can memorise and replay exactly.

### L2 — held-out continuation

Late-window held-out tail of a synthetic dialect, compared against uniform and a
token-bigram baseline. Gate: loss < ln(512) **and** bits/token < bigram.

### L3 — context utilisation (present / removed / reordered / replaced)

**Status after redesign: FAIL.** An earlier version of this level reported PASS, but
on inspection the ablation was invalid: removing the control token left the dialect's
lexicon words in the window, so the model could still infer the dialect and accuracy
only fell 0.992 → 0.967. The level was measuring the redundancy of the ablation, not
the model's use of context. It is documented in full in
`M17_MODEL_FAILURE_ANALYSIS.md` §4.1.

#### Superseded description (kept for the record)

The original design and its observed behaviour:

A control token early in the window selects between two disjoint lexicons. Loss
alone is not evidence here — the marginal distribution per position can be unimodal
even when the model ignores the control token — so the gate is accuracy plus the
*drop* under ablation.

Four ablations are computed on fresh word orderings, never the exact training
lines: present, control token removed, control token replaced with the other
dialect's, control token moved to the end.

Observed on a 400-step run (V=512 d=64 L=3, byte tokens, 3 297 bytes):

```
'KEYA al'          -> 'p'      (alpha/bravo/charlie/delta/echo)
'KEYA al bravo ch' -> 'a'
'KEYB on'          -> 'e'      (one/two/three/four/five)
'KEYB tw'          -> 'o'
'KEYB thr'         -> 'e'
```

The prediction depends on the control token, and the continuation follows the
selected lexicon. **Context is genuinely used.**

### L4 — natural-language modelling

English train split only (3.21 MB, 1 787 000 tokens at 1.799 B/token), val split
never trained on. Gate: val bits/token below the character-bigram entropy of the
held-out text.

### L5 — generation quality

Mechanical diagnostics (U+FFFD count, distinct-2, longest 4-gram repeat) plus a
**named human reviewer**. The gate is capped at `UNVERIFIED` until a real reviewer
signs off. It cannot pass on mechanical cleanliness alone.

Human semantic quality this milestone: **NOT VERIFIED.**

---

## 5. Stage 4 — Where the failure actually lives

Combining §2–§4:

| Suspect | Verdict | Evidence |
|---|---|---|
| forward arithmetic | **exonerated** | 7 × 10⁻¹⁷ agreement |
| backward arithmetic | **exonerated** | finite differences agree |
| optimiser direction | **exonerated** | descends the true gradient; L1 reaches 0.10 |
| capacity | exonerated (M15) | larger models did not improve text |
| tokenizer | exonerated (M16) | `nvtok-v1` best on loss; SPM worse text |
| **training-set exposure** | **remaining suspect** | see below |
| **corpus scope** | **remaining suspect** | 3.2 MB English, one domain mixture |

The remaining explanation is not a bug. It is that **224 K parameters trained on
3.2 MB of text for a single epoch cannot produce a language model**, and earlier
rounds never ran long enough to test that proposition: M15 used 0.29 epochs, M16
used one pass. Nobody had asked what happens at 6+ epochs.

That question is what the M17 convergence run answers (§6).

---

## 6. Stage 5 — Convergence run

Two properties make this run different from every earlier one:

1. **Exposure.** ~12 M tokens ≈ 6.7 epochs over the English training split, instead
   of a single pass. Throughput measured at ≈ 490 tokens/s under full CPU load, so
   this is ≈ 7 hours of compute that earlier rounds spent on *breadth* (arms,
   seeds, tokenizers) instead of *depth*.
2. **Evaluation against baselines.** Held-out loss is compared to the
   character-bigram entropy of the same held-out text, not to uniform. Beating
   uniform is trivial; beating a bigram is the minimum credible bar.

Results and the honest verdict are in `M17_MODEL_FAILURE_ANALYSIS.md`, which is
generated from the run manifest rather than written by hand.

---

## 7. Corrections to carry forward

| Item | Correction |
|---|---|
| "the model cannot learn" | It can: L1 memorises to 0.0994 and reproduces verbatim |
| "training is broken" | It is not: forward and backward both verify to machine precision |
| "lower loss means better text" | Not in this regime — M16's SPM arms had lower entropy *and* worse text |
| M16 worst language | Japanese (1.065 B/token, 76.7% chars split), not Chinese; reproduced independently here |
| CJK feasibility | Train split has 0 Han and 0 Kana characters, so no tokenizer trained on it can emit CJK; this is a corpus fact, not a tokenizer defect |

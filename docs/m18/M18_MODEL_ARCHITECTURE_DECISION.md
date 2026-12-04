# M18 Model Architecture Decision

**Decision status:** PROPOSED, not adopted. Nothing in this document changes the
running system. The current implementation keeps serving until a replacement passes
the gates in §7.

**One-line answer:** keep the dense decoder-only transformer, and fix the things that
are measurably broken (position encoding, tokenizer efficiency, data volume) before
considering any change of family. At 224,320 parameters and 3.38 MB of data, MoE,
sparse attention and long-context variants are not merely unjustified — they are
unmeasurable in this environment.

---

## 1. What we are actually choosing between

The brief lists eleven families. Before comparing them it is worth writing down the
constraint that dominates every comparison, because it eliminates most of the list
on arithmetic grounds alone.

| Quantity | Value | Source |
|---|---|---|
| Parameters, current model | 224,320 | `benchmarks/m17/runs/lvl4-english/run.json` |
| Unique training tokens | 2,144,294 | `docs/m17/M17_TRAINING_DATA_MANIFEST.json` |
| Train tokens / parameter | **9.6** | 2,144,294 ÷ 224,320 |
| Compute per token | 6·N FLOPs | Kaplan et al. 2020, arXiv:2001.08361 |
| Total training FLOPs (1 epoch) | ≈ 2.9 × 10⁹ | 6 × 224,320 × 2,144,294 |
| Measured throughput | 3,950 tok/s | volume study, §"runtime" |
| Peak RSS | 141 MB | volume study |
| vCPUs / RAM | 2 / 3.9 GB | M18 baseline manifest |

The current model is at **9.6 tokens per parameter**. The compute-optimal ratio from
Chinchilla is ≈20, and anything from ~20 upward is *deliberately* over-trained for
inference economics. So the model is under-trained on data by roughly 2× even against
the cheapest published reference point. Every architecture that increases parameters
moves it further from the optimum on the axis that is already the binding constraint.

---

## 2. Primary sources, with dates and the exact claim each one supports

Only primary sources are cited. Where a widely repeated number is *not* in the paper,
that is stated.

### S1 — Kaplan et al., "Scaling Laws for Neural Language Models"
- URL: https://arxiv.org/abs/2001.08361
- Published: **23 January 2020**
- Exact claim used: loss follows power laws in model size N, dataset size D and
  compute C, and `C ≈ 6·N·D` FLOPs for a dense transformer forward+backward pass.
- What it does **not** say: it does not give a tokens-per-parameter ratio. The
  "N ∝ C^0.73" allocation is from this paper and was later superseded.

### S2 — Hoffmann et al., "Training Compute-Optimal Large Language Models"
- URL: https://arxiv.org/abs/2203.15556
- Published: **29 March 2022**
- Exact claims used: trained 400+ models from 70M to 16B parameters on 5B–500B
  tokens; fitted exponents α≈0.339, β≈0.285; compute-optimal allocation
  `N_opt ∝ C^a`, `D_opt ∝ C^b` with a≈0.50 and b≈0.50 (Table 2, approach 1), giving
  D/N in the range 17–22 at the studied budgets. Chinchilla itself: 70B parameters,
  1.4T tokens. Notes that Kaplan's allocation was biased by a learning-rate schedule
  that under-trained small models — a schedule artefact, not a wrong power law.
- **Caveat that matters here:** the fit assumes each token is seen once. It does not
  describe repeated epochs.

### S3 — Muennighoff et al., "Scaling Data-Constrained Language Models"
- URL: https://arxiv.org/abs/2305.16264
- Published: **25 May 2023** (v1); NeurIPS 2023 Outstanding Paper Runner-up
- Exact claims used: with constrained data at fixed compute, **up to ~4 epochs of
  repeated data produce negligible loss change relative to unique data**; a fitted
  repetition decay constant `R*_D ≈ 15` corresponds to ~16 epochs; beyond that the
  marginal value of repetition decays to zero. The 8.7B model trained for 4 epochs on
  44B unique tokens finished with **0.5% higher validation loss** than the 1-epoch
  model over 178B unique tokens.
- **Caveat:** empirical fit on GPT-2-style transformers and C4-style data; the form
  assumes loss plateaus rather than degrades; fitted on 182 samples.

### S4 — Su et al., "RoFormer: Enhanced Transformer with Rotary Position Embedding"
- URL: https://arxiv.org/abs/2104.09864
- Published: **20 April 2021**
- Exact claim used: rotary position embedding (RoPE) encodes position by rotating
  query/key pairs, giving relative-position behaviour that extrapolates better than
  learned absolute embeddings in the paper's experiments.
- Relevance: our model uses learned absolute position embeddings, which cannot
  represent positions beyond the trained context at all. This is a concrete,
  low-cost candidate fix — see §6.

### S5 — Shazeer, "Fast Transformer Decoding: One Write-Head is All You Need" (MQA)
- URL: https://arxiv.org/abs/1911.02150
- Published: **6 November 2019**
- Exact claim used: sharing a single key/value head across all query heads reduces
  incremental-decoding memory bandwidth proportionally, with small quality impact in
  the paper's translation experiments.

### S6 — Ainslie et al., "GQA: Training Generalized Multi-Query Transformer Models
from Multi-Head Checkpoints"
- URL: https://arxiv.org/abs/2305.13245
- Published: **22 May 2023**
- Exact claim used: grouped-query attention interpolates between MHA and MQA, and an
  uptrained MHA checkpoint recovers most of MHA quality at MQA-like speed (the paper
  reports uptraining with ~5% of original pretraining compute).

### S7 — Fedus et al., "Switch Transformers: Scaling to Trillion Parameter Models
with Simple and Efficient Sparsity"
- URL: https://arxiv.org/abs/2101.03961
- Published: **11 January 2021**
- Exact claim used: a sparse mixture-of-experts layer with top-1 routing reaches the
  quality of a much larger dense model at a fraction of the FLOPs per token, but
  requires substantially more accelerator memory because all expert parameters must
  be resident.

### S8 — Dao et al., "FlashAttention: Fast and Memory-Efficient Exact Attention with
IO-Awareness"
- URL: https://arxiv.org/abs/2205.14135
- Published: **27 May 2022**
- Exact claim used: attention can be computed exactly with memory linear in sequence
  length by tiling to on-chip SRAM. It is an *IO* optimisation; it does not change
  the asymptotic FLOP count.

### S9 — Zhang & Sennrich, "Root Mean Square Layer Normalization"
- URL: https://arxiv.org/abs/1910.07467
- Published: **16 October 2019**
- Exact claim used: RMSNorm matches or improves LayerNorm quality while being cheaper,
  because it drops mean-centering and the bias term.

### S10 — Bahdanau et al. / Vaswani et al., "Attention Is All You Need"
- URL: https://arxiv.org/abs/1706.03762
- Published: **12 June 2017**
- Exact claim used: the decoder-only transformer with causal masking is the reference
  architecture; this is what SKYLA already implements.

---

## 3. Comparison

Scored against the only thing that matters at this scale: **can we measure a
difference with 2 vCPUs, 3.9 GB and 3.38 MB of data?**

"Measurable here" is the deciding column. A technique that cannot be distinguished
from noise on this hardware is not a candidate for adoption, regardless of its merits
at 70B.

| Family | Quality potential | Stability | Params | Active params | Train memory | Inference | Serving complexity | Scaling suitability | **Measurable in this env?** |
|---|---|---|---|---|---|---|---|---|---|
| **Dense decoder-only (current)** | baseline | good | 224k | 224k | 141 MB | 3,950 tok/s | none | standard | **yes** |
| MoE / sparse activation | + at fixed FLOPs | routing instability, load-balance loss | ×k experts | small | all experts resident → ≥k× | needs expert routing | high | good at ≥10B | **no** — one expert exceeds RAM |
| GQA | ≈MHA at lower KV | good | same | same | slightly less KV | less KV bandwidth | low | good | **no** — 4 heads total; no KV head to share |
| MQA | slightly below MHA | good | same | same | least KV | least KV bandwidth | low | good for serving | **no** — decode already 4 ms/token |
| MHA (current) | — | — | — | — | — | — | — | — | — |
| Long-context / efficient attention | + beyond 128 tok | good | same | same | O(T) vs O(T²) | O(T) | medium | good | **no** — context is 128; T² is 16k, trivial |
| RoPE | + extrapolation | good | same | same | same | same | none | good | **yes** — cheap, testable |
| RMSNorm | ≈LN, cheaper | good | same | same | same | same | none | standard | **yes** — cheap, testable |
| Native multimodal encoders | + new modality | unknown | large | large | large | large | very high | required eventually | **no** — no data, no compute |
| Retrieval / memory | + factual accuracy | needs index | + index | — | + index RAM | + index lookup | high | complementary | **partly** — the knowledge engine already exists |
| Tool use / agent training | + task completion | needs verifier | same | same | same | same | medium | high | **no** — model cannot follow instructions at all |

Reading the table: exactly **two** items are both cheap and measurable now — RoPE and
RMSNorm. Both are small enough to fit in a single study, and one of them (RoPE)
addresses a defect that is currently *structural*: with learned absolute position
embeddings and a 128-token context, the model literally has no embedding for
position 129. That is not a scaling question; it is a design limit that will bite the
moment anyone asks for a longer context.

---

## 4. Why not mixture-of-experts

The temptation is real: MoE is how frontier labs get parameter count without
proportional FLOPs. The arithmetic rules it out here, and it is worth showing the
numbers rather than asserting it.

Switch Transformer (S7) keeps every expert resident. With E experts of the current
size, resident parameters are (roughly) `E × 224k`, and training memory scales with
resident parameters, not active ones. For a *meaningful* MoE — say 8 experts — we
would need ≈1.8M parameters resident. At the measured 141 MB for 224k parameters,
that is on the order of 1 GB of additional state, plus routing buffers, on a 3.9 GB
box that also has to hold the OS and the test suite. It fits, barely. But then:

- Active parameters per token stay near 224k, so **quality would not measurably
  change** — the model is capacity-limited by *data*, not by parameters.
- Load-balancing loss adds a second failure mode to debug with 3.38 MB of data.
- We would be spending the entire remaining memory budget to test a hypothesis that
  the evidence in §5 says is false.

**Verdict: rejected, not deferred.** Revisit only when there is ≥10B parameters of
compute and ≥100B tokens.

## 5. Why not increase capacity at all

The brief forbids increasing parameters without an evidence-backed reason, and the
data supply the evidence:

| Observation | Value | Implication |
|---|---|---|
| Generalisation gap, in distribution | **−0.10 to +0.22 nat** | model is not overfitting; it is not saturating capacity |
| Held-out in-dist kbit/token vs token bigram | 5.668 vs 5.789 | model is *ahead* of a cheap baseline where it has data |
| Held-out OOD | 13.19 bits | failure is total where it has no data |
| Unique tokens per parameter | 9.6 | below the ≈20 compute-optimal ratio |

Adding parameters when train ≈ val in distribution and the model is 2× short on
tokens is the classic error Chinchilla (S2) was written to correct. The correct
intervention is **more unique tokens**, which is a data-acquisition problem, not an
architecture problem.

---

## 6. What we will actually test, in order

Each item is a single-variable change against the frozen baseline, run through
`tools/m18_volume_study.py`-style harnesses with paired seeds, and adopted only if it
beats the baseline by more than seed variance on held-out in-distribution text.

| # | Change | Hypothesis | Cost | Kill criterion |
|---|---|---|---|---|
| 1 | ~~Data volume~~ **DONE** | loss falls with unique bytes; repeated epochs saturate | hours | none — effect measured: diversity −0.06 bits, exposure −1.57 bits |
| 1b | **Learning rate + optimizer** (next) | the curve's level is set by the recipe, not only by step count | ~1 h | no change beyond seed noise at fixed exposure |
| 2 | **RMSNorm** replacing current norm (S9) | equal quality, fewer FLOPs | ~1 h | quality drop > seed variance |
| 3 | **RoPE** replacing learned absolute positions (S4) | enables context > 128; better extrapolation | ~4 h | no gain at 128; *and* no gain at 256 |
| 4 | **Tokenizer efficiency** | 512-token vocab wastes bits on rare pieces | ~1 day | bpb unchanged at equal bytes |
| 5 | Weight decay / dropout | only if #1–#4 leave residual overfitting | ~1 day each | no change beyond seed noise |
| 6 | GQA/MQA | **defer** — needs ≥32 heads to be meaningful | — | — |

Note the ordering: five of six items are cheap and the expensive one is last. That is
deliberate. The M17 report's recommendation (attack overfitting) would have led with
items 5, which are now the *least* supported by evidence.

**The one architecture change with a deadline** is RoPE. The current learned absolute
embeddings make any context extension impossible without retraining from scratch, so
the decision must be taken before the next long-context study, not after it.

---

## 7. Migration path and the rule for replacement

The brief requires that the current implementation is not discarded until a
replacement is tested. Concretely:

1. New architectures are built **beside** the current one, behind a versioned
   architecture identifier. The registry already carries `architecture_version`;
   nothing is overwritten in place.
2. Promotion requires, on held-out in-distribution text with ≥3 paired seeds:
   lower bits/token **and** non-overlapping seed ranges, plus an unchanged or better
   generalisation gap.
3. The six-axis evaluation is re-run and must not regress on any axis.
4. Only then does the default serving path change, and the old checkpoint stays in
   the registry as a rollback target — never deleted.

Until all four hold, the current model remains the served model and this document
remains a proposal.

---

## 8. Deliverable status

| Question | Answer | Evidence grade |
|---|---|---|
| Should SKYLA change architecture family now? | **No** | derived from S2/S3 + measured tokens/param |
| Is the current model overfitting? | **No, not materially** | measured, G-EVAL-4 |
| Is it capacity-limited? | **No; data-limited** | measured |
| Is MoE justified? | **No, at this scale** | arithmetic from S7 + measured RSS |
| Is RoPE justified? | **Yes — structural limit, cheap test** | S4 + current impl |
| Has anything been adopted? | **No** | this is a proposal |

**Nothing here is a verified implementation.** RoPE and RMSNorm are published research
with reference implementations we have not yet run; the data-volume result is a SKYLA
experimental result; MoE/GQA/MQA/long-context verdicts here are reasoned conclusions
from published numbers plus our measured constraints, not experiments we performed.

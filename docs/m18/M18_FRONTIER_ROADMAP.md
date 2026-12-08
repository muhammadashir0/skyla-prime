# M18 Frontier Roadmap

**This document does not claim frontier capability.** SKYLA is a 224,320-parameter
research prototype with a 512-token vocabulary, a 128-token context and 3.38 MB of
training data. It scores 0.00 on factual recall and 0.00 on reasoning. What follows is
a costed, staged path — and an explicit statement of where that path stops being
credible.

---

## 1. Where we actually are

| Dimension | Today | Frontier (public reference points) | Gap |
|---|---|---|---|
| Parameters | 224,320 | 10⁹–10¹² | ~5–7 orders |
| Unique training tokens | 2.14 M | 10¹²–10¹⁴ | ~6–7 orders |
| Context | 128 tokens | 10⁵–10⁷ | ~3–4 orders |
| Vocabulary | 512 | 10⁵–2×10⁵ | ~2–3 orders |
| Languages (scripts) | 7.9 of 12, no CJK | 100+ | large |
| Modalities | text | text, image, audio, video | 3 missing |
| Factual accuracy | 0.00 on our probe | 60–90% on open QA | total |
| Training compute | 2.9 × 10⁹ FLOPs | 10²⁴–10²⁶ | ~15–17 orders |
| Hardware | 2 vCPU | 10⁴–10⁵ accelerators | ~5 orders |

Seven orders of magnitude on data and compute is not a matter of better engineering.
It is a different class of undertaking.

---

## 2. Why the gap exists, stated without euphemism

M17 diagnosed "overfitting". M18 measured and found that diagnosis wrong (see
`M18_GAP_REGISTER.md`, G-EVAL-4). The corrected picture is simpler and harder:

- The model generalises **acceptably** where it has data: held-out in-distribution
  bits/token 5.668 vs token-bigram 5.789, generalisation gap +0.22 nat (and −0.10 in
  the gate's own sampling).
- It fails **completely** where it has no data: 13.19 bits/token on non-Latin dialogue.
- It does not fail because it is too small. It fails because 3.38 MB of text — 74% of
  it biology — cannot teach a language.

There is therefore no architecture trick, regularisation scheme or hyperparameter that
closes this. The next real gain comes from **more and more diverse licensed text**.

---

## 3. The stages

Each stage has an entry condition, a deliverable, a cost, and an exit test. A stage
that fails its exit test does not proceed.

### Stage 1 — Data foundation (current)

| | |
|---|---|
| **Goal** | Turn 3.38 MB into 100 MB–1 GB of clean, licensed, deduplicated, split-verified text |
| **Cost** | $0 compute. Engineering time. Possible licence fees for books (not budgeted — no price invented) |
| **Hardware** | current 2 vCPU |
| **Exit test** | data-volume curve still falling at the largest size; ≥12 scripts present with ≥1% each; no near-duplicate leakage across splits |
| **Note (M18 result)** | loss is still falling but only ~0.34 bits per doubling at 4.7 epochs, so data alone is a weak lever. The *coverage* argument for this stage is now stronger than the *loss* argument. |
| **Blocking risk** | licence review; the corpus is currently 74% one textbook |
| **Gate advanced** | C (data readiness) |

This is the only stage with a defensible cost-benefit today. Everything downstream is
speculative until it completes.

### Stage 2 — Architecture validation at 100 M

| | |
|---|---|
| **Goal** | Confirm the architecture family scales; settle RoPE vs learned positions; test RMSNorm |
| **Cost** | 1× H100 rental, ~$3.5 per final run; **with a 4–6× real-run multiplier, ~$20–50** |
| **Hardware** | 1 GPU, ≥40 GB |
| **Exit test** | loss follows a power law across 10 M → 100 M with ≥3 seeds; padding-invariant at 100 M |
| **Why this size** | 100 M is the smallest scale where scaling behaviour is measurable and a full run costs under $50. It is the cheapest honest test of the architecture. |
| **Gate advanced** | B (architecture) |

### Stage 3 — Capability emergence at 1 B

| | |
|---|---|
| **Goal** | First model that can follow an instruction, answer a fact, and produce coherent text |
| **Cost** | $353 final run; **×4–6 → $1.4k–2.1k**; plus SFT data and human eval |
| **Hardware** | 8× H100, ~11 h |
| **Exit test** | >0 on factual probe; >0 on instruction-following; human review passes |
| **Gate advanced** | A, D, E |

This is the first stage where the product stops being a demonstration. It is also where
the numbers become real money and where the financing question first has substance.

### Stage 4 — Useful assistant at 7 B–30 B

| | |
|---|---|
| **Goal** | A model that is genuinely useful for real tasks in a narrow domain |
| **Cost** | 7 B: $17.3k final run, **$70k–105k programme**. 30 B: $318k final run, **$1.3M–1.9M programme** |
| **Hardware** | 64–512× H100 |
| **Exit test** | competitive on a *published, external* benchmark within a declared category |
| **Gate advanced** | E, F, H |

### Stage 5 — Frontier

| | |
|---|---|
| **Goal** | Frontier-scale capability |
| **Cost** | $274M–$354M for one run; **$10⁸–$10⁹ for a programme** |
| **Hardware** | 10⁴–10⁵ accelerators, 18.8 years of 512-GPU time per run |
| **Exit test** | not applicable — the entry condition is capital that does not exist here |

**Honest statement:** Stage 5 is described so the path is complete, not because it is
reachable. Presenting it as a plan would be dishonest. The frontier is a capital
problem, and this document's own arithmetic says so.

---

## 4. What we deliberately do not do

| Rejected | Why |
|---|---|
| Third-party pretrained weights | prohibited by ownership rules; also makes every downstream claim unattributable |
| Distillation from a frontier model | prohibited; would make "SKYLA" a relabelled product |
| External inference APIs in production | prohibited; capability would belong to the vendor |
| Synthesising data to hit a size target | the 10/30 MB study points are skipped rather than filled; filler corrupts the measurement |
| Increasing parameters before data | measured: model is data-limited, not capacity-limited |
| Adopting MoE/GQA/long-context now | unmeasurable at this scale (see `M18_MODEL_ARCHITECTURE_DECISION.md` §3) |
| Claiming frontier parity from internal Arena | internal leaderboard ≠ external capability |

---

## 5. Gates A–H

Reported separately, as required. Percentages are judgement calls grounded in the
evidence cited; they are not measurements.

| Gate | Question | Status | Evidence | What closes it |
|---|---|---|---|---|
| **A** Research foundation | Is there a working, verified learning system? | **~85%** | 2082 tests pass; gradient checks pass (fwd 7.3e-17, bwd 1.6e-5); L1–L3 pass; **L4 now passes honestly** (5.668 vs 6.167 bigram) | L5 human review; per-axis confidence intervals |
| **B** Architecture | Is the architecture justified and validated at scale? | **~15%** | 224k params, no scaling law measured, learned absolute positions cap context at 128 | Stage 2 |
| **C** Data readiness | Is there enough clean, licensed, split-safe data? | **~12%** | 3.38 MB; 74% biology; no CJK; 0 duplicate groups | Stage 1 |
| **D** Compute readiness | Is there infrastructure for real training? | **~5%** | 2 vCPU, no GPU, 3.95k tok/s | Stage 2 rental |
| **E** Product readiness | Can it be operated and trusted? | **~40%** | UI, streaming, consent, memory, arena exist; but G-ARCH-2, G-SEC-1, G-OPS-1, G-PRIV-1 open; model cannot do most tasks | close the four P1s; Stage 3 model |
| **F** Arena readiness | Can preferences be collected trustworthily? | **~30%** | BT/Elo implemented and validated against closed form; sample-size floors, anti-manipulation, per-category boards absent | G-ARENA-1..4 |
| **G** Frontier feasibility | Is frontier capability reachable? | **~1%** | 7 orders short on data, 15–17 on compute | capital, not engineering |
| **H** Capability claims | Are claims independently supported? | **~10%** | six-axis evaluation exists but is single-seed; factual and reasoning both 0.00; no external benchmark | Stage 3 + independent eval |

**"A written plan is not a working model."** Gates A–F describe an *engineering*
programme that could plausibly be executed. Gate G describes capital this project does
not have. Gate H is the one that matters most for honesty, and it is under 10% because
the model currently cannot do the things a frontier claim would require.

---

## 6. The single most valuable next action

Not a bigger model. Not a GPU.

**Not a bigger model. Not a GPU. Not more data.**

**Sweep the learning rate and optimizer at fixed exposure, on the hardware we already
have.**

Reason: Experiment C showed exposure is the lever and that it is flattening (0.797 →
0.432 → 0.344 bits per doubling). If the curve's *level* is set by the recipe rather than
by step count, a learning-rate change could move the whole curve for **$0** and forty
minutes of CPU. If it cannot, that is also worth knowing before anything is rented.

Data acquisition remains the priority for **coverage** — no training teaches Han from a
corpus that contains none — but M18's own measurement demoted it as a route to lower
loss. Both statements belong here; neither cancels the other.

---

## 7. Timeline realism

| Stage | Engineering time (est.) | Calendar | Confidence |
|---|---|---|---|
| 1 Data foundation | 3–6 months | next | medium — depends on licensing |
| 2 Architecture at 100 M | 2–3 months | +6 mo | high — routine |
| 3 Capability at 1 B | 4–6 months | +12 mo | medium — post-training is the hard part |
| 4 Useful at 7–30 B | 12–18 months | +3 yr | low — needs funding and a team |
| 5 Frontier | not reachable | — | negligible |

These are engineering estimates for a small team. They assume no funding shock and no
staff growth. They are not commitments.

---

## 8. Sources

Architecture and scaling claims cite primary sources listed in
`M18_MODEL_ARCHITECTURE_DECISION.md` §2. Cost and hardware claims cite the dated
sources in `M18_COMPUTE_ROADMAP.md` §9. The measured values are reproduced by the
commands in `M18_GAP_REGISTER.md` §"How to reproduce".

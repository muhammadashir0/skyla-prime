# M18 Financing and Cost Analysis

This document does not recommend spending money. It shows what things cost, what the
arithmetic implies, and the specific evidence that would have to exist before a
financial commitment could be justified.

Prices are cited with dates. **No price in this document was invented.** Where the
market is volatile, the spread is reported instead of a point estimate presented as
fact.

---

## 1. What has actually been spent

| Item | Cost |
|---|---|
| Compute | **$0** — 2 vCPU sandbox, no rental |
| Data | **$0** — public-domain and first-party only |
| Software | **$0** — Python standard library; no numpy, no torch |
| Cloud services | **$0** |
| **Total M18 spend** | **$0** |

The entire M18 programme — pre-flight suite (2,921 s), volume study (8 runs), exposure
sweep — ran on hardware already present. This is worth stating because the roadmap
documents below involve real money and it should be clear none of it was committed.

---

## 2. Unit economics, with sources

### 2.1 Accelerator rental, dated

| GPU | Memory | Median on-demand | Floor | Ceiling | Source | As of |
|---|---|---|---|---|---|---|
| H100 SXM | 80 GB | **$4.20/GPU-h** | $3.20 | $12.29 | uvik.net GPU price index (16 providers) | 7 Oct 2026 |
| B200 | 180 GB | **$7.40/GPU-h** | $3.69 | $16.11 | Compute Census index (12 providers) | 16 Nov 2026 |
| GB200 | 186 GB | $13.25/GPU-h | $8.00 | $27.04 | Compute Census | 16 Nov 2026 |

Spread within H100 on-demand: **3.8×** between cheapest and most expensive provider for
the same part. Any single "the price of an H100" is a choice, not a fact — hence the
median plus the range.

Market direction is genuinely two-sided and both directions are cited:

| Event | Source | Date |
|---|---|---|
| AWS cut P5 (H100) on-demand **44%** | IntuitionLabs, citing AWS News Blog | Jun 2025 |
| SemiAnalysis 1-year H100 contract index rose **$1.70 → $2.35** (+38%) | uvik.net, citing SemiAnalysis | Oct 2025 → Mar 2026 |
| Nebius raised on-demand H100 $3.85 → $4.50 | uvik.net, citing Nebius | 1 Oct 2026 |

**Implication:** hardware cost forecasts beyond ~12 months carry ±20%/yr price risk in
an unknown direction. A multi-year plan built on today's price is not a plan, it is a
guess with arithmetic attached.

### 2.2 Electricity

| Item | Value | Source |
|---|---|---|
| H100 SXM TDP | up to 700 W | uvik.net index, 2 Nov 2026 |
| Node overhead (host, memory, cooling), assumed | ×1.3 | assumption |
| PUE, assumed | 1.2 | assumption |
| **Combined multiplier** | **1.56** | 1.3 × 1.2 |

---

## 3. Cost by scenario

Every figure: `6ND` FLOPs ÷ (peak × 0.40 MFU) ÷ 3600 = GPU-hours, × median price.
H100: 3.96 × 10¹⁴ effective FLOPS. B200: 9.00 × 10¹⁴.

| Scenario | Params | Tokens | H100 GPU-h | **H100 cost** | B200 GPU-h | **B200 cost** | Energy (MWh) |
|---|---|---|---|---|---|---|---|
| Small experimental | 100 M | 2 B | 0.84 | **$3.50** | 0.37 | $2.70 | 0.001 |
| 1 B | 1 B | 20 B | 84 | **$353** | 37 | $274 | 0.09 |
| 7 B | 7 B | 140 B | 4,121 | **$17,300** | 1,815 | $13,400 | 4.5 |
| 30 B | 30 B | 600 B | 75,700 | **$318,000** | 33,300 | $247,000 | 83 |
| 70 B | 70 B | 1.4 T | 412,000 | **$1,730,000** | 181,000 | $1,340,000 | 450 |
| Frontier | 10¹² | 2 × 10¹³ | 84,200,000 | **$354,000,000** | 37,000,000 | $274,000,000 | 92,000 |

### The multiplier that changes everything

The table above is **one successful final run**. Reaching it costs more:

| Factor | Multiplier | Justification |
|---|---|---|
| Ablations and scaling runs | ×2–3 | you cannot pick a recipe without trying several |
| Failed runs and divergent restarts | ×1.5–2 | normal at scale |
| Activation checkpointing recomputation | ×1.3 | ~33% extra FLOPs |
| Idle, preemption, dataloader stalls | ×1.1 | measured in every real cluster |
| **Combined** | **×4–6** | |

| Scenario | Final run | **Realistic programme** | **Realistic + data + eval** |
|---|---|---|---|
| 100 M | $3.50 | **$20–50** | $50–200 |
| 1 B | $353 | **$1.4k–2.1k** | $5k–15k |
| 7 B | $17,300 | **$70k–105k** | $150k–300k |
| 30 B | $318,000 | **$1.3M–1.9M** | $2.5M–4M |
| 70 B | $1,730,000 | **$7M–10M** | $15M–25M |
| Frontier | $354M | **$1.4B–2.1B** | $3B+ |

The right-hand column adds data licensing, human evaluation and post-training, which at
small scale **exceed compute cost**. Quoting the final-run figure as "the cost" is the
single most common error in public estimates, and it is an error of roughly **20–40×**
once everything is counted.

---

## 4. Full-training memory is not parameter storage

The error this section exists to prevent. Mixed-precision Adam:

| Component | Bytes/param |
|---|---|
| bf16 weights | 2 |
| fp32 master weights | 4 |
| fp32 first moment | 4 |
| fp32 second moment | 4 |
| bf16 gradients | 2 |
| **Total** | **16** |

| Model | bf16 weights (serving) | **Training state** | Ratio |
|---|---|---|---|
| 1 B | 2 GB | **18 GB** | 9× |
| 7 B | 14 GB | **126 GB** | 9× |
| 70 B | 140 GB | **1,260 GB** | 9× |
| 1 T | 2,000 GB | **18,000 GB** | 9× |

**Quantisation is an inference technique.** It does not reduce training memory:

| Model | bf16 | int8 | int4 | Train state (unchanged) |
|---|---|---|---|---|
| 7 B | 14 GB | 7 GB | 3.5 GB | **126 GB** |
| 70 B | 140 GB | 70 GB | 35 GB | **1,260 GB** |

A 70 B model "fits on one H100 at int4" is a **serving** statement. The same model
needs **16 H100s** for its optimizer state alone during training.

---

## 5. Ownership vs rental

Break-even: hours = purchase price ÷ rental rate.

| Route | H100 basis | Break-even vs purchase | Verdict at this stage |
|---|---|---|---|
| On-demand rental | $4.20/h median; $1.73–2.46 spot | — | **correct for stages 2–3** |
| Reserved 1–3 yr | 15–57% below on-demand (Google Cloud 3-yr reserved $4.86 vs $11.06 on-demand) | needs sustained use | only after architecture is settled |
| Purchase | ~$2,000–2,500 per consumer/prosumer GPU; H100-class far higher | ~3,400–5,700 h at $0.35–0.80/h | **not justified** |
| Partnership / grant | — | — | plausible at stage 4, needs legal review |

**Why purchase is not justified:**

1. The binding constraint is updates and data, not FLOPs available per hour.
2. Hardware depreciates faster than the science matures (H100 → B200 within ~2 years).
3. Utilisation is unknown and a prototype will not sustain continuous use.
4. Gates B and C are open — buying capacity to run an experiment we cannot yet design.

---

## 6. Uncertainty, ranked

| Source | Effect | Note |
|---|---|---|
| Real-run multiplier | **×4–6** | largest single factor, routinely omitted |
| MFU assumption | ±50% | 30% vs 50% MFU = 1.7× GPU-hours |
| Spot vs on-demand | ÷1.5–2.5 | but preemption adds restarts |
| Price date | ±20%/yr | both directions observed in 2025–2026 |
| Tokens/param | ±30% | 20× is compute-optimal; 200× common for serving, costs 10× |
| Architecture (dense vs MoE) | ±30% on FLOPs | not on resident memory |
| Data licensing | unbounded | can exceed compute |

**No figure in this document should be used to three significant figures.** The tables
give central values; these ranges are the real answer.

---

## 7. Staged financing

| Stage | Capital | Buys | Gate that must close first |
|---|---|---|---|
| 1 | **$0** | CPU-only data and exposure work | — (current) |
| 2 | **$50–500** | rented single GPU, weeks of iteration | corpus > 30 MB **or** C confirms exposure |
| 3 | **$5k–25k** | rented 8× node, 100 M–1 B with paired seeds | data-volume curve still falling; scaling law measured |
| 4 | **$250k–2M** | 7 B–30 B programme | stage-3 scaling law predicts it |
| 5 | **$10⁸–10⁹** | frontier | not reachable from here |

**Stage 2 entry condition has changed because of M18's own result.** If exposure is the
limiter, a GPU (which buys throughput for more updates) is more valuable than
originally assessed — but it is still not the *first* step, because a single-variable
learning-rate sweep on the existing CPU is cheaper and answers a question that
determines whether a GPU would help at all.

---

## 8. The recommendation

| Question | Answer |
|---|---|
| Should we buy hardware? | **No.** Not justified by the evidence. |
| Should we take on debt? | **No.** No revenue, no validated product. |
| Should we rent? | **Not yet.** Run the LR sweep on the CPU first; it costs $0 and determines whether renting helps. |
| What is the cheapest next step? | A learning-rate and optimizer sweep at fixed exposure, on existing hardware, with paired seeds. |
| What is the cheapest step after that? | Renting one GPU for ~40 hours: **$140–320** at median H100 rates with a 4–6× multiplier applied. |
| What would justify stage 3? | A measured scaling law from 10 M → 100 M with ≥3 seeds, and a corpus over 100 MB. |

**Total recommended commitment today: $0.**

---

## 9. Sources

| # | Source | URL | Date | Claim used |
|---|---|---|---|---|
| 1 | uvik.net GPU Price Index 2026 | https://uvik.net/blog/gpu-price-index/ | 2 Nov 2026 | H100 SXM median $4.20/GPU-h over 16 providers; 80 GB; 1,979 TFLOPS dense FP8; 700 W; Nebius raise; SemiAnalysis index +38% |
| 2 | Compute Census B200 index | https://computecensus.com/guides/nvidia-b200-price/ | 16 Nov 2026 | B200 median $7.40, floor $3.69, ceiling $16.11; GB200 $13.25 |
| 3 | IntuitionLabs H100 comparison | https://intuitionlabs.ai/articles/h100-rental-prices-cloud-comparison | 11 Oct 2026 | AWS P5 −44% Jun 2025; marketplace floors $1.68–1.87 |
| 4 | economize.cloud GPU pricing | https://www.economize.cloud/resources/gpu/pricing/ | 21 Nov 2026 | per-provider normalised $/GPU-h; spot discounts 40–60% |
| 5 | morphllm B200 | https://www.morphllm.com/nvidia-b200 | 24 Oct 2026 | B200 180 GB; RunPod $5.98–8.99; Lambda $6.69–6.79 |
| 6 | Hoffmann et al. | https://arxiv.org/abs/2203.15556 | 29 Mar 2022 | D/N ≈ 20 |
| 7 | Kaplan et al. | https://arxiv.org/abs/2001.08361 | 23 Jan 2020 | C ≈ 6ND |

Prices were read from these pages during M18 and are reproduced with their read dates.
**They will drift.** Anyone using this document for a budget must re-check them.

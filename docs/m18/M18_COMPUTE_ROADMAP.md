# M18 Compute Roadmap and Financing Analysis

**Purpose:** state what the current environment can and cannot do, what a serious
training programme costs, and the smallest upgrade that unlocks the next scientifically
useful experiment. All prices are cited with a date. All arithmetic is shown.

**Nothing in this document is a recommendation to spend money.** No purchase, debt or
commitment is advised. The last section explains why, and what would have to be true
first.

---

## 1. The current environment is a development constraint, not training infrastructure

| Resource | Measured value | Source |
|---|---|---|
| CPU | 2 vCPU, Intel Xeon @ 2.60 GHz | `M18_BASELINE_MANIFEST.json` |
| RAM | 3,939.9 MB | same |
| GPU | **none** | same |
| Accelerator libraries | no numpy, no torch, no PyPI access | same |
| Training throughput | **3,950 tokens/s** (measured, 224k-param model) | `benchmarks/m18/volume/runs` |
| Peak RSS during training | 141 MB | same |
| Kernel | 6.1.158+ | same |

The measured 3,950 tok/s is for a 224,320-parameter model. It is not a GPU number and
must not be compared to one. A single H100 running a 7B model at 40% MFU processes on
the order of **10⁵ tokens/s** — roughly **25,000× faster**. Writing our throughput in
the same table as a GPU's would be misleading in both directions, so it is not done.

---

## 2. What a training programme costs — parameters

Memory accounting is where most published comparisons go wrong, because *parameter
storage* and *total training memory* differ by roughly an order of magnitude. Both are
shown separately, always.

### 2.1 The multiplier

Mixed-precision Adam (the standard recipe) holds, per parameter:

| Item | Precision | Bytes/param |
|---|---|---|
| Forward/backward weights | bf16 | 2 |
| Master weights | fp32 | 4 |
| First moment (m) | fp32 | 4 |
| Second moment (v) | fp32 | 4 |
| Gradients | bf16 | 2 |
| **Total training state** | | **16** |

So training memory ≈ **8× the fp16 parameter storage**. Inference at bf16 is **1×**;
inference at int8 is **0.5×**; at int4, **0.25×**. These are different numbers and the
rest of this document keeps them apart.

### 2.2 Per-model table

Assumes Adam, bf16 compute, 20 tokens per parameter (Chinchilla-optimal, §4), and an
80 GB accelerator.

| Model | Params | Tokens (20×) | **Weight storage bf16** | **Optimizer+gtr state** | **Total training state** | Activations (est.) | **Total ≈** | Min. 80 GB GPUs for state alone |
|---|---|---|---|---|---|---|---|---|
| SKYLA today | 224 k | 4.5 M | 0.44 MB | 3.6 MB | **4.0 MB** | ~100 MB | **~104 MB** | — (fits in 141 MB CPU RSS) |
| Small experimental | 100 M | 2.0 B | 0.20 GB | 1.6 GB | **1.8 GB** | ~2 GB | **~4 GB** | 1 |
| 1 B | 1 B | 20 B | 2.0 GB | 16 GB | **18 GB** | ~8 GB | **~26 GB** | 1 |
| 7 B | 7 B | 140 B | 14 GB | 112 GB | **126 GB** | ~10 GB | **~136 GB** | 2 (sharded) |
| 30 B | 30 B | 600 B | 60 GB | 480 GB | **540 GB** | ~20 GB | **~560 GB** | 8 |
| 70 B | 70 B | 1.4 T | 140 GB | 1,120 GB | **1,260 GB** | ~30 GB | **~1,290 GB** | 16 |
| Frontier (assumed dense-equiv. 1 T) | 1 T | 20 T | 2,000 GB | 16,000 GB | **18,000 GB** | ~100 GB | **~18 TB** | 230 |

Worked example for 70 B: 70×10⁹ × 16 bytes = 1.12×10¹² bytes = 1.12 TB of
optimizer/gradient state. At bf16, the weights alone are 140 GB — which is what an
*inference* server needs. The difference between "140 GB" and "1,290 GB" is the single
most common error in public cost estimates, and it is a 9.2× error.

### 2.3 Dataset and checkpoint storage

| Model | Unique tokens | Raw text (≈4 B/token) | Tokens after 2 epochs |
|---|---|---|---|
| SKYLA today | 2.14 M | 3.4 MB | 4.3 M |
| 100 M | 2.0 B | **8 GB** | 4.0 B |
| 1 B | 20 B | **80 GB** | 40 B |
| 7 B | 140 B | **560 GB** | 280 B |
| 30 B | 600 B | **2.4 TB** | 1.2 T |
| 70 B | 1.4 T | **5.6 TB** | 2.8 T |

Checkpoint storage: each retained checkpoint is the full training state (§2.2). Keeping
5 checkpoints of a 7 B run = 5 × 126 GB = **630 GB**. This is why real runs use
rolling checkpoint retention plus asynchronous copy-out, and why a 70 B run needs
tens of terabytes of fast storage.

---

## 3. Compute

### 3.1 Formula

For a dense transformer, training FLOPs ≈ **6 · N · D** (Kaplan et al., arXiv:2001.08361,
23 Jan 2020). This counts forward (2ND) and backward (4ND) and ignores attention-term
overheads, which are small at moderate context.

Effective throughput = peak FLOPS × MFU. MFU of 40% is used for both accelerators;
this is a stated assumption, not a measurement, and it is at the high end of what is
routinely reported for large runs.

| Accelerator | Dense BF16 peak | × MFU 0.40 | Effective |
|---|---|---|---|
| H100 SXM 80 GB | 989 TFLOPS | | **3.96 × 10¹⁴ FLOPS** |
| B200 180 GB | 2,250 TFLOPS | | **9.00 × 10¹⁴ FLOPS** |

H100 dense FP8 is 1,979 TFLOPS (uvik.net GPU price index, 2 Nov 2026); BF16 is half
that. B200 dense FP8 is 4,500 TFLOPS, BF16 half.

### 3.2 Hours and cost

GPU-hours = 6ND ÷ effective FLOPS ÷ 3600. Prices: H100 SXM median **$4.20/GPU-h**
across 16 providers on 7 Oct 2026 (uvik.net index); B200 median **$7.40/GPU-h** at the
Compute Census index of 16 Nov 2026.

| Model | FLOPs | **H100 GPU-h** | **H100 cost** | **B200 GPU-h** | **B200 cost** |
|---|---|---|---|---|---|
| 100 M | 1.2 × 10¹⁸ | 0.84 | **$3.5** | 0.37 | $2.7 |
| 1 B | 1.2 × 10²⁰ | 84 | **$353** | 37 | $274 |
| 7 B | 5.88 × 10²¹ | 4,121 | **$17,300** | 1,815 | $13,400 |
| 30 B | 1.08 × 10²³ | 75,700 | **$318,000** | 33,300 | $247,000 |
| 70 B | 5.88 × 10²³ | 412,000 | **$1,730,000** | 181,000 | $1,340,000 |
| Frontier (10²⁶) | 1.2 × 10²⁶ | 84,200,000 | **$354,000,000** | 37,000,000 | $274,000,000 |

Worked example, 7 B:
`6 × 7×10⁹ × 1.4×10¹¹ = 5.88×10²¹ FLOPs`
`5.88×10²¹ ÷ 3.96×10¹⁴ = 1.48×10⁷ s = 4,121 GPU-h`
`4,121 × $4.20 = $17,308`

### 3.3 What these numbers exclude — the honest multiplier

The table above is the cost of *one successful final run*. It is not the cost of
reaching that run. In practice:

| Multiplier | Reason |
|---|---|
| × 2–3 | ablation and scaling-law runs that precede the final run |
| × 1.5–2 | failed runs, restarts from divergence, debugging |
| × 1.3 | recomputation from activation checkpointing (+33% FLOPs) |
| × 1.1 | idle time, preemption on spot, dataloader stalls |

**Realistic budget = final-run cost × 4–6.** For a 7 B model that is **$70k–$105k**,
not $17k. Quoting the single-run figure as "the cost" is the second most common error
in public estimates.

### 3.4 Training wall-clock at different cluster sizes

Using 40% MFU and linear scaling (optimistic; large clusters lose to communication):

| Model | 8× H100 (days) | 64× H100 | 512× H100 |
|---|---|---|---|
| 1 B | 0.44 | 0.05 | — |
| 7 B | 21.5 | 2.7 | 0.3 |
| 70 B | 2,146 | 268 | 33.5 |
| Frontier | 438,000 | 54,800 | 6,850 (**18.8 years**) |

The last row is the point: a frontier run is not a bigger version of a 70 B run. It
requires tens of thousands of accelerators and months of time, with interconnect
(NVLink/InfiniBand) becoming the binding constraint well before the FLOPs do. Linear
scaling assumptions break down; real efficiency at 10,000+ GPUs is materially below
40% MFU.

### 3.5 Not modelled

- **Interconnect**: assumed free. At 512+ GPUs it dominates.
- **Energy**: see §5; it is small relative to rental cost but large in absolute terms.
- **Failure/restart overhead**: assumed linear.
- **Data pipeline cost**: cleaning, dedup and filtering at 1.4 T tokens is a real
  engineering and compute cost on its own (often 10–20% of the training budget).
- **Evaluation and post-training**: not included at all. SFT, preference optimisation
  and RL each add meaningful FLOPs, and human labelling adds cost that dwarfs
  compute at small scale.

---

## 4. Inference — a different cost curve

Inference cost scales with *tokens served*, not with training. It is also where
quantisation lives, and quantisation is an **inference** technique: it does not reduce
full-training memory (§2.2).

Per-token decode FLOPs ≈ 2N. Serving cost therefore falls roughly linearly with
quantisation and with model size.

| Model | bf16 | int8 | int4 |
|---|---|---|---|
| 7 B | 14 GB | 7 GB | 3.5 GB |
| 70 B | 140 GB | 70 GB | 35 GB |
| 1 T | 2,000 GB | 1,000 GB | 500 GB |

A 70 B model fits on **one** 80 GB H100 at int8 and on **one** at int4 with room for
KV cache — but needs 2 at bf16 before KV cache. This is the calculation that decides
whether a product is economically viable, and it is entirely separate from §2.2.

---

## 5. Energy

H100 SXM TDP is 700 W (uvik.net index, 2 Nov 2026). Add ~30% for host CPU, memory and
cooling at the node level, and a PUE of 1.2:

| Run | GPU-h | GPU energy | With overhead (~1.56×) |
|---|---|---|---|
| 7 B final run | 4,121 | 2.9 MWh | **4.5 MWh** |
| 70 B final run | 412,000 | 288 MWh | **450 MWh** |
| 70 B with ×5 multiplier | 2,060,000 | 1.44 GWh | **2.25 GWh** |

For scale: 2.25 GWh is roughly the annual electricity use of 600 average European
households. This is not a reason to avoid the work, but it is a real resource and it
belongs in any honest roadmap.

---

## 6. Uncertainty

Every number above carries uncertainty that is not captured by a single figure. Ranked
by how much they matter:

| Source | Effect on cost | Why it is large |
|---|---|---|
| MFU assumption | ±50% | 30% vs 50% MFU changes GPU-hours by 1.7×; real MFU for a new codebase on new hardware can be far below 40% |
| Real-run multiplier (§3.3) | ×4–6 | largest single factor; routinely omitted |
| Spot vs on-demand | ÷1.5–2.5 | spot H100 $1.73–2.46 vs on-demand $4.20 median; but preemption adds restarts |
| Price date | ±20%/year | SemiAnalysis's 1-year H100 contract index rose 38% Oct 2025→Mar 2026 while AWS cut list prices 44% in Jun 2025; the market moves both ways |
| Data acquisition | unbounded | licensed data can cost more than the compute |
| Tokens/param choice | ±30% | 20× is compute-optimal; 200× is common for inference-optimised models and costs 10× the training compute |
| Architecture | ±30% | MoE changes active parameters, so FLOPs per token, but not resident memory |

**A single point estimate quoted to three significant figures would be false
precision.** The tables give central values; the ranges above are the real answer.

---

## 7. The smallest meaningful upgrade

This is the question the brief insists on, and the honest answer is not a GPU.

### 7.1 What actually blocks progress right now

The M18 data-volume study measured one epoch over 0.5 MB taking **67 s**. Extrapolating
at the measured 3,950 tok/s:

| Corpus size | Tokens | 1 epoch, CPU | Verdict |
|---|---|---|---|
| 3.38 MB (today) | 2.1 M | 9 min | **already fast enough** |
| 30 MB | 19 M | 80 min | workable |
| 100 MB | 63 M | 4.4 h | painful but possible |
| 1 GB | 630 M | **44 h/epoch** | **not viable** |

The milestone's 10 MB and 30 MB study points are **not achievable on this hardware
because the data does not exist**, not because the CPU is too slow. The corpus is
3.38 MB. Buying a GPU would not produce a single additional megabyte of licensed text.

### 7.2 The ordering

| Rank | Upgrade | Unlocks | Cost |
|---|---|---|---|
| **1** | **More licensed data: 3.38 MB → 100 MB** | the 30 MB study point; language coverage; CJK; the entire data-volume curve | engineering time + licence review; possibly $0 for public-domain/openly-licensed sources |
| **2** | **One GPU with ≥24 GB VRAM** | bf16 training, real attention kernels, 30–50× throughput; makes a 1 GB corpus tractable | ~$0.35–0.80/GPU-h rental, or ~$1,600–2,500 to buy |
| 3 | 8× H100 node | 100 M–1 B model at research scale | ~$34/GPU-h ≈ $270/h per node |
| 4 | 64–512× H100 cluster | 7 B–30 B | $250k–$2M per full programme |
| 5 | 10,000+ accelerator cluster | frontier | $10⁸–$10⁹ |

### 7.3 The recommendation

**Stage 1 (next 3 months): no spend.** Acquire openly-licensed text in the 3–100 MB
range — public-domain books, permissively licensed code, open mathematical corpora,
publicly documented reference works — and finish the data-volume study on what we
get. The CPU is adequate up to ~30 MB. This is the only step that is justified by
evidence today, and it requires no financial commitment.

**Stage 2: rent, do not buy, one GPU.** When the corpus exceeds ~30 MB, a single
rented GPU at $0.35–0.80/h pays for itself in days of iteration speed. Renting at that
price reaches a $2,000 purchase price only after 2,500–5,700 GPU-hours (3.4–7.8 months
of continuous use). **Below that utilisation, renting strictly dominates**, and it
preserves optionality while hardware generations turn over every 12–18 months.

**Stage 3: investigate, do not commit.** The 8× node and above are where a real
financing decision exists. That decision cannot be responsibly made until the data
question is settled, because compute without data is exactly the mistake this
milestone exists to correct.

### 7.4 Why no purchase is recommended

The brief forbids recommending debt or financial commitment without justified
cost-benefit. The cost-benefit above does not justify a purchase:

- **The bottleneck is data, not compute** (§7.1). A GPU with nothing to train on
  produces nothing.
- **Hardware depreciates faster than the science matures.** H100→B200 changed
  price/performance within roughly two years; owning an 8× node while the next
  decision is "which 30 MB of text to add" is capital idle.
- **Utilisation is unknown.** The break-even table (§7.3) shows renting wins below
  ~3.4 months of continuous use, and a research prototype at this stage will not
  sustain continuous use.
- **The programme has not yet demonstrated it can absorb a cluster.** Gate B
  (architecture) and Gate C (data) are the prerequisites; both are open. Committing
  capital before they close would be buying capacity to run an experiment we cannot
  yet design.

**What would change this:** a corpus of ≥1 GB of clean, licensed, deduplicated text
with verified splits; a measured throughput/MFU curve on rented hardware; and a
reproducible scaling result from the 100 M tier. With those three, a rental budget is
justifiable and the arithmetic above becomes a budget rather than a ceiling.

---

## 8. Financing stages

| Stage | Capital | What it buys | Evidence required to proceed |
|---|---|---|---|
| 1 | **$0** | CPU-only data work | none — this is the current stage |
| 2 | **$50–500** | rented single GPU, weeks of iteration | corpus > 30 MB |
| 3 | **$5k–25k** | rented 8× node, 100 M–1 B studies with proper seeds | data-volume curve shows loss still falling |
| 4 | **$250k–2M** | 7 B–30 B programme on rented clusters | a measured scaling law from stage 3 that predicts it |
| 5 | **$10⁸–10⁹** | frontier-scale | independent evidence the architecture and data scale |

Ownership vs rental vs partnership:

| Route | Advantage | Disadvantage | Fits |
|---|---|---|---|
| **Rental (on-demand)** | zero capex, instant, no depreciation | highest $/GPU-h, availability risk | stages 2–3 |
| **Rental (reserved 1–3 yr)** | 15–57% below on-demand | commitment before architecture is settled | stage 4 only |
| **Ownership** | lowest $/GPU-h at high utilisation | capex, depreciation, ops staff, obsolescence | never at this stage |
| **Partnership / grant** | compute without capex | shared IP, publication obligations, queueing | plausible for stage 4, needs legal review |

---

## 9. Sources, with dates

| # | Source | URL | Date | Claim used |
|---|---|---|---|---|
| 1 | Kaplan et al., *Scaling Laws for Neural Language Models* | https://arxiv.org/abs/2001.08361 | 23 Jan 2020 | training FLOPs ≈ 6ND |
| 2 | Hoffmann et al., *Training Compute-Optimal Large Language Models* | https://arxiv.org/abs/2203.15556 | 29 Mar 2022 | ~20 tokens/parameter compute-optimal; D/N 17–22 |
| 3 | Muennighoff et al., *Scaling Data-Constrained Language Models* | https://arxiv.org/abs/2305.16264 | 25 May 2023 | ≤4 epochs ≈ negligible loss change; ~16-epoch half-life |
| 4 | Uvik Software, GPU Price Index 2026 | https://uvik.net/blog/gpu-price-index/ | 2 Nov 2026 | H100 SXM median $4.20/GPU-h across 16 providers; 80 GB, 3.35 TB/s, 1,979 TFLOPS dense FP8, up to 700 W |
| 5 | Compute Census, NVIDIA B200 price index | https://computecensus.com/guides/nvidia-b200-price/ | 16 Nov 2026 | B200 median $7.40/GPU-h, floor $3.69, ceiling $16.11, 180 GB |
| 6 | IntuitionLabs, H100 rental comparison | https://intuitionlabs.ai/articles/h100-rental-prices-cloud-comparison | 11 Oct 2026 | AWS cut P5 (H100) on-demand 44% in Jun 2025; Lambda 8×H100 $2.99→$3.99/GPU-h; Vast marketplace floor $1.68–1.87 |

Where two sources disagree (e.g. H100 at $4.20 median vs $3.49 at a specific
provider), the median is used for the estimate and the spread is reported in §6 rather
than hidden.

---

## 10. Status

| Deliverable | State |
|---|---|
| Current environment characterised | **measured** |
| Per-model memory with separated weight/optimizer/activation | **calculated** |
| FLOPs, GPU-hours, cost, with formula | **calculated** |
| Energy | **calculated** from published TDP |
| Uncertainty | **quantified** |
| Smallest meaningful upgrade | **identified: data, then one rented GPU** |
| Purchase recommended | **no** — not justified by the evidence |
| Any spend committed | **none** |

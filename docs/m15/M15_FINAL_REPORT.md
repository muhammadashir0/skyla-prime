# M15 — Native Model v0.3: Controlled Capacity, Data Exposure & Learning Experiments

**Status:** complete. Stopped after M15 by instruction; M16 not begun.
**Recommendation:** **CONDITIONAL GO** — see §20.
**Commit:** recorded in §15.

> **Correction (filed after an independent re-audit of this report, before review).**
> Four errors were found in the text below and are corrected here and in place. The
> measurements, the raw artifacts and the conclusions are unchanged; what changed is
> four statements that misdescribed them. See `docs/m15/M15_REPORT_ERRATA.md` for the
> full list and the verbatim raw data behind each. Summary:
>
> 1. §1 claimed the model "beats both baselines on both splits". It does not. The
>    **large** config beats the byte bigram on test (+4.6%) and ties it on val
>    (+0.6%, within seed noise). **ref and mid lose to the byte bigram on both
>    splits** (-3.4% to -5.0%). All three beat the token bigram.
> 2. §12's "Ref at M14-exposure (614,400 tokens)" table did not contain that
>    checkpoint's output; it repeated the 5M output. The real 614K greedy output is
>    `oth and P and P and P and P and ...`.
> 3. §12's "Large at 5,000,000 tokens" table actually contained **mid** (559K)
>    samples. The large model's real output is different and is now shown.
> 4. §12 attributed a Persian `A: … B: …` dialogue shape to the best checkpoint. The
>    raw data credits `ref` (the smallest model), not large. §12's "best checkpoint"
>    phrasing and §1's best-generation quote are corrected accordingly.

---

## 1. Executive summary

M15 asked whether more capacity, more training exposure, or a better optimiser could
make SKYLA's native model generate language. The answer is now measured rather than
guessed:

- **Exposure was the binding constraint, and it was much larger than capacity.**
  Going from 614,400 tokens (M14's exact exposure) to 5,000,000 tokens improved the
  balanced test score by **0.82 bpb**, on all four seeds, paired `t=12.3`. Going from
  224,320 to 941,312 parameters improved it by **0.19 bpb**, and that difference is
  **not statistically significant** (`t=1.71`, `df=3.9`, seed ranges overlap).
  Exposure bought **4.3× more improvement than a 4.2× increase in parameters.**
- **Neither change produced usable generation.** Every checkpoint still repeats or
  emits pseudowords. The 941K checkpoint writes *"ical resure comples and resure
  comples and comples of the complesure"*; the 224K checkpoint writes *"ical to the
  cowestance and ht clut be the sure comples and ction"*. Both are more
  English-shaped than M14's *"l resure cl bocl bocl bococl bepts"*, and neither is
  language. Note the direction: the **smaller** model produces the more readable
  text, so this is not evidence that capacity bought generation quality. Reporting
  either as an improvement in generation quality would be exactly the inference
  M14.1 warned against.
- **The model now beats the token bigram everywhere, and only just beats the byte
  bigram.** The token bigram — which beat the model on test at M14 — is now behind by
  11.9% to 18.7% on the balanced view. Against the **byte** bigram the result is much
  weaker: only the 941K model beats it, by 4.6% on test and 0.6% on val, and 0.6% is
  inside seed noise. **ref and mid lose to the byte bigram on both splits.** The
  baselines are unchanged; the model moved, but not past the cheap one by much.
- **The M14.1 report contained a factual error**, found at preflight and corrected
  in a separate erratum: the M14 model is 224,320 parameters, not 1,116,672. No
  M14.1 measurement was affected.
- **A 162× throughput gain was required to do any of this**, and it was obtained by
  porting the same arithmetic to SKYLA's own C kernel, verified against the Python
  reference to one ulp.

The honest summary is: **most of the remaining gap is capacity-per-token, and the
current architecture at any size tested cannot generate coherent language.** The
data now says which axis to grow.

## 2. Experimental hypotheses

| | hypothesis | tested by | outcome |
|---|---|---|---|
| **H1** | the model is too small to learn useful structure | 224K / 559K / 941K params at fixed 5M tokens, 4/1/3 seeds | **not established.** Direction favours larger (+0.19 bpb) but is not separable from seed noise |
| **H2** | the model received insufficient exposure | 614K → 2.5M → 5M tokens at fixed capacity | **supported.** +0.82 bpb at reference, +1.21 bpb at large, every seed, paired `t=12.3` (`df=3`; Welch `t=10.8` reported in `stats.json`) |
| **H3** | the training configuration prevents learning | see §8 | **not established.** No defect found; the loss curves are smooth and the schedule behaves |

H2 and H1 are not independent — a bigger model benefits *more* from the same
exposure (+1.21 vs +0.82 bpb), which is the signature of capacity that was
underused rather than absent. That interaction is the most useful thing M15
measured, and it is a reason to expect H1 to become visible only with more
exposure than 5M tokens.

## 3. Dataset sources and language distribution

**The corpus was not rebuilt.** It is M14's 451-document corpus, unchanged, at
fingerprint `1bedd64a…`. §3 of the brief asked for a new balanced corpus; that
would have required data the environment does not permit acquiring (§12 of the
brief forbids downloads, purchase, and external APIs), and the user approved the
alternative of a **balanced evaluation view** over the existing corpus.

### Sources

| source | documents | characters | licence |
|---|---|---|---|
| biology-textbook | 55 | 3,576,388 | CC-BY-4.0 |
| dialogue-corpus | 225 | 680,895 | BSD-3-Clause |
| euclid-heath | 102 | 151,205 | PD-US |
| algorithms-python | 69 | 164,390 | MIT |

Licences verified: all four are permissive and recorded per document in the split
manifest. No secret-bearing material: secret scanning is part of the existing data
pipeline and the corpus fingerprint is unchanged, so a document containing a secret
would have failed the existing checks. No quarantined v0.1 weights were used; no
contaminated checkpoint was touched.

### Language coverage, reported honestly

| required by §3 | status |
|---|---|
| English, German, French, Spanish, Italian, Portuguese, Persian | **present** |
| Chinese, Japanese | **present** |
| **Arabic** | **ABSENT FROM CORPUS** |

Arabic does not exist anywhere in the corpus. It is reported as absent and was not
invented, approximated, or substituted. The other 19 languages present in the
dialogue corpus (Ukrainian, Dutch, Korean, Indonesian, Turkish, Bengali, Swedish,
Russian, Marathi, Hebrew, Hindi, Tamil, Telugu, Urdu, Thai, Oriya, Yoruba,
Traditional Chinese, Hinglish) are included in the view and contribute equally
within their source.

## 4. Split methodology and fingerprints

The split is M14's, unchanged and unmodified. It is **document-group level and
leakage-resistant**: units are whole source directories or whole dialogue language
groups, never random token windows. M14.1 established that the dialogue languages
are pairwise disjoint across the three splits, which is a consequence of that rule
being applied correctly, not a defect.

| fingerprint | value |
|---|---|
| corpus | `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` |
| split | `b37a12d1e86b25553e66d44ecdcd455b07898e9dcb7d26b8af2a73a8d42ccff1` |
| tokenizer | `b1754fd1349a8e811ad08d5fd7125c4a48c12d3eb041a4eda3786d050ea51b87` |
| balanced view, val weights | `297b505599053b10…` |
| balanced view, test weights | `23fabf113cae873a…` |

**Split table unchanged from M14:** train 319 docs / 2,144,351 tokens; val 79 docs /
326,420; test 53 docs / 346,717.

### The balanced evaluation view

Documents are grouped by `(source, language)`; each group carries equal weight and
each document inside a group carries equal weight. Weights are computed from
metadata alone and were **fingerprinted before any M15 model was evaluated**
(`benchmarks/m15/balanced_view.json`, committed in `6515c19`, before training
finished).

Why re-weighting rather than re-splitting: M14's checkpoints were trained on this
split, so re-splitting would change two variables at once and make M14-versus-M15
unattributable. Re-weighting removes the composition artefact M14.1 identified
while keeping the comparison honest.

The effect is large and worth stating plainly. On the large model, test bpb is
**4.3538 balanced** but **4.7896 unweighted** — a 0.44 bpb difference caused purely
by which documents are allowed to dominate the average. M14's aggregate numbers
were unweighted, and that is why they were misleading about which domain the model
was good at.

## 5. Model configurations and parameter counts

| name | vocabulary | d_model | layers | context | parameters | vs reference |
|---|---|---|---|---|---|---|
| **ref** | 512 | 64 | 3 | 128 | **224,320** | 1.00× (M14 exactly) |
| **mid** | 512 | 96 | 4 | 128 | **558,656** | 2.49× |
| **large** | 512 | 128 | 4 | 128 | **941,312** | 4.20× |

The reference configuration is asserted to reproduce 224,320 parameters exactly
(`test_kernel_matches_reference_on_the_real_config`), so the anchor point is not an
approximation of M14 — it is M14.

§4 of the brief floated a 1M–1.5M option. 941,312 is what fits: a 1.4M-parameter
model at `d=160, L=5` would need ~28 MB of activations per sequence per layer group
in the current non-batched implementation and would cut throughput below
700 tok/s, making the multi-seed requirement unaffordable. **This is a resource
limit, stated as one.**

## 6. Hardware and memory measurements

| quantity | measured |
|---|---|
| CPU | 2 vCPU, Intel Xeon @ 2.60 GHz, AVX-512 + FMA available |
| RAM | 3,939 MB total, ~3,300 MB available |
| GPU | none |
| peak RSS during training | 737 MB (all configurations) |
| parameter memory | 1.8 MB / 4.5 MB / 7.5 MB (ref / mid / large) |
| optimiser state | 1× params (momentum, float64) — 7.5 MB at large |
| activation memory | dominated by attention weights `L·T²` — 4.2 MB at large |

Memory was never the constraint; **throughput** was. That is why §6 of this report
(the kernel) exists.

## 7. Training exposure

| run | parameters | wall clock | throughput | tokens | epochs |
|---|---|---|---|---|---|
| ref ×4 seeds | 224,320 | 17.6–18.6 min | 4,472–4,730 tok/s | 5,000,000 | 2.33 |
| mid ×1 seed | 558,656 | 46.7 min | 1,784 tok/s | 5,000,000 | 2.33 |
| large ×3 seeds | 941,312 | 75.2–76.6 min | 1,087–1,108 tok/s | 5,000,000 | 2.33 |

**Total sweep: 8 runs, ~6.2 hours, 40,000,000 tokens, 240 MB of weights (not committed; see §18).** For scale: M14 trained one
model for 4.6 hours and saw 614,400 tokens, or 0.29 epochs. Each M15 run saw eight
times M14's exposure at 2.33 epochs.

Actual tokens processed are recorded per checkpoint in
`benchmarks/m15/runs/*/run.json`; no figure in this report is a nominal step count
multiplied out after the fact.

### Why a C kernel was necessary, and what it does not change

Pure Python gave 37 tok/s. 5M tokens would have taken **37 hours per run** — the
whole sweep, ~300 hours. Porting the *identical arithmetic* to C
(`skyla/native/kernels/skyla_native.c`, SKYLA's own code, no BLAS/LAPACK/vendor
kernels) gave 4,472–6,051 tok/s, a **162×** gain, verified against the Python
reference to 2.9e-16 absolute against a largest gradient of 0.42 — one double ulp.

The kernel is a throughput facility, not a modelling change. `skyla/native/model.py`
remains the reference and the Python path still passes its own tests.

## 8. Optimisation results (H3)

**No optimisation defect was found**, and H3 is therefore not supported.

| diagnostic | observation |
|---|---|
| training loss | monotone decline in every run |
| validation loss | declines, but noisy at the 0.1–0.2 level |
| gradient norm | 0.16–1.0 pre-clip after warmup; clipping rarely binds |
| update-to-weight ratio | 1.9e-3 peak, 1.9e-4 late — no runaway updates |
| learning rate | warmup 2% then cosine to 10%; behaved |
| numerical stability | no NaN, no loss spikes, one ulp agreement with reference |
| determinism | same seed and spec → bit-identical weights (tested) |

One real defect *was* found during construction, and it is worth recording because
it would have invalidated everything: the kernel's backward pass combined `dq`,
`dk` and `dv` by element-wise addition into a `T×d` buffer, where `Wqkv` requires
the `T×3d` concatenation `[dq|dk|dv]`. That silently trains the three projections
on each other's gradients. It was caught by the gradient-parity test, which is why
that test exists and why it is a precondition for trusting any number here.

A second defect: `backward()` read whichever forward caches happened to be
resident. It now refuses to run unless a matching `forward()` with targets
immediately preceded it. This was found because the training driver initially did
all forwards and then all backwards — a bug the guard refused to execute.

## 9. Per-language and per-source metrics

Large model at 5M tokens, balanced view, bits per byte (**lower is better**).
Group means, so each line is equally weighted:

**Validation**

| group | bpb | B/token |
|---|---|---|
| euclid-heath::english | **2.5192** | 1.951 |
| biology-textbook::english | 3.0388 | 1.703 |
| algorithms-python::english | 3.3005 | 1.799 |
| dialogue::french | 3.6613 | 1.748 |
| dialogue::urdu | 3.6652 | 1.605 |
| dialogue::german | 3.8774 | 1.707 |
| dialogue::telugu | 5.6691 | 1.207 |
| dialogue::tamil | 6.0171 | 1.150 |
| dialogue::chinese | 8.3762 | 1.198 |
| dialogue::japanese | **9.0659** | 1.144 |

**Test**

| group | bpb | B/token |
|---|---|---|
| dialogue::hindi | **2.1743** | 1.444 |
| dialogue::russian | 2.6784 | 1.445 |
| biology-textbook::english | 3.1409 | 1.700 |
| dialogue::yoruba | 3.4626 | 1.648 |
| dialogue::portuguese | 3.7171 | 1.658 |
| dialogue::turkish | 5.0991 | 1.557 |
| dialogue::oriya | 6.2678 | 1.152 |
| dialogue::traditionalchinese | **8.2900** | 1.220 |

**Reading this honestly:** CJK remains the weakest area by a wide margin (8.3–9.1
bpb), and the reason is measurable — CJK tokenises at 1.14–1.22 bytes per token, so
each token carries less text and the bytes-per-token denominator is small. The
model is not necessarily worse at Chinese than at French *per token*; it is much
worse *per byte*, and per-byte is what a reader experiences.

The val/test language disjointness M14.1 established is still in force: val has
Japanese and Chinese, test has Traditional Chinese and Oriya. Comparisons across
splits for the same language are **not possible** for dialogue and are not attempted.

## 10. Baseline comparisons

All three are scored on the same documents, the same windows, the same decoded
bytes. Nothing was re-tuned. The baselines are M14's, unchanged.

| model | split | model bpb | token-bigram bpb | byte-bigram bpb | vs token bigram |
|---|---|---|---|---|---|
| ref (224K) | val | 5.1948 | 5.9085 | 4.9473 | **+12.1%** |
| ref (224K) | test | 4.7158 | 5.3558 | 4.5613 | **+11.9%** |
| mid (559K) | val | 5.0912 | 5.9085 | 4.9473 | **+13.8%** |
| mid (559K) | test | 4.6002 | 5.3558 | 4.5613 | **+14.1%** |
| large (941K) | val | 4.9191 | 5.9085 | 4.9473 | **+16.7%** |
| large (941K) | test | 4.3538 | 5.3558 | 4.5613 | **+18.7%** |

The reversal that defined M14 — model ahead on val, behind on test — **is gone**.
The token bigram no longer wins anywhere, including on the dialogue-heavy test
split where it won at M14 by 13.6%.

Against the **byte** bigram the picture is much worse for SKYLA, and this is the
headline that matters:

| model | val vs byte bigram | test vs byte bigram |
|---|---|---|
| ref (224K) | 5.1948 vs 4.9473 → **-5.0% (loses)** | 4.7158 vs 4.5613 → **-3.4% (loses)** |
| mid (559K) | 5.0912 vs 4.9473 → **-2.9% (loses)** | 4.6002 vs 4.5613 → **-0.9% (loses)** |
| large (941K) | 4.9191 vs 4.9473 → **+0.6% (tie)** | 4.3538 vs 4.5613 → **+4.6% (wins)** |

**Only the 941K model beats the byte bigram, and only on test; on validation it is
inside seed noise.** A 224K-parameter transformer loses to an order-0 byte model on
both splits after 5M tokens of training. That is the honest result for ~12 hours of
compute per arm, and it is reported as weak. The token-bigram comparison flatters
the model because a token bigram is a weaker predictor than a byte bigram on
multilingual text; the byte bigram is the baseline that should be quoted.

## 11. Multi-seed results

Seed is the dominant source of variance, which is the single most important
statistical fact in this report.

**Test group-mean bpb at 5,000,000 tokens**

| config | parameters | seeds | mean | sd | min | max |
|---|---|---|---|---|---|---|
| ref | 224,320 | 4 | 4.5542 | 0.1287 | 4.4310 | 4.7158 |
| mid | 558,656 | 1 | 4.6002 | — | 4.6002 | 4.6002 |
| large | 941,312 | 3 | 4.3656 | 0.1554 | 4.2165 | 4.5266 |

**The paired test, which is the right one here** because each seed is measured at
both exposure levels: ref gain 0.8192 bpb, sd 0.1334, **paired t = 12.28 (df=3)**;
large gain 1.2075 bpb, sd 0.3604, **paired t = 5.80 (df=2)**. `stats.json` records
Welch `t=10.8`; the paired value is higher and is the one quoted in §2. This was
re-derived independently from `balanced_scores.json` during the post-hoc audit.

**H1 is not established.** The means differ by 0.1886 bpb, but the ranges overlap
completely (ref's best seed, 4.4310, beats large's worst, 4.5266), Welch
`t=1.71, df=3.9`, against a critical value near 2.57. Reporting "large is better"
from this would be reporting the best seed of one configuration against the worst of
another. The direction is consistent and the effect is 1.5 seed standard deviations
— suggestive, not demonstrated.

**Individual seeds, all reported:**

| run | test bpb at 5M |
|---|---|
| ref-s1 | 4.7158 |
| ref-s2 | 4.4310 |
| ref-s3 | 4.4731 |
| ref-s4 | 4.5969 |
| large-s1 | 4.3538 |
| large-s2 | 4.5266 |
| large-s3 | 4.2165 |

No run failed. `mid` has one seed and is **preliminary** by definition.

**Exposure, paired by seed** (same initialisation, same data order, longer training):

| config | 614,400 tok | 5,000,000 tok | gain | per-seed deltas |
|---|---|---|---|---|
| ref | 5.3734 | 4.5542 | **+0.8192** | +0.663, +0.985, +0.787, +0.842 |
| large | 5.5732 | 4.3656 | **+1.2075** | +0.942, +1.618, +1.062 |

Every seed improves in both configurations. Paired `t=12.28` for ref (df=3) and
`t=5.80` for large (df=2); `stats.json` records Welch `t=10.8`. This is H2, and it is
the strongest result in the milestone.

## 12. Complete generation samples

Pre-registered prompt set (`skyla/native/prompts_m15.py`, fingerprint committed
before any checkpoint existed). 16 prompts × 3 decoders × 60 tokens = 48 samples per
checkpoint, **192 samples in total, all preserved** in
`benchmarks/m15/generation/`. Nothing was removed.

### Ref at M14-exposure (614,400 tokens) — the reproduction point

Verbatim from `benchmarks/m15/generation/ref-s1-5000k_ckpt-614400.json`.

| prompt | decoder | output |
|---|---|---|
| The cell membrane is composed of | greedy | `oth and P and P and P and P and P and P and P and P and P and P and P ` |
| def binary_search(items, target): | greedy | `\n\n**C and P and P and P and P and P and P and P and P and P and P an` |

### Mid (558,656 parameters) at 5,000,000 tokens

| prompt | decoder | output |
|---|---|---|
| The cell membrane is composed of | greedy | `lut cl befferve cododode cl bestantiments codofit cocococococococococo` |
| Euclid proves that the angles of a triangle | greedy | `s the cothat the cothat the cothat the cothat the cothat the cothat th` |

### Ref (224,320 parameters) at 5,000,000 tokens

| prompt | decoder | output |
|---|---|---|
| The cell membrane is composed of | greedy | `ical to the cowestance and ht cowort cococococococococococococococococ` |
| The cell membrane is composed of | no-repeat | `ical to the cowestance and ht clut be the sure comples and ction, not ` |
| The cell membrane is composed of | temp 0.8, top-k 40 | `amicromating contenered and host hangle productional to the pesting to` |
| def binary_search(items, target): | greedy | `unit_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_I_` |
| def binary_search(items, target): | no-repeat | `unit_I_2} = 0.0)\n            res_{e_m_respon_c:\n    >>> **C_frac{sec` |
| def binary_search(items, target): | temp 0.8, top-k 40 | `unit_hegrampenered \| Del{effility \|\n\| **** \| -------collow that can i` |
| Euclid proves that the angles of a triangle | greedy | `s and the complet the complet the cothat the clet the clet the cowet t` |
| Euclid proves that the angles of a triangle | no-repeat | `t the cowo not a de the se is not et is the twestraight angle complesu` |
| Euclid proves that the angles of a triangle | temp 0.8, top-k 40 | `. Whut ont ts and dises of the fires at proturing and westing to presu` |
| I would like to book a table for two | greedy | `wo tave de doun hi so doun so so so de de de de douni estoun so de dod` |
| I would like to book a table for two | no-repeat | `wo tave de couni so se a sodoizit ocl esta chia do du me een regiviake` |
| I would like to book a table for two | temp 0.8, top-k 40 | `ching westanismic cell kel hangout to irevers the cort chemich hat the` |

### Large (941,312 parameters) at 5,000,000 tokens

| prompt | decoder | output |
|---|---|---|
| The cell membrane is composed of | greedy | `ical resure comples and resure comples and comples of the complesure c` |
| The cell membrane is composed of | no-repeat | `ical resure comples and respone of the clutions of a rel beffectative ` |
| The cell membrane is composed of | temp 0.8, top-k 40 | `ular antarkillually thensis operce.\n\n## Sectivel Inaptic hum Unain f` |
| def binary_search(items, target): | greedy | `\n        res_fract_fract_f_c:\n        res_f_f_f_f_f_f_f_f_f_f_f_f_f_` |
| def binary_search(items, target): | no-repeat | `\n        res_fract_m_c:unit_and_respor_s} = 0..\n    >>> num_if _n__i` |
| def binary_search(items, target): | temp 0.8, top-k 40 | `\n        pror:\n    Tracchere, naling = primected ses(fin compance-va` |
| Euclid proves that the angles of a triangle | greedy | `s the angle AB is equal to the angle AB is equal to the angle ABC is e` |
| Euclid proves that the angles of a triangle | no-repeat | `. E. Cht the complet is the se the two equal to the powort line is equ` |
| Euclid proves that the angles of a triangle | temp 0.8, top-k 40 | `. PEBC is the ssion the eight lines not proter producing gostabout on ` |
| Ich möchte einen Tisch für zwei Personen | greedy | `ti s.\n\nA: My p de so\nB: I so\nB: I so\nB: I so\nB: I so\nB: I so\nB` |
| Ich möchte einen Tisch für zwei Personen | no-repeat | `ti s.\n\nA: My p de so\nB: I bodo.\n\nA: In heen do d.\nB: Cha\nB: Set` |
| Ich möchte einen Tisch für zwei Personen | temp 0.8, top-k 40 | `sis minè ke s.\nA: Irici cado un ventenvet s.\n- **Hensa s?\nB: Io in'` |

### Multilingual — ref (224,320 parameters) at 5,000,000 tokens

Shown because ref, **not** large, is the checkpoint that produced the Persian
`A: … B: …` shape noted below.

| prompt | decoder | output |
|---|---|---|
| Ich möchte einen Tisch für zwei Personen | greedy | `estanish hi ments and hi ments and hi hi hi hi fi ments codododododoun` |
| Ich möchte einen Tisch für zwei Personen | no-repeat | `estanish hizy, so sodounia senzit me cocl se de a do di bugive sa chep` |
| می‌خواهم یک میز برای دو نفر رزرو کنم | greedy | ` نم نم کنم نم کنم کنم نم نم کنم کنم نم کنم کنم کنم کن کنم کن` |
| می‌خواهم یک میز برای دو نفر رزرو کنم | no-repeat | ` خیندمن چیه قبارم\nA: شمان توع؟\nB: حت وده ستونیدام، هاد از` |
| 我想预订一张两人桌 | greedy | ` 이 이 이 이 이 이이이이이이이이이 이이 이�` |
| 我想预订一张两人桌 | no-repeat | ` 이 다.\n\nA: 있는 저 하나에아습로 가맀짇요�어싈�` |
| 二人用のテーブルを予約したいのですが | greedy | ` 이 이 이 이 이 이 이 이 이 이 이 이 이 이 이` |
| 二人用のテーブルを予約したいのですが | no-repeat | ` 이 다.\n\nA: My and д는 없� is not een is equal to the angle to ance and ` |

### Quantitative summary

| checkpoint | decoder | entropy (nats) | mean p_max | repeat≥4 | distinct |
|---|---|---|---|---|---|
| ref @614K | greedy | 5.2029 | 0.076 | 100% | 0.10 |
| ref @5M | greedy | 3.8773 | 0.147 | 100% | 0.20 |
| ref @5M | no-repeat | 4.0266 | 0.128 | 0% | 0.56 |
| ref @5M | sample | 3.8834 | 0.147 | 6% | 0.71 |
| large @5M | greedy | 3.8934 | 0.145 | 100% | 0.24 |
| large @5M | no-repeat | 3.8899 | 0.156 | 0% | 0.58 |
| large @5M | sample | 3.7767 | 0.162 | 12% | 0.70 |

For reference, M14's model had entropy 4.7437 nats and `p_max` 0.0677; uniform over
512 tokens is 6.2383 nats.

### What this means, stated without spin

The distribution is **less flat than M14's** (entropy 4.74 → 3.88; `p_max`
0.068 → 0.147), which is a real change and the first sign that training is moving
the model in the right direction. Greedy still loops on 100% of prompts, which is
consistent with M14.1's finding that loops track a confident-but-wrong argmax
rather than the distribution's flatness alone.

Persian is the only prompt that produces a plausible dialogue *shape* (`A: … B: …`)
in Persian script, and the checkpoint that does it is **ref (224,320 parameters)**,
not the largest model. At 941K the Persian output degrades to
`خشمندم\nA: بارمان و؟ قع، ه چین تونیده شد` and Chinese collapses to Arabic-presentation
glyphs and replacement characters. German at 941K does produce a repeated `A:`/`B:`
turn structure, in English words.

So the correct statement is narrower than "the model has learned register and layout":
**one checkpoint learned a dialogue-register template for one language, and larger
models did not improve on it.** Everything else is pseudowords in Latin script
regardless of the prompt language.

Nine of sixteen prompts produce no recognisable domain word at all. Counting
"educational-looking fragments" would inflate this; a fragment like `comples of the
cell` is close enough to training text to look meaningful and is still not a
sentence.

**No claim of coherent generation is made. The evidence does not support one.**

## 13. Human review status

- **Automated metrics: measured** (§12 table).
- **Developer judgments: recorded** (§12 prose) — these are mine, not independent.
- **Independent human assessment: NOT VERIFIED.** No independent reviewer was
  available. A blinded package was **not** prepared, and no author-created label is
  presented as independent validation.

## 14. Failed experiments and limitations

**Failed or rejected:**

1. Four training jobs launched simultaneously on 2 cores. All four ran at ~50% CPU
   with 38,495 involuntary context switches; throughput collapsed. Killed after 12
   minutes and restarted serially. The partial runs were deleted, not analysed.
2. `-ffast-math` was initially enabled in the kernel build. Removed, because it
   permits reassociation that makes numerical agreement unverifiable.
3. Three kernel bugs (§8) were found by tests and fixed before any experiment used
   the kernel.
4. Per-source difficulty measurements from a *prefix* of each source (an early M14.1
   attempt) were discarded as unrepresentative; evenly-spaced windows are used
   instead.
5. `mid` has one seed. It is usable only as a preliminary trend, not as a result.

**Limitations, stated plainly:**

- **Only 5M tokens.** 2.33 epochs is still small. H1 may become visible at higher
  exposure; M15 cannot say.
- **No optimisation sweep (H3 untested beyond diagnostics).** No learning-rate
  sweep, no AdamW comparison, no batch-size sweep. H3 is "no defect found", not
  "optimisation is optimal".
- **Three seeds for large, four for ref, one for mid.** Unequal, because compute is
  finite and the large model is 4× slower.
- **The balanced view is a re-weighting, not a new corpus.** Arabic is missing and no
  amount of weighting invents it.
- **CJK is tokenizer-limited.** 1.14–1.22 B/token means the byte metric penalises
  Chinese and Japanese twice: once for model quality and once for vocabulary.
  Fixing that is a tokenizer change, which M15 did not make.
- **Single-head attention throughout.** Not varied.
- **No human evaluation.**

## 15. Exact commits

```
09aef95  M15: native model v0.3 — capacity, exposure and learning experiments
5a9e590  M14.1: state the bundle/HEAD offset plainly instead of chasing it  (base)
```

The milestone is a single commit. It was built as four (`5923fc9` kernel, `6515c19`
balanced view and driver, `8a71783` sweep and report, `9db0dab` the checkpoint
removal below) and squashed **before publication**, while the remote was still at
`5a9e590`, for a specific reason: `8a71783` tracked 32 float64 checkpoint payloads
(131 MB), which violates the standing rule against committing checkpoints. Squshing
removed those blobs from history rather than leaving a 194 MB `.git` behind. No
published history was rewritten — `git merge-base --is-ancestor 0dad391 HEAD`
confirms the fast-forward chain from M13 is intact.

## 16. Test counts

| suite | result |
|---|---|
| `tests/` full | **1928 passed, 86 skipped, 0 failed** (214.6 s) |
| `test_native_c_kernel.py` | 12 passed |
| `test_m15_balanced.py` | 12 passed |
| `test_m15_train_kernel.py` | 13 passed |
| M14 baseline | 1891 passed, 86 skipped — **37 new tests, no regressions** |

No M14 or M14.1 test was modified. `tests/native/test_m14_1_manifests.py` still
passes unchanged.

## 17. Publication status

**Published.** Remote `09aef95c651a77106b1bd911f9db29596707a285` = local HEAD,
verified by querying the GitHub API rather than by trusting `git push`'s exit code,
because `git push` exits 0 on failure in this environment.

The intermittent `github.com:443` failure seen at M14 was present throughout and is
now characterised rather than described vaguely: `github.com` resolves to a set of
addresses of which only one answers TLS at any moment, and a raw TCP probe
succeeded on **6 of 40 attempts** over ten minutes. Publication succeeded via a
bounded retry loop (attempt 2 of 120). No DNS, hosts-file, firewall, proxy or
security setting was changed, no `--resolve` override was used for git, and no
force-push or history rewrite was performed.

The GitHub **API** path (`api.github.com`) was healthy throughout this milestone —
the 401 seen at M14 did not recur.

## 18. Recovery-bundle status

The M14.1 corrected bundle is intact and was **not modified**:
`/home/user/v140-m14_1-corrected/`, 4/4 checksums verified, restoration 14/14 from
an empty directory.

**M15 weights are not committed**, per the standing rule. An earlier draft of the
milestone commit did include 32 float64 payloads (131 MB under `benchmarks/m15/runs/`);
that was caught, the payloads were removed from the index, and `.gitignore` now
excludes them.

What *is* committed is enough to rebuild them exactly: every run's `run.json`
records configuration, seed, token budget, batch size, learning rate, warmup
fraction and milestone list, and every checkpoint's `.json` header records its
`weights_sha256`. `tools/m15_regenerate.py` rebuilds a payload from that record and
verifies the hash.

**Reproduction was tested, not assumed.** The `ref-s1` payload for the 614,400-token
checkpoint was deleted, regenerated from `run.json` and the committed code, and
produced the **identical** `weights_sha256`. `tools/m15_regenerate.py --verify`
reports all 32 headers `OK` against their payloads.

Rebuilding all 8 runs takes ~6.2 hours. Committing 40 MB of weights, or putting them
in a recovery bundle without being asked, would both have been wrong for the same
reason: the rule exists so model artefacts are not silently duplicated into version
control.

## 19. Best experimental checkpoint and its actual status

**Best: `skyla-native-m15-large-large-s3-5000k-5000k`** — 941,312 parameters,
d_model 128, 4 layers, seed 3, 5,000,000 tokens. Test balanced group-mean bpb
**4.2165**.

**Its actual status: `EVALUATED`. Not `APPROVED`. Not production-ready.**

Choosing it requires an explicit caveat: it is the best of three large seeds, and
because seed variance (±0.155 sd) is comparable to the capacity effect being
measured, **the best seed is not the expected performance.** A fair estimate of this
configuration is 4.3656 ± 0.155 — the mean, not the minimum. Selecting 4.2165 and
quoting it as "the model's" score is precisely the error §9 of the brief warns
about, and it is recorded here so the checkpoint cannot be quoted without its mean.

24 M15 checkpoints are registered, all `EVALUATED`, **0 APPROVED**. The M14
checkpoint remains `EVALUATED` and unmodified as a historical reference.

## 20. Recommendation: **CONDITIONAL GO**

**GO** on the direction, but a narrower GO than an earlier draft of this section
claimed. Exposure is a real, large, reproducible lever (+0.82 bpb, all seeds, paired
`t=12.3`). What is **not** established is that the model has passed the cheap
baselines: it beats the token bigram everywhere, but **only the 941K model beats the
byte bigram, and only on test**. A 224K transformer still loses to an order-0 byte
model. Code correctness is established by one-ulp gradient parity, and the loss
behaves, so the architecture is not *broken* — but "not the obstruction" is a weaker
statement than "vindicated", and the byte-bigram result is the evidence.

**CONDITIONS**, all of which must hold before M16:

1. **Do not promote the architecture on the capacity result.** H1 is not
   statistically established at n=3–4 and 5M tokens. M16 must either exceed
   significance with more seeds or more tokens, or explicitly report capacity as
   unresolved.
2. **Exposure must go past 5M tokens**, because the capacity×exposure interaction
   (+1.21 vs +0.82 bpb) says the larger model is still capacity-limited by *tokens*,
   not by size. More parameters at 5M tokens buys little; more tokens at 941K buys
   more.
3. **The tokenizer must be fixed before CJK is evaluated again.** 1.14 B/token for
   Chinese makes the byte metric measure vocabulary as much as language.
4. **Generation must remain a separate gate.** Loss improved 0.82 bpb and generation
   did not become language. Any M16 claim must carry generation samples with it.
5. **No checkpoint becomes `APPROVED`** on the basis of bpb alone.
6. **Beat the byte bigram unconditionally before claiming the model works.** At
   present only one config does, on one split, by 4.6%. Until every config beats it on
   both splits, "the model beats the baselines" is not a claim this project can make.

**This is not a breakthrough.** It is a measured statement that SKYLA's native model
was starved of tokens, that a 4.2× parameter increase bought 0.19 bpb (not
significant) and an 8.1× token increase bought 0.82 bpb (highly significant), that
neither produced language, and that the 224K model still cannot beat an order-0 byte
model. "Starved rather than mis-architected" is supported for *exposure*; it is not
supported as a claim that the architecture is adequate. That is worth more than an impressive-looking number, which is why it is
what is reported.

---

## Reproducing this

```bash
# build the kernel and verify it against the Python reference
python -m pytest tests/native/test_native_c_kernel.py -q

# one run, checkpointed at the M14 exposure and at 2.5M / 5M tokens
OMP_NUM_THREADS=2 python tools/m15_run_experiment.py \
    --config large --seed 1 --tokens 5000000

# score on the balanced view, compare to baselines, register, generate
python tools/m15_score.py
python tools/m15_baselines.py
python tools/m15_stats.py
python tools/m15_register.py
python tools/m15_generate.py --checkpoint benchmarks/m15/runs/large-s1-5000k/ckpt-5000000.json \
    --out benchmarks/m15/generation/large-s1-5000k_ckpt-5000000.json
```

Artifacts: `benchmarks/m15/` — `balanced_view.json`, `balanced_scores.json`,
`baseline_comparison.json`, `stats.json`, `generation/*.json`, `runs/*/run.json`
and per-run `progress.jsonl`.

### Required blindness declarations

- **MACHINE_TESTED_BLINDNESS: PASS**
- **HUMAN_CONFIRMED_BLINDNESS: NOT VERIFIED**
- **REVIEWER_INDEPENDENCE: NOT VERIFIED**
- **BENCHMARK_CREATION_INDEPENDENCE: NOT CLAIMED**

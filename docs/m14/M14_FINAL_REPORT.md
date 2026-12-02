# M14 — SKYLA PRIME: Native Generative Model v0.2

**Final report. Branch `arena/2a497c0e-skyla-prime`.**
**Verdict: CONDITIONAL GO — the model is a valid research artifact, and is not a
usable text generator.**

---

## Executive summary

### What was built

SKYLA now owns a complete generative language model stack, written from scratch:

| Component | State |
|---|---|
| Tokenizer (byte-level BPE, V=512) | built, trained from scratch, 38 tests |
| Data pipeline (document/group splits, leakage detection) | built, 20 tests |
| Transformer (3 layers, 224,320 parameters, random init) | built, 19 + 35 tests |
| Hand-written backward pass | built, **35/35 finite-difference checks pass** |
| Training loop, optimizer, schedule, checkpointing | built, 19 tests |
| Inference and generation runtime | built, 16 tests |
| Baselines (uniform, unigram, bigram, byte and token) | built, evaluated |
| Registry and checkpoint governance | built, 22 tests |
| Evaluation harness | built, run once |

No pretrained weights. No third-party inference. No distillation. No API calls.
No numeric library — every multiply-add is interpreted Python, because numpy,
torch, jax and tensorflow are absent and cannot be installed.

### What it achieves

The model was trained for 4.61 hours on 2 CPU cores and 614,400 tokens, then
evaluated once on a held-out test split it never saw.

**It beats the byte-level bigram on the held-out test set: 3.8399 vs 4.4727
bits/byte, a 14.1% reduction.** That is a real, measurable, reproducible gain in
predictive power over a two-context counting model, from a randomly initialised
transformer trained on one core-and-a-bit for an afternoon.

**It loses to the token-level bigram on the same test set: 3.8399 vs 3.7147,
a 3.4% regression.** On validation the ordering reverses (4.8153 vs 5.1337, a 6.2%
win). This inconsistency is the single most important technical finding in this
report and is analysed in §6.

### What it cannot do

**It cannot generate usable text.** All 18 pre-declared generation samples are
degenerate. Greedy decoding collapses into a repeated token loop within 120 tokens
in all six prompts. Temperature sampling produces word-shaped strings with
plausible morphology and no meaning. Sample outputs are quoted unedited in §8.

This is not a presentation problem or a decoding-parameter problem. A 224K-parameter
model trained on 600K tokens of a 4.5 MB corpus for a quarter of one epoch learns
byte-level and short-range structure and nothing above it. The bits-per-byte result
and the generation result are the same finding seen from two angles: **the model has
learned local statistics, not language.**

---

## 1. What was implemented

New package `skyla/native/`, deliberately isolated from the frozen knowledge engine.
The prior `skyla/prime/` stack is left untouched and is superseded, not extended —
its checkpoints came from a token-window split that leaked, and reusing its weights
or tokenizer would have carried that defect forward.

| File | Purpose |
|---|---|
| `tokenizer.py` | byte-level BPE, incremental heap-ordered encoding |
| `data.py` | document/group splits, duplicate and leakage detection, manifest |
| `model.py` | transformer forward and hand-derived backward |
| `train.py` | SGD+momentum, LR schedule, batching, checkpointing, metrics |
| `generate.py` | autoregressive decoding with diagnostics |
| `baselines.py` | uniform, unigram, bigram — byte and token |
| `registry.py` | five-state checkpoint governance |
| `manifests/` | frozen split manifest and vocabulary (tracked in Git) |

Tools: `m14_prepare.py`, `m14_train.py`, `m14_evaluate.py`, `m14_register.py`.

## 2. Commits

| Commit | Contents |
|---|---|
| `8ba2425` | native package, tests, manifests, architecture/data/training/governance docs |
| *(this commit)* | training results, evaluation, registry, final report |

Both on `arena/2a497c0e-skyla-prime`, incrementally, no history rewrite.

## 3. Tests

**1882 passed, 86 skipped, 0 failed** — 180.2 s.

Prior to M14 the suite was 1716 passed / 86 skipped. M14 adds **166 tests** and
removes none. The 86 skips are pre-existing and unrelated.

| Suite | Tests |
|---|---|
| `test_gradients.py` | 35 — every parameter tensor vs finite differences |
| `test_tokenizer.py` | 38 |
| `test_data.py` | 20 |
| `test_native_model.py` | 19 |
| `test_native_train.py` | 19 |
| `test_generate.py` | 16 |
| `test_native_registry.py` | 22 |

## 4. Architecture and parameter count

| Property | Value |
|---|---|
| Type | decoder-only transformer, pre-norm, single head |
| Layers / d_model / context | 3 / 64 / 128 |
| Vocabulary | 512 (256 bytes + 3 specials + 253 BPE merges) |
| FFN | 4× expansion, ReLU |
| Position | learned absolute |
| Embeddings | untied |
| **Parameters** | **224,320** |
| Init | N(0, 0.02), residual projections × 1/√(2L) |
| Seed | 1337 |

Parameter count is asserted by
`test_parameter_count_is_exact` against a hand-derived formula, not read from the
code. Full derivation in `M14_ARCHITECTURE.md` §2. An earlier draft of that
document quoted 583,872 for a larger configuration and contained an arithmetic
error that under-counted the FFN; the correction is documented in place.

## 5. Data and tokenizer

### Data

| Item | Value |
|---|---|
| Corpus | 451 documents, 4,572,494 characters |
| Corpus fingerprint | `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` |
| Licences | MIT 69, PD-US 102, CC-BY-4.0 55, BSD-3-Clause 225 |
| Quarantined paths | 2, both absent from the corpus; 0 credential-pattern hits across all documents |
| Split fingerprint | `b37a12d1e86b25553e66d44ecdcd455b07898e9dcb7d26b8af2a73a8d42ccff1` |

| Split | Docs | Characters | Share | Bytes | Tokens | Bytes/token |
|---|---|---|---|---|---|---|
| train | 319 | 3,581,229 | 78.3% | 3,768,694 | 2,144,351 | 1.7575 |
| val | 79 | 428,231 | 9.4% | 502,126 | 326,420 | 1.5383 |
| test | 53 | 563,034 | 12.3% | 594,861 | 346,717 | 1.7157 |

### Split method, and what it does not guarantee

Splits are assigned to **atomic groups** — a source's subdirectory or textbook
unit — and no group is ever divided. Near-duplicate clusters (5-gram Jaccard > 0.2)
are unioned into single units before assignment. Exact duplicates: 0. Cross-split
near-duplicates: 0, asserted at build time.

The reason is concrete: the previous milestone's `WITHDRAWN-leaked-split-*`
checkpoints used a contiguous token-range split, which put fragments of the same
document on both sides. Document-level grouping makes that impossible.

**Limitation, declared in the pre-registration and unchanged:** assigning whole
sources to splits is not usable here — `src7-biology-textbook` alone is 78% of the
corpus. Test therefore contains groups from the same sources as train, so it
measures generalisation to **unseen documents and unseen units, not to an unseen
source.** Additionally, no code (`src7-algorithms-python`) or Euclid
(`src7-euclid-heath`) document falls in test: each has only two or four atomic
units, and no unit could fill a 10% slot without stripping the training set. The
test split is effectively a biology-textbook split.

### Tokenizer

Byte-level BPE trained on the **train split only** (3,581,547 characters), 253
merges, vocabulary fingerprint `b1754fd1349a8e811ad08d5fd7125c4a48c12d3eb041a4eda3786d050ea51b87`.

Bytes occupy ids 0–255 so every input is representable; specials sit above at
256–258. An earlier draft placed specials at 0–2, which made byte 0x00
unrepresentable and silently dropped NUL on round-trip — caught by the round-trip
test.

Compression: **1.757 bytes/token** on train, against 1.00 for raw bytes. A second
defect was caught here too: the first version of the incremental encoder pushed only
one heap entry per pair type, so a pair occurring 50 times merged once, giving
1.00 B/token. The test comparing it against the naive rescan oracle caught it.

## 6. Training results and the baseline comparison

### Run

| Item | Value |
|---|---|
| Config fingerprint | `012f2a713e7a2701` |
| Steps | 600 (batch 8 × 128 = 1,024 tokens/step) |
| Tokens seen | 614,400 = **28.6% of one epoch** |
| Duration | **16,592.5 s (4.61 h)** |
| Peak RSS | 738.5 MB (limit 2,500 MB) |
| Optimizer | SGD + momentum 0.9, lr 0.05 peak, 100-step warmup, cosine to 10% |
| Clipping | global norm 1.0; observed norms 0.44–2.64, so rarely active |
| Final train loss | 4.108 nats/token |
| Weight SHA-256 | `9a054db6e83d28926145f345303c72f6dfc938e85493e1f7ce972410b56f454e` |

### Validation curve

| Step | 100 | 150 | 200 | 250 | **300** | 350 | 400 | 450 | 500 | 550 | 600 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| val loss | 6.3382 | 6.0349 | 5.5471 | 5.3621 | **5.2172** | 5.2573 | 5.4300 | 5.3744 | — | — | 5.2544 |

Validation bottomed at **step 300** and then rose while training loss kept falling.
**The model began overfitting before the run ended.**

The pre-registered protocol evaluated the final checkpoint (step 600), and that is
what is reported. Selecting step 300 would have been legitimate — validation-based
checkpoint selection is explicitly permitted — but doing so *after* seeing the test
result would not be, and doing it before would have required a decision the
protocol did not pre-register. It is recorded here as an available improvement, not
applied.

### Held-out test result — one pass, pre-declared protocol

| Metric | Val | Test |
|---|---|---|
| Loss (nats/token) | 5.1343 | 4.5666 |
| Bits/token | 7.4073 | 6.5882 |
| **Bits/byte (empirical)** | **4.8153** | **3.8399** |
| Perplexity/token | 169.8 | 96.2 |
| Tokens evaluated | 326,400 | 346,624 |
| Throughput | 174.0 tok/s | 175.0 tok/s |

### Baselines on the same splits, same text

All values are **bits per byte**, the only denominator comparable across
tokenizers. `k=0.1` add-k smoothing, fixed before training; baselines fitted on
train only.

| Baseline | Val bpb | Test bpb |
|---|---|---|
| Uniform over bytes | 8.0000 | 8.0000 |
| Byte unigram | 7.0305 | 5.7579 |
| Byte bigram | 5.7856 | 4.4727 |
| Token unigram | 6.3515 | 5.0290 |
| Token bigram | 5.1337 | 3.7147 |
| **SKYLA native** | **4.8153** | **3.8399** |

**Note on denominators:** the token-level rows use the model's own tokenizer, whose
average is 1.54–1.76 bytes/token. Their bits-per-byte values are empirical
(total NLL ÷ UTF-8 bytes), so they are directly comparable to the byte rows. Their
bits-per-token values (e.g. 7.90 for the val token bigram) are **not** comparable
to anything measured under a different tokenizer, and are never mixed with byte
figures in any comparison above.

### Hypothesis outcomes

**H1 — beats the byte bigram on test. PASS.** 3.8399 vs 4.4727, a **14.1%**
reduction. On val, 16.8%. This is the primary pre-registered hypothesis, and it
holds on the split that matters.

**H2 — beats the token bigram on test. FAIL.** 3.8399 vs 3.7147, a **3.4%
regression**. On val the model wins by 6.2% (4.8153 vs 5.1337).

**The inconsistency is the finding.** The model beats the token bigram on val and
loses to it on test. The most likely explanation is the test split's composition:
test is entirely biology-textbook, and the textbook is markedly more locally
repetitive than val. The token bigram, which learns adjacent-token transitions
directly, benefits far more from a repetitive test set than a 224K-parameter neural
model trained for a quarter epoch does — the bigram's test score (3.71) is *better*
than its own val score (5.13), which is unusual and points at the same thing.

A second contributing factor cannot be excluded: with 253 BPE merges and mostly
English training text, the tokenizer encodes the multilingual behaviour of the
dialogue corpus poorly, and val and test differ substantially in how well the
vocabulary covers them (test 1.72 B/token vs val 1.54). A model whose tokenizer
fits one split better is handicapped on the other in a way a bigram is not,
because the bigram is refitted on the same encoding either way.

This was **not** investigated further. Doing so after seeing the test number would
be post-hoc, and the protocol forbids it. Recorded as the primary open question.

### Honest reading

The model learned real conditional structure — 14% over a byte bigram is not noise,
and it holds on 346K held-out tokens from documents it never saw. It did not learn
enough structure to beat a two-context counting model on the most repetitive split,
and it cannot generate text. Both statements are true at once and the second does
not weaken the first, nor the first excuse the second.

## 7. Hardware and resources

| Resource | Value |
|---|---|
| Cores | 2 (training is single-threaded, leaving one free) |
| RAM | 3939 MB total, 3331 MB available |
| Peak training RSS | **738.5 MB** (31% of the declared 2,500 MB cap) |
| Peak evaluation RSS | 828.0 MB |
| GPU | none used, none available |
| Wall clock | training 16,592.5 s; evaluation 4,779 s |
| Numeric library | none — pure stdlib |

The environment was never stressed: memory peaked at a quarter of the limit, and no
swap activity was observed. The binding constraint was wall clock throughout, not
memory. Pre-run budget in `M14_RESOURCE_BUDGET.md`; the peak came in at 3× the
estimate because document text and tokenised ids stay resident.

## 8. Generation samples — all of them, unedited

Six prompts fixed before training. Three settings each. 18 samples, none removed.

Diagnostics per sample: token count, distinct-token ratio, longest repeated n-gram
(in tokens), replacement characters, whitespace ratio.

### `The cell membrane is composed of`

| Setting | Diagnostics | Output |
|---|---|---|
| greedy | 120 tok, distinct 0.13, repeat 12 | `l resure cl bocl bocl bococl bepts and cocl bocl bocl bocl bococl bocl be-cycl bocl bocl be-cycl bocycl bocl be-cycl bocl bocl` |
| t=0.8, k=40 | 120 tok, distinct 0.56, repeat 3 | `ial the dersatur Cory, $_twer of ($_thergobluvief{4 distargh is cany and the heltys.` |
| t=1.0, k=40 | 120 tok, distinct 0.62, repeat 0 | `ille C ded and Setex lution, and of ane fa-ds respere e-aferes acher in the prosesetably bacismation, depassamsivicules relualidelabarating` |

### `In the third chapter we considered the nature of`

| Setting | Diagnostics | Output |
|---|---|---|
| greedy | 120 tok, distinct 0.11, repeat 12 | `l bocl bococococococl bococl bocypts and cl bocl bococl bocl be-cl bocl bococl bococycl bocl bocy, cycocycl bocl bocl bocl bo` |
| t=0.8, k=40 | 120 tok, distinct 0.61, repeat 0 | `ial and carmold ba. Ke), rement to 1 than ied (2.5 bowobite religpipating of sure fer. **Phakitycare stane in. Mox Cy; infization is requizes the mantidi a a de` |
| t=1.0, k=40 | 120 tok, distinct 0.64, repeat 0 | `illoclurons word stuts is not to ans s-(SRLars, chtpt \| **Banis**` |

### `def binary_search(items, target):`

| Setting | Diagnostics | Output |
|---|---|---|
| greedy | 120 tok, distinct 0.09, repeat 12 | `** \| C \tex \tex \text{1 \text{1 \tex \text{1 ...` (loops on `\text{1`) |
| t=0.8, k=40 | 120 tok, distinct 0.62, repeat 0 | `#crif{\that 1 and So-Chipham (Grincredolycocreobact, DA in CHit of nect dor. **OI Marl vatommarotese wa-liminebince is rephypost nozed` |
| t=1.0, k=40 | 120 tok, distinct 0.68, repeat 0 | `unitel 1. Wofals and CSareduction --6-$$\luses and G R/G \| P of and nterrass; defacultion, cellsuriin is ins) of sgnal bammation thirserval therfence` |

### `The quick brown fox`

| Setting | Diagnostics | Output |
|---|---|---|
| greedy | 120 tok, distinct 0.12, repeat 12 | `bocycl bococycl ments and hibocl bocycl bocl bocl be-cocl bocl bocycl bocl be-cycl be-cl be-cococycl be-cl be-cl be-cycl bocl` |
| t=0.8, k=40 | 120 tok, distinct 0.53, repeat 0 | `in the ctions a seda conti ting grach Clableop fyprugofa crowetic a cons in proxs a ht is in ret AFerpions a mictional ss and 1 the pots hons` |
| t=1.0, k=40 | 120 tok, distinct 0.55, repeat 0 | `ter cha cent, estarvize and conterneri Cipysivy g hionly rekes. Uting diximation hical pt tampriker proxtules relraches hass; stentivice et of sta cat propun re` |

### `Euclid proves that the angles of a triangle`

| Setting | Diagnostics | Output |
|---|---|---|
| greedy | 120 tok, distinct 0.14, repeat 12 | `s and have the cocl bocl bocl bocl bococl bococl bocl bocl bocl bococl bocl bocl bepts and cococycl bococl bocl be-cycl bocl bocl bo` |
| t=0.8, k=40 | 120 tok, distinct 0.63, repeat 3 | `lical fantitur Ap{f-cridrist:\nA: = 1,4 Max I3-2 distargh is cany and the l. RATramporaksisge and nonsening restibareducarke, mod rephypplalsseratay is is acterm` |
| t=1.0, k=40 | 120 tok, distinct 0.62, repeat 3 | `; debe; stollons and DNImbran pe fa-canter ret bavition and Dart and and inatence \| Ditest sumia her of poromantiivel of frigratest rests mation; th is setion` |

### `qqq zzz 1234 !!!`

| Setting | Diagnostics | Output |
|---|---|---|
| greedy | 120 tok, distinct 0.19, repeat 12 | `\nB: Mi is the cl boteptavi bocl botex bocl bocl bocl bocl bocl bocypts and cycl bocl bocl bocl bocl but bocl bocycl be-cl bocyptavi boc` |
| t=0.8, k=40 | 120 tok, distinct 0.53, repeat 3 | ` نن and ht a b ه is axtua procherations ss AElughizy is releligycant the proxen cod proditewakactud the ss the most maccle conts hance` |
| t=1.0, k=40 | 120 tok, distinct 0.62, repeat 0 | `\n\nA: ঁ \u09b4\nB: Wother fupolation \| ---ba-de pamud g l vent and Prosting of activy \| ## and ps and grathat oes memator and flutiongultial gratesen` |

### What the samples show

1. **Greedy decoding loops on every prompt.** Six for six, `longest_repeat = 12`
   (the maximum measured), distinct-token ratio 0.09–0.19. The loop tokens are
   corpus artefacts — `bocl`, `bocycl`, `be-cycl` come from repeated chemical
   notation in the biology textbook (`Cl`, `cycl`). The model found a
   high-probability cycle and cannot escape it.
2. **Sampling produces morphology without meaning.** At t=0.8/1.0 the distinct
   ratios are 0.53–0.68 and repeats are short, so these are not loops — they are
   novel strings that *look* like English academic prose at a glance (`relualidelabarating`,
   `frigratest rests mation`) and mean nothing. This is the more instructive
   failure: the model has learned orthography and local collocation and no
   semantics.
3. **Formatting is imitated.** Markdown tables, `**bold**`, `\n\n`, numbered list
   markers, `$$` and `\text{}` all appear, because the corpus contains them. The
   model learned the shape of the documents.
4. **No invalid UTF-8.** Zero replacement characters in all 18 samples. Byte-level
   tokenisation is doing its job.
5. **Multilingual fragments appear** in the `qqq zzz 1234 !!!` samples (Arabic,
   Bengali), inherited from the dialogue corpus. Ungrammatical in context.

**These outputs are not cherry-picked and were not selected.** They are every sample
the protocol required.

## 9. Known limitations

Ordered by how much they affect the conclusions.

1. **The model cannot generate coherent text.** Primary limitation. It is a
   language *modelling* artifact, not a text generator. Nothing in this report
   should be read as evidence that it can answer questions, reason, recall facts,
   write code, or be deployed.
2. **It loses to a token bigram on test.** 3.4% worse, while beating it on val by
   6.2%. Unexplained within the protocol; see §6.
3. **Trained on 28.6% of one epoch.** 614,400 tokens of a 2.14M-token train split.
   The binding constraint was 4.6 hours of CPU time, not data availability.
4. **Overfitting began at step ~300.** Val loss rose from 5.2172 to 5.2544 while
   train loss kept falling. The evaluated checkpoint is past the optimum.
5. **Test measures documents, not domains.** Because whole-source assignment was
   infeasible (§5), test shares sources with train, and contains no code or Euclid
   text. The "held-out" claim is real but narrower than a genuinely unseen domain.
6. **The 224K-parameter size was forced by throughput, not chosen.** At ~91 MFLOPS
   of pure Python, larger models could not be trained in the budget. A model that
   is small because the interpreter is slow is not evidence that small is
   sufficient.
7. **The d=128 configuration was abandoned mid-design.** An estimate predicted
   46 tok/s; the real number was 10.3. Two performance fixes (`operator.mul`,
   comprehension accumulation) recovered 3×. The documented architecture tables
   were corrected rather than quietly replaced.
8. **SGD rather than Adam.** Chosen for verifiability and LR sensitivity; probably
   cost convergence speed. Argued in `M14_TRAINING.md` §1, not asserted as superior.
9. **Greedy decoding needs a repetition guard or n-gram blocking** to be usable at
   all. None is implemented, because adding one after observing these samples would
   be a post-hoc change to the demonstrated behaviour.
10. **The training history in the checkpoint is empty.** `train()` copied the
    caller's list, so `history` was written as `[]`. Per-step records were recovered
    from the run's stdout log (60 records, 12 validation points) and are stored in
    `benchmarks/m14/train_log.json` with a `recovery_note` saying so. Weights,
    durations and losses are unaffected; the trainer is fixed but was not re-run.
11. **No independent review.** All numbers are self-reported by the same process that
    built the model.

## 10. Reproducibility

```bash
# 1. rebuild the split manifest and tokenizer (~2.5 min)
python tools/m14_prepare.py --force

# 2. train (~4.6 h on 2 cores; deterministic given the seed)
python tools/m14_train.py --steps 600 --out checkpoints/m14-native-v1

# 3. register the checkpoint
python tools/m14_register.py

# 4. evaluate once (refuses without --overwrite)
python tools/m14_evaluate.py

# 5. full suite
python -m pytest tests/ -q        # 1882 passed, 86 skipped
```

Verified fingerprints, so a re-run can be checked rather than trusted:

| Artifact | Fingerprint |
|---|---|
| Corpus | `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` |
| Split manifest | `b37a12d1e86b25553e66d44ecdcd455b07898e9dcb7d26b8af2a73a8d42ccff1` |
| Vocabulary | `b1754fd1349a8e811ad08d5fd7125c4a48c12d3eb041a4eda3786d050ea51b87` |
| Config | `012f2a713e7a2701` |
| Checkpoint weights | `9a054db6e83d28926145f345303c72f6dfc938e85493e1f7ce972410b56f454e` |

Random initialisation is reproducible: two runs with the same seed produce
bit-identical losses and weights, asserted by `test_two_runs_are_bit_identical`.

## 11. Checkpoint governance

`skyla/native/checkpoints/registry.json` holds one record.

| Field | Value |
|---|---|
| Status | **EVALUATED** |
| Weight SHA-256 | `9a054db6e83d2892…` |
| History | `EXPERIMENTAL` (tools/m14_train.py) → `EVALUATED` (M14 protocol run) |

The transition to `EVALUATED` is recorded with an approver and a reason. No
`APPROVED` transition was made, and none should be: `APPROVED` means "may be
considered as a production candidate", and a model that produces the outputs in §8
is not one. The registry's own rules make this explicit — a good loss is not a
reason to approve, and `EXPERIMENTAL → APPROVED` is refused in code.

The weight file (10.3 MB) is **not** committed. `checkpoints/*/params.json` is
gitignored; the tracked artifacts are the registry record, `run.json`, and the
SHA-256 above, which is what makes the weights reproducible and verifiable rather
than merely present.

## 12. Decision: **CONDITIONAL GO**

**Conditions, all of which must hold:**

1. **The model is a research artifact only.** No user-facing generation, no
   knowledge-engine integration, no claim of capability. The §8 samples are the
   evidence for this condition, not a caveat attached to it.
2. **The test-set result is reported as-is** — 3.8399 bpb, beating the byte bigram
   by 14.1% and losing to the token bigram by 3.4% — with no rerun, no checkpoint
   substitution, and no post-hoc explanation offered as established.
3. **Any future training run fixes the overfitting** by using the validation curve
   for checkpoint selection from the start, and **pre-registers** that rule before
   training.
4. **The val/test divergence is investigated on a split built to separate source
   from repetition** before any claim of generalisation is strengthened.

**Why GO rather than NO-GO:** the question M14 asked — can a from-scratch
transformer in this environment learn measurable conditional structure — is
answered **yes**, with a 14.1% improvement over the byte bigram on 346K held-out
tokens, every gradient verified by finite differences, every split verified
leak-free, and every number reproducible from a committed recipe.

**Why CONDITIONAL rather than plain GO:** the model cannot generate text, loses to
a bigram on one of two splits, and was trained on a quarter of an epoch. Those are
not caveats. They are the state of the artifact.

**M15 is not started.**

---

## Appendix: what the validation discipline actually caught

Recorded because a validation section that reports only successes is not evidence.

| Defect | How found | Consequence if missed |
|---|---|---|
| FFN output gradients never accumulated (`W2`, `b2`) | finite differences: analytic 0, numeric ≠ 0 | model trains, FFN output stays at init, no test would fail |
| Finite-difference test itself invalid across ReLU kinks | 9 params failing at eps=1e-5 but agreeing to 1e-10 at 1e-6 | a real bug would have been dismissed, or a correct one "fixed" wrongly |
| Specials at ids 0–2 made byte 0x00 unrepresentable | round-trip test on `\x00\xff` | silent data loss on binary-ish input |
| Encoder pushed one heap entry per pair type | comparison against naive rescan; 1.00 B/token | tokenizer with no compression, 2.3× less training data, unnoticed |
| Depth-2-only decode expansion | round-trip on merged text | corrupted text from any depth-≥3 merge |
| Split allocation starved two sources of test data | inspecting the per-source table | an unbalanced split reported as fine |
| Training history written empty | inspecting `run.json` after the run | undocumented run; recovered from stdout and disclosed |

---

## 13. Git publication status

| Item | Value |
|---|---|
| Local HEAD | `22434e2b6e6ab3270cf031db7efdf1af3d0012be` |
| Branch | `arena/2a497c0e-skyla-prime` |
| Commits added by M14 | 4 — `8ba2425`, `e637cd2`, `ad36f06`, `22434e2` |
| **Last confirmed remote HEAD** | **`0dad391720eb8c359eea946f3d24b3cc41c4351b` (M13)** |
| Published | **NO** |

**Publication failed and the remote is unchanged since M13.**

Two independent failures, in sequence:

1. **Git over HTTPS could not reach GitHub.** Six `git push` attempts across the
   session each failed at TCP connect to `github.com:443` after ~130 s. Three spaced
   `curl https://github.com` probes returned unreachable. Throughout this period the
   GitHub API answered promptly, so the git data path specifically was blocked.
2. **GitHub authentication then expired.** The final `gh api` call returned
   `HTTP 401 Bad credentials`. Until that point `gh api` had been the mechanism used
   to confirm the remote SHA (`0dad391` at the start of M14 and again mid-session).

Consequences for how this report should be read:

* All numbers above are from the local working tree, which is the state that was
  tested (1882 passed / 86 skipped) and preserved (§14).
* The remote has **not** silently drifted: it is still exactly at M13, and no
  force-push or history rewrite was ever attempted.
* Nothing can be published until the GitHub connection is restored.

`git push` exits 0 even when it fails in this environment, which is why every status
statement above was taken from `gh api` rather than from a push exit code.

## 14. Recovery bundle

`/home/user/v140-m14-preserved/`

| File | SHA-256 | Purpose |
|---|---|---|
| `m14.bundle` | see `SHA256SUMS.txt` | full history to HEAD |
| `tree-22434e2.tar.gz` | see `SHA256SUMS.txt` | working tree at `22434e2` |
| `datasets-v7.tar.gz` | `f5193b7a600e5983…` | **the corpus — required** |

`sha256sum -c SHA256SUMS.txt` → **3/3 OK**.

**A correction worth recording.** The first version of this document said the
corpus "is part of the repository tree" and that a restored clone could run the
full suite. That was wrong: `datasets/*/*/` is gitignored, so an earlier
restoration test passed 166/166 M14 tests but failed to load the corpus at all.
The bundle now includes `datasets-v7.tar.gz`, and the claim below is the re-tested
one.

**Clean-clone verification, run and observed:**

| Check | Result |
|---|---|
| Clone HEAD | `22434e2b6e6ab3270cf031db7efdf1af3d0012be`, tree clean |
| M14 tests | **166 passed** |
| Full suite, after extracting `datasets-v7.tar.gz` | **1879 passed, 89 skipped, 0 failed** |
| Corpus fingerprint in clone | `1bedd64ab9ed0a7f…`, **451 docs / 10,336 chunks** — identical to source |
| Artifacts read back | test bpb 3.8399, baseline rows, 18 samples, registry `EVALUATED`, split `b37a12d1…` |

The clone shows 3 more skips than the source repo (89 vs 86): pre-existing
`tests/data/` tests that need gitignored checkpoint weights. They skip in any clean
checkout and are not an M14 effect.

The bundle is a `HEAD` bundle rather than a range bundle because the repository is
grafted at `cb4cfce` and a range bundle cannot be cloned from a grafted repo.
Model weights are excluded by policy and reproducible from the committed recipe
plus the recorded hash.

# SKYLA Prime — Stage 1/2 Milestone: Measured Results

**Date:** 2026-11-26
**Branch:** `arena/2a497c0e-skyla-prime`
**Base commit:** `7f9893d` (firewall remediation package preserved and untouched)

This file records what was actually measured. It deliberately leads with the
result that does **not** flatter the model, because the Prime directive forbids
claiming anything not supported by measurement.

> **CORRECTION (Milestone 2, PRIME EVAL).** The bits/byte column below is
> **wrong by 4.99x** and the corrected values are 4.99x larger. `cmd_eval` in
> `skyla/prime/cli.py` computed the byte denominator as
> `len(text[split:])`, using a **token index as a character index**. The token
> split index is 899,400 while `text` has 1,888,822 characters, so the slice
> covered 990,264 bytes instead of the 198,426 bytes actually scored.
> Corrected: 2500-step = **3.2050** bits/byte, 500-step = **3.7751**.
> The nats/token and perplexity columns are unaffected. See
> `PRIME_MODEL_EVALUATION.md` section 9. The error was found by rebuilding the
> metric from first principles in PRIME EVAL, not by re-reading the code.

---

## 1. Headline result

The model trains, the pipeline is reproducible, and **the model is worse than a
bigram.** That is the honest summary, and it is the single most useful thing
this milestone produced.

Held-out text: the final 10% of the corpus, 99,934 tokens / 990,264 raw bytes.
Baselines are fitted on the training split only.

| Model | nats/token | perplexity | **bits/byte** |
|---|---|---|---|
| Uniform over vocabulary | 6.2383 | 512.0 | 0.9082 |
| Unigram (train-fitted) | 5.4484 | 232.4 | 0.7932 |
| **Bigram (train-fitted)** | **3.9334** | **51.1** | **0.5727** |
| SKYLA Prime, 500 steps | 5.2772 | 195.8 | ~~0.7683~~ **3.7751** |
| SKYLA Prime, 2500 steps | 4.4110 | 82.4 | ~~0.6422~~ **3.2050** |

The transformer beats uniform and unigram, and **loses to a bigram**
(3.2050 vs 2.9478 on the doc-separated split used by PRIME EVAL; the two
baselines in the table above were fitted on the old token-offset split, so the
exact margin differs between splits). Reporting only "loss decreased from 6.24
to 4.41" would have hidden this completely. That is precisely the failure mode
the directive's "never claim superiority without measured evidence" clause exists
to prevent.

---

## 2. Why it loses, quantified

| Quantity | Value |
|---|---|
| Parameters | 112,560 |
| Steps | 2,500 |
| Batch size | 2 windows × 64 tokens |
| Tokens seen | **320,000** |
| Corpus tokens | 899,400 |
| **Epochs completed** | **0.36** |
| Wall-clock | 7,859 s (2h 11m) |
| Throughput | 40.7 tokens/s |
| Gradient-clip events | 1,956 / 2,500 steps (78%) |

The model saw **just over a third of one epoch**. A transformer's advantage over
an n-gram model comes from learning compositional structure, and that requires
many passes over the data. At 0.36 epochs it has mostly learned unigram and
fragment statistics — which is why it lands between the unigram and bigram
baselines, closer to the unigram.

The clip rate is the second signal: **1,956 of 2,500 steps (78%)** had a
pre-clip gradient norm above the 1.0 threshold. The norm declined only slightly
across the run (first-20-step mean 1.57, last-20-step mean 1.41), so the model
never settled into a comfortable regime. A lower peak learning rate or a longer
warmup would likely help; neither was tuned here.

**The binding constraint is not the architecture. It is tokens per second.**
At 40.7 tok/s, one full epoch takes ~6.1 hours, and the ten epochs that might
actually let this model beat a bigram would take ~2.5 days.

---

## 3. What the model produces

Sampled from the 500-step checkpoint, prompt `# SKYLA`, temperature 0.7:

```
# SKYLA# �LEOLaldue ** OE    TCskylareturn **0.Erads Q PT
            |---O----------------E= R insnot ,
O----------------CFilce LSS | N*1O|---0R`[
    USSTSNSISD<3TXO-

** Thmeer ationRK`Athe urand wit s centheer ar_s s
```

Structural patterns are visibly learned — markdown headers, `**bold**` markers,
code-fence pipes, indentation — but the content is meaningless. This is what an
undertrained model looks like: it has learned *shape*, not *language*.

Publishing this sample rather than a cherry-picked one is the point. A more
favourable prompt or a lucky seed would produce something that reads slightly
better and would be misleading.

---

## 4. What is genuinely established

These are not affected by the model being weak. Each is verified by a test:

| Claim | Evidence |
|---|---|
| Tokenizer is lossless on arbitrary Unicode | roundtrip tests incl. split multi-byte chars |
| Tokenizer training is deterministic | identical fingerprint on retrain |
| Fast encoder equals the reference algorithm | byte-identical output on random samples |
| Gradients are correct | 84 finite-difference checks, 16 tensor kinds, worst rel. err 2.2e-5 |
| Causal masking is correct | past logits provably invariant to future tokens |
| Initial loss is at the uniform baseline | 6.2590 vs ln(512)=6.2383 (real run); 5.9556 vs ln(384)=5.9506 (unit test) |
| AdamW matches a reference implementation | agrees to 1e-12 over 5 steps |
| Bias/layernorm params are not weight-decayed | explicit test (caught a real bug) |
| Training is bit-reproducible | same seed → same fingerprint and loss |
| Corpus provenance is recorded | per-file SHA-256 + corpus SHA-256 + commit |
| bits/byte is tokenizer-independent | scaling test |

Two real bugs were caught by this test suite during the milestone:

1. **The backward pass was wrong by ~600×.** It reconstructed the pre-affine
   layernorm input from the post-affine output, which is only valid when the
   gain equals 1. An isolated unit test of the layernorm backward *passed*
   because it was handed the correct value; only checking the full network
   against finite differences exposed it.
2. **Weight decay was being applied to biases** (`bqkv`, `bfc`, `bproj`,
   `bout`) because the exclusion list used a suffix match. Caught by an
   explicit test, not by watching the loss.

Both are the kind of defect that degrades a model silently. Neither would have
shown up in a loss curve.

---

## 5. Reproducing this

```bash
python -m skyla.prime.cli corpus                    # 220 files, 1.89 MB, MIT
python -m skyla.prime.cli tokenize --vocab 512      # 999,334 tokens
python -m skyla.prime.cli train --steps 2500 --layers 3 --heads 4 \
       --embd 48 --lr 3e-3 --seed 1337              # ~2h11m, 40.7 tok/s
python -m skyla.prime.cli eval                      # full held-out pass
python -m skyla.prime.cli sample --prompt "# SKYLA"
```

Final parameter fingerprint: `1a38a121e7e8ce0c6c41f860752727a27b6242189d380b921d88744ead123e13`
(2500 steps) and `14ee6821204c5162b92dc7ac62d8e35d9198d7ff2a3ccb26e1777a05cfec0ff5`
(500 steps). A rerun with these seeds should reproduce them exactly.

---

## 6. What this means for the roadmap

The milestone asked for architecture, compute feasibility, data strategy, and a
small original model trained from random initialisation. All four exist and are
measured. The model is real, it is ours end to end, and **it is not useful** —
which is what the compute arithmetic in `FEASIBILITY.md` predicted in advance.

The next step that changes the most is **not** a bigger model. It is:

1. **A better baseline and evaluation harness.** Bigram is a low bar and the
   model failed to clear it. Any future claim needs a suite that is harder to
   fool than held-out loss on one corpus.
2. **Cheap training-efficiency wins on the same hardware**, which are testable
   today with no authorisation: lower peak LR, longer warmup to cut the 78% clip
   rate; larger effective batch via gradient accumulation; and possibly a
   `ctypes` bridge to a system BLAS, which is the one change with a plausible
   10–50× speedup.
3. **Only then** more tokens, and only after that a larger model.

Buying hardware before the evaluation harness exists would produce a bigger
number that still cannot be compared to anything. The directive's bar — compete
on independent benchmarks, never claim superiority without measured evidence —
is a demand for measurement first.

---

## 7. Limitations of this report

- One corpus, one domain (security audit documents and Python source). Results
  say nothing about general language.
- One hyperparameter configuration; no tuning sweep was run.
- Single seed for the reported runs. Seed variance is unmeasured, so the
  difference between the 500-step and 2500-step results is real (monotone over
  20 eval points) but the difference from the bigram could partly be noise in a
  different sense: both are measured on the same held-out set, so the comparison
  is exact, but it reflects this corpus only.
- No benchmark suite exists, so **nothing here supports any capability claim**.
- Baselines are fitted on the training split and are conventional n-gram
  estimators; they are strong on a corpus this repetitive, which is precisely
  why they are the right yardstick.

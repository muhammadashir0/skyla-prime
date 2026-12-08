# M14 — Pre-Registered Experiment Protocol

**Written before the first substantive training run.** Everything below is fixed.
Anything changed afterwards is marked as exploratory in the final report, with the
reason and the before/after numbers.

---

## 1. Question

Can a from-scratch, randomly initialised transformer trained in a bounded
CPU-only budget learn *any* real conditional structure over text — measurably
better than unigram and bigram baselines on genuinely unseen documents?

This is a deliberately small question. It is not "is the model good", and the
report will not claim it is.

## 2. Pre-declared hypothesis and falsification

**H1.** The model achieves lower held-out bits/byte on the test split than the
byte-level bigram baseline fitted on train (5.79 bpb on val, 4.47 on test).

**Falsification.** If the model's test bits/byte is not lower than the byte
bigram's, the primary hypothesis fails and the report states that the transformer
did not outperform a two-parameter-context counting model. *This is a permitted
and reportable outcome.*

**H2** (secondary). The model beats the token-level bigram on the same split.

## 3. Data

| Item | Value |
|---|---|
| Corpus | `skyla.knowledge` corpus, fingerprint `1bedd64ab9ed0a7f…` |
| Documents | 451, of which all 451 used (2 quarantined paths absent) |
| Splits | document/group level, `skyla/native/manifests/m14-split-v1.json` |
| Split fingerprint | `b37a12d1e86b2555…` |
| Train / val / test | 319 / 79 / 53 documents; 78.3% / 9.4% / 12.3% of characters |
| Atomic unit | source subdirectory or unit; near-duplicate clusters unioned at Jaccard > 0.2 |
| Exact duplicates | 0 |
| Cross-split near-duplicates | 0 (asserted at build time) |
| Credential hits | 0 |

**Known limitation, declared in advance:** no `src7-algorithms-python` or
`src7-euclid-heath` document falls in test, because each source has only two or
four atomic units and neither could fill a 10% slot without removing training
data. Test therefore measures generalisation to unseen *documents and units*, not
to an unseen *source*. This is disclosed rather than fixed by relaxing the
grouping rule.

## 4. Tokenizer

Byte-level BPE, `nvtok-v1`, V=512 (256 bytes + 3 specials + 253 merges). Trained
on the **train split only** — 3,581,547 characters. Vocabulary fingerprint
`b1754fd1349a8e81…`. Measured compression: 1.757 bytes/token on train, 1.538 on
val, 1.716 on test.

## 5. Architecture

| Parameter | Value |
|---|---|
| Type | decoder-only transformer, pre-norm, single head |
| Layers | 3 |
| d_model | 64 |
| Context | 128 |
| FFN | 4× expansion, ReLU |
| Norm | LayerNorm, eps 1e-5 |
| Position | learned absolute |
| Embeddings | untied |
| Parameters | **224,320** |
| Init | N(0, 0.02), residual projections scaled 1/√(2L) |
| Seed | 1337 |

Chosen by measured throughput, not preference: 41.5 tok/s at d=64/L=3/ctx=128 vs
13.3 tok/s at d=128/L=3. See `M14_ARCHITECTURE.md` §1.

## 6. Optimisation

| Parameter | Value |
|---|---|
| Optimizer | SGD + momentum (μ=0.9), no Nesterov, no weight decay |
| LR | 0.05 peak |
| Schedule | linear warmup 100 steps → cosine decay to 10% of peak |
| Gradient clipping | global norm 1.0 |
| Batch | 8 sequences × 128 tokens = 1,024 tokens per step |
| Steps | 600 |
| Total tokens | 614,400 (~17% of the train split's 2.14M tokens) |
| Expected wall clock | ~4.1 h at 41.5 tok/s |

## 7. Budget and stop conditions

**Hard budget: 5 hours wall clock, 2 CPU cores, ≤ 2.5 GB peak RSS.**

The run stops immediately if any of these occur, and the partial result is
reported:

1. Any non-finite loss (the training loop raises).
2. Gradient norm exceeding 1e3 for 5 consecutive steps after warmup.
3. Wall clock exceeding 5 hours.
4. RSS exceeding 2.5 GB.
5. Any sign of system destabilisation.

Training is **not** extended if the result is poor. A disappointing number inside
the declared budget is the result.

## 8. Baselines (fixed before training)

Add-k smoothing with **k = 0.1**, fixed a priori, applied to both n-gram
baselines. Fitted on the train split only.

* uniform over 256 bytes (analytically exactly 8.0000 bits/byte)
* byte unigram
* byte bigram
* token unigram (model's tokenizer)
* token bigram (model's tokenizer)

**Disclosure:** byte-level baselines for both val and test were computed during
setup, before any training. They involve no fitting choice that could be tuned
against the test split (k was fixed first), and no architecture, tokenizer,
hyperparameter or data decision was made after seeing them. The test baseline is
recomputed as part of the single final evaluation; the setup value is not adjusted.

## 9. Metrics

Primary: **bits per byte, empirical** — total held-out negative log-likelihood
divided by the UTF-8 byte count of the held-out text.

Secondary: bits per token, loss per token, tokens/sec, wall clock, peak RSS,
parameter count.

**Denominators are never mixed.** Token-level and byte-level numbers are reported
in separate columns, and any cross-tokenizer comparison uses bits/byte only.

## 10. Held-out test protocol

* Test is tokenised **once**, at final evaluation.
* It is not used for early stopping. Validation loss selects the checkpoint.
* It is not used to choose architecture, tokenizer, LR, schedule, or step count.
* It is probed **once**. If the model is later changed, the test result is not
  rerun to get a better number; a change would require a new pre-registration.
* The number is reported whatever it is.

## 11. Generation protocol

Six prompts, fixed now: two continuations of natural-language openings, two of
corpus-style prose, one of code, one arbitrary string. For each: temperature 0.0
(greedy), 0.8 with top-k 40, and 1.0 with top-k 40. All 18 samples are reported
unedited, with diagnostics (distinct-token ratio, longest repeated n-gram,
replacement characters). No sample is dropped for being weak.

## 12. What will be recorded for every run

Seed, config fingerprint, token counts, duration, peak RSS, step-by-step loss,
gradient norms, final checkpoint SHA-256, and status. Failed runs are recorded too.

## 13. Prior commitments carried forward

Knowledge engine frozen and unmodified (`M14_STATE_AUDIT.md` §3). Prior milestone
code and checkpoints untouched. No pretrained weights, no third-party inference,
no distillation, no paid data, no cloud spend.

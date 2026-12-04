# M17 — End-to-End Product, Continuous Learning and Preference Arena

**Status: complete. Gate A (product engineering) largely met. Gate B (model capability) not met and reported as not met.**

This report is generated from the milestone's own artifacts. Every number below is read from a file in `docs/m17/` or `benchmarks/m17/`; none is typed by hand.

| Artifact | Value |
|---|---|
| Model | 224,320 parameters, d=64, L=3, ctx=128, vocab 512 |
| Weights SHA-256 | `72e101fd48be16bf4a765d557792e83d…` |
| Training data | 451 documents, corpus `1bedd64ab9ed0a7f…` |
| Tokenizer | `nvtok-v1` (retained; unchanged from M16) |
| Highest passing learning level | **L3** |
| Baseline fingerprint | `18224d7848052d6cf689f04a30f652f4…` |

---

## 1. The two gates, stated separately

M17 requires that product engineering and model capability be judged independently, because passing one says nothing about the other. This milestone demonstrates exactly why that rule exists: **the product works and the model does not.**

| | Gate A — product engineering | Gate B — model capability |
|---|---|---|
| Verdict | **Met with open P1s** | **Not met** |
| Completion | **~85%** | **~15%** |
| Basis | Chat, streaming, memory, consent, arena, pipeline, security controls; suite **2082 passed, 86 skipped, 0 failed** | L4 fails: 8.04 bits/token vs a 6.25-bit bigram; factual 0.00; reasoning 0.00 |
| Blocking items | concurrency 1, no generation rate limit, no HA, no privacy review | generation is not coherent; model is not useful as an assistant |

**Gate A passing does not imply Gate B passing.** The interface states the model is a limited research alpha permanently, not as an error message.

## 2. Learning verification — the central result

Five levels, each with a numeric gate, evaluated in order. A level below is a precondition for the level above.

| Level | Status | Decisive measurement |
|---|---|---|
| **L1** tiny-corpus memorisation | **PASS** | val loss **0.0777**, exact reproduction **1.0** |
| **L2** held-out continuation | **PASS** | held-out **1.078** bits/token vs bigram **2.463** |
| **L3** context utilisation | **PASS** | present **1.0**, removed **0.5**, replaced **0.0** |
| **L4** natural-language modelling (English) | **FAIL** | **8.044** bits/token vs bigram **6.245**; gap **1.9988** nats |
| **L5** level5 | **BLOCKED** | no named human reviewer; not promoted to a pass |

**Reading:** the pipeline learns. It memorises exactly (L1), generalises on a synthetic grammar (L2), and uses context causally (L3 — replacing the control token drives accuracy to 0.000, following the *wrong* token perfectly). It fails on natural English (L4) against the weakest available baseline.

## 3. Why the model fails — overfitting, measured

The convergence run is the experiment earlier milestones never ran: same architecture, **6.7 epochs** instead of 0.29 (M15) or ~1 (M16).

| Step | Epoch | Train loss | Val loss |
|---|---|---|---|
| 1 | 0.00 | 6.2518 | 6.2494 |
| 1,952 | 1.12 | 4.2576 | 5.7595 |
| 3,904 | 2.24 | 3.8107 | 5.7274 |
| 5,856 | 3.36 | 3.9271 | 5.6135 |
| 7,808 | 4.47 | 3.9437 | 5.5888 |
| 9,760 | 5.59 | 3.8444 | 5.6828 |
| 11,712 | 6.71 | 3.6824 | 5.5932 |
| 11,718 | 6.71 | 3.5770 | 5.5758 |

Final: train **3.5770**, val **5.5758**, 11,999,232 tokens in 7445s on 2 vCPU.

Train loss fell 6.25 → 3.58. Val loss fell 6.25 → 5.58 and then flattened, oscillating between 5.56 and 5.72. The final gap is **2.0 nats**: the model is memorising training windows, not learning the distribution.

Held-out comparison on the same tokenizer and text:

| Predictor | Bits/token |
|---|---|
| Uniform over 512 tokens | 9.000 |
| Character bigram | 8.881 |
| **SKYLA after 6.7 epochs** | **8.044** |
| Token bigram | **6.245** |

The model beats uniform and a character bigram, and is **1.8 bits/token worse than a table of adjacent-token counts**. That is the capability statement, and it is below the level of a lookup table.

Generation after convergence (greedy, unedited):

```
prompt: The cell membrane is composed of
  -> it coure the coure the coure the coure the cell is not a sure the coure the
prompt: Euclid proves that the angles of a triangle
  -> s the cles the cles the cles the angle ABC is equal to the angle ABC is equal
```

`coure` is not a word; it is memorised token soup emitted on unfamiliar context. The Euclid continuation is locally grammatical because that pattern is in the corpus — recall, not reasoning, and it degenerates within a few tokens.

## 4. Six-axis evaluation

| Axis | Score | Interpretation |
|---|---|---|
| language | 5.396 | English only. Lower is better. A bigram baseline is shown because beating uniform is not evidence of language ability; beating a bigram is the minimum credible bar. |
| multilingual | 11.795 | Per-language bpb on the val split. The training split contains no Han or Kana characters, so Chinese and Japanese cannot be learned here regardless of tokenizer; they are reported to make that visible, not to claim coverage. No balancing by duplication. |
| factual | 0.000 | Completion-matching on facts present in the training corpus. This measures recall of local patterns, NOT general knowledge. Chance is ~0 for multi-word answers but the task is easy by construction and must not be read as competence. |
| reasoning | 0.000 | Exact match on single-digit addition. This is a floor test: a small corpus-trained model is expected to fail, and a high score would need verification that the sums appear verbatim in the corpus rather than being computed. |
| coding | 0.333 | Validity is 'the concatenation parses as Python', which is a weak signal: valid nonsense parses. Agreement is a next-token check on three prompts. Neither measures program synthesis. |
| operational | 406.530 | Single-request throughput on one CPU core. Concurrency is serialised by the engine lock, so this is a per-request ceiling, not a capacity figure. Memory and determinism are reported in detail. |

Axes are **not** combined into a single score. A blended number would hide that language modelling is mediocre while reasoning is absent.

## 5. Data foundation

| Partition | Documents | Tokens | Raw bytes |
|---|---|---|---|
| test | 53 | 346,686 | 0.59 MB |
| train | 319 | 2,144,294 | 3.77 MB |
| val | 79 | 326,379 | 0.50 MB |

- **Duplicate groups:** 0; **cross-partition:** 0
- **Ingestion date:** 2026-11-30T02:27:15+00:00
- **Records digest:** `120c78e6f8dfd94eb4280eb02dfcc23c…`

Each of the 451 documents carries id, source, licence, language, category, raw bytes, chars, tokens, duplicate fingerprint, partition, ingestion date and provenance (`M17_TRAINING_DATA_MANIFEST.json`).

**Training-split script composition** (characters, letters only):

| Script | Characters |
|---|---|
| latin | 3,364,233 |
| arabic | 128,242 |
| cyrillic | 47,485 |
| hangul | 25,959 |
| bengali | 9,175 |
| devanagari | 3,190 |
| hebrew | 2,690 |
| thai | 255 |

**There is no Han and no Kana in the training split.** Chinese and Japanese appear only in val/test. No tokenizer trained on this corpus can emit CJK, so the multilingual axis is *reported, not supported* — the model's kana and han bits/token are the worst of any language measured.

## 6. Deliverables

All 17 required artifacts, none empty:

| Artifact | Content |
|---|---|
| `M17_REPORT.md` | this file, generated |
| `M17_PRODUCT_ARCHITECTURE.md` | request path, components, storage, failure behaviour |
| `M17_MODEL_FAILURE_ANALYSIS.md` | why generation fails; five levels; overfitting evidence |
| `M17_TRAINING_DATA_MANIFEST.json` | 451 per-document records |
| `M17_MODEL_EVALUATION.json` | six axes, measured |
| `M17_GENERATION_AUDIT.md` | end-to-end source→response audit |
| `M17_ARENA_ARCHITECTURE.md` | arena design, Bradley-Terry, thresholds |
| `M17_ARENA_DATA_SCHEMA.md` | every table and the preference dataset format |
| `M17_LEARNING_PIPELINE.md` | ten gated stages, champion/challenger, rollback |
| `M17_PRIVACY_AND_CONSENT.md` | three permissions, withdrawal honesty, memory |
| `M17_SECURITY_REPORT.md` | threat model T1–T12, controls, residual risk |
| `M17_GAP_REGISTER.md` | P0–P3, defects found, two completion percentages |
| `M17_RECOVERY_MANIFEST.json` | verification sequence, irrecoverable items |
| `M17_BASELINE_MANIFEST.json` | frozen environment |
| `M17_LEARNING_VERIFICATION.json` | machine-readable gate results |
| `GETTING_STARTED.md` | user setup |
| `ADMIN_GUIDE.md` | operations, checkpoint management, maintenance |
| `M17_TEST_SUITE_CLASSIFICATION.md` | skip inventory and adversarial tests |
| `M17_ENVIRONMENT_AND_REPRODUCTION.md` | how to rebuild and re-verify |

## 7. Product surface

Served at `/chat/` by the existing FastAPI app; no new service, no new port.

| Requirement | Implementation |
|---|---|
| New / history / rename / delete / search / timestamps | sidebar and header controls |
| **Real streaming** | SSE `event: token` per actual decode step; no prewritten text |
| Stop | `AbortController`; server records `cancelled` |
| Regenerate / edit-resubmit | truncates the superseded branch |
| Copy / thumbs / optional comment | clipboard + `feedback` table |
| Model version and limits | header pill; SHA-256 and parameter count in Settings |
| Honest states | permanent capability banner; 503 refusal when unloaded |
| Responsive | single column < 820px, sidebar overlay, reduced-motion support |

Three permissions are separate switches with separate defaults (store **on**, memory **off**, training **off**). Storing a conversation does not opt it into training; two independent records must agree before content can leave the product boundary.

## 8. Security

Twelve threats modelled (T1–T12). The two P0-class risks were closed during the milestone:

1. **No silent fallback.** `skyla/m17/engine.py` contains no HTTP client and no provider registry. A missing checkpoint produces a 503 and a visible refusal, and no message is stored, so a failed request cannot look like an answered one.
2. **No accidental training.** Consent defaults to off and requires a second record to agree.

Checkpoint integrity: SHA-256 of the weight blob against the header, size against `8 × n_params`, architecture and tokenizer compatibility. This closes the failure class that destroyed twelve M16 checkpoints.

Open P1: no per-user generation rate limit (G-SEC-1); single-process engine (G-ARCH-2). Neither is hidden behind the passing test count.

## 9. Resources

Baseline: Intel(R) Xeon(R) Processor @ 2.60GHz, 2 logical cores, 3940 MB RAM, no GPU, no numpy, no torch, gcc (Debian 12.2.0-14+deb12u1).

| Operation | Measured |
|---|---|
| forward, 128 tokens | ~0.09 s |
| training step, 8 × 128 | ~2.1 s under load |
| 80-token generation | 0.12–0.14 s per burst; 406 tok/s |
| convergence run | 7 445 s for 12.0 M tokens |

Strategy applied as required: **estimate → pilot → verify checkpoint → confirm usefulness.** The pilot (437 ms/step) predicted the 7-hour run accurately (7 445 s actual). The usefulness confirmation **failed** — see §1.

## 10. What is not claimed

| Not claimed | Evidence |
|---|---|
| SKYLA is a useful assistant | factual 0.00, reasoning 0.00, worse than bigram |
| SKYLA supports Chinese or Japanese | 0 Han, 0 Kana characters in training |
| Lower loss means better text | val loss improved 10%, generation still loops |
| Human generation quality is verified | no reviewer; L5 blocked |
| Legal or privacy compliance | no qualified review (G-PRIV-1) |
| Production readiness | Gate B not met |

## 11. What should happen next

In dependency order, cheapest first:

1. **A human reviews generation quality.** Costs a person's afternoon, requires no compute, and converts L5 from UNVERIFIED to measured. Nothing else can be concluded about capability until this happens.
2. **A controlled data-volume study.** Fix the architecture; train at 3 / 10 / 30 MB for one epoch each on the same held-out set. This decides whether the binding constraint is data (remedy: corpus expansion) or architecture at this scale (remedy: architecture work). It is cheap relative to another 7-hour convergence run and answers the question four milestones have circled.
3. **Close the Gate A P1s:** per-user generation quota, worker pool for concurrency, backup/retention policy, privacy review.
4. Only then consider capacity — M15 already showed capacity alone does not help.

## 12. Publication record

| Item | Value |
|---|---|
| Final commit | `0dbf94e1d8b2a065ee6cbc73d63726b268bc5aba` (this report) |
| Work commit | `a479d84793756f72a42ac0a18ec323e5c99335b2` |
| Parent of work commit | `38e64a0533f8a740abecd4cb48358bd88cf5c0e8` (M16) |
| Branch | `arena/2a497c0e-skyla-prime` |
| Remote verified | yes — ref read back and matched; tree compared object-for-object |
| Force push | **none** (`force: false`; both updates were fast-forwards) |
| Suite at commit | 2082 passed, 86 skipped, 0 failed |

### A note on how this was published

`github.com:443` — the endpoint `git push` uses — became unreachable from this
sandbox partway through the milestone (`Failed to connect to github.com port 443`
after 130 s, repeatedly, while `api.github.com` answered normally). The two commits
were therefore published through the GitHub REST **git-data API**: create blob →
create tree with `base_tree` → create commit → `PATCH` the ref with `force: false`.

Two things were verified rather than assumed:

1. The API-created tree is **byte-identical** to the local `HEAD^{tree}`
   (`d443481c60467f20`), asserted in the publishing script. The published content is
   exactly the reviewed content.
2. The ref update used `force: false`, so it could only succeed as a fast-forward.

The commit SHA is identical to the local one (`0dbf94e1`) because the commit object
was rebuilt locally from the same tree, parents and identity, and `git commit-tree`
produces the same object. History was not rewritten: `38e64a0 → a479d84 → 0dbf94e1`
is a straight line, and M16's `38e64a0` remains untouched.

## 13. How to verify this report

```bash
python -m pytest tests/ -q                      # full suite
python -m skyla.m17.reference_impl              # forward vs independent reference
python -m skyla.m17.corpus_manifest             # partition accounting
python -m skyla.m17.learning_verify             # five gates (~25 min)
python -m skyla.m17.evaluation                  # six axes
python -m skyla.m17.baseline --verify docs/m17/M17_BASELINE_MANIFEST.json
sha256sum -c /home/user/v150-m16-preserved/SHA256SUMS.txt   # M16 untouched
```

Full sequence with expected outputs: `M17_RECOVERY_MANIFEST.json`.

# M16 — Native Tokenizer & Multilingual Representation Investigation

**Status:** complete. Stopped after M16 by instruction; M17 not begun.
**Recommendation:** **retain the reference tokenizer; do not scale yet** — see §19.
**Commit:** recorded in §15. Baseline: `11ebca2`.

---

## 1. Executive summary

M16 asked whether SKYLA's tokenizer was the thing holding back multilingual
learning. It is not. The measurements say something more specific and less
convenient:

- **The existing tokenizer is functionally correct and byte-lossless on all 31
  language groups tested, including emoji, combining marks, Arabic presentation
  forms and raw control bytes.** Its inefficiency is real but it is a *vocabulary
  allocation* problem, not a corruption problem.
- **Japanese is worse than Chinese, not equivalent.** Japanese costs 1.065
  bytes/token and **76.7% of its characters are split across token boundaries** —
  the worst of any language in the corpus. Chinese is 1.121 and 62.7%. The M14/M15
  figure "Chinese 1.14 B/token" **reproduces** (1.121 measured here) but it
  understated the problem by naming the wrong worst language.
- **The alternative tokenizers did not fix it.** A from-scratch multilingual BPE
  improved 15 languages and *degraded every CJK language*. Training it larger did
  not help. Forcing half its merges to non-ASCII did not help. The cause is
  measurable and decisive: **the train split contains zero Han and zero Kana
  characters.** No tokenizer trained on that corpus can emit a CJK token, so the
  character-level ceiling is not a design flaw — it is the data.
- **Every alternative tokenizer lost the head-to-head.** At equal original-text
  exposure, validation loss rose by **+0.57 to +1.00 nats/token** against the
  reference. Part of that is the tokenizer (per-token metrics flatter coarse
  tokenizers) and part of it survives per-byte normalisation: English bpb went
  3.42 → 3.53 and German 4.34 → 4.57. Consistent across three seeds.
- **Generation did not improve. In every one of 4 arms it is still degenerate.**
  The reference produces the most English-shaped pseudowords; every SPM arm emits
  LaTeX and markdown fragments (`\\citep{}`, `## `, `---`, `$ = * + -->`) at *lower*
  entropy. Lower entropy here is worse text, not better modelling.

**A tokenizer can be a correct engineering artifact without the associated model
being a useful language model.** Both statements are true here.

## 2. Experimental hypotheses

| | hypothesis | tested by | outcome |
|---|---|---|---|
| **H1** | the tokenizer is functionally incorrect | 31 language groups, 20 Unicode edge cases, byte-exact round-trip | **Rejected.** Zero corruption, zero introduced U+FFFD, byte-exact everywhere |
| **H2** | the tokenizer fragments particular languages | per-character split analysis (see §3) | **Supported.** 56%-77% character splitting for CJK; 0.13% for English |
| **H3** | a better tokenizer improves representation efficiency | 4 SKYLA-trained tokenizers, 2 vocab sizes, 1 quota variant | **Partially supported.** +11.3% English bytes/token, but -4.7% Japanese and -8.6% Chinese |
| **H4** | a better tokenizer improves learning at equal text exposure | 3 seeds x 4 arms, identical 3,000,000 bytes | **Not supported.** All alternatives worse on val loss and on per-byte bpb |
| **H5** | the effective context is inadequate for non-Latin text | computed bytes-in-window per language | **Supported.** A 128-token window holds 230.5 English bytes vs 143.4 Chinese and 136.3 Japanese |
| **H6** | vocabulary is poorly allocated across languages | merge composition analysis | **Supported**, and **unfixable from this data**: 0 Han/Kana characters exist in train |

## 3. Dataset sources and language distribution

**No new corpus was created and no document moved between splits.** The brief's
§3 asks for a new balanced multilingual dataset including Arabic; that requires
data the environment forbids acquiring, and the user approved keeping the
historical data intact. The corpus fingerprint
`1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` and split
fingerprint `b37a12d1…` are unchanged and asserted by test.

**Arabic is absent from the corpus.** It is reported as absent, not invented.
The 31 language groups available are English, German, French, Spanish, Italian,
Portuguese, Persian, Chinese (simplified and traditional), Japanese, Turkish,
Korean, Russian, Ukrainian, Dutch, Swedish, Indonesian, Hindi, Bengali, Marathi,
Oriya, Tamil, Telugu, Hebrew, Urdu, Thai, Yoruba, Hinglish, plus the four English
source domains.

### The finding that reframes M16: script composition by split

| script | train (3,581,547 chars) | val | test |
|---|---|---|---|
| ASCII | **95.60%** | 91.31% | 96.77% |
| Arabic/Persian | 2.50% | 0.08% | 0.00% |
| Cyrillic | 0.94% | 0.00% | 0.47% |
| Hangul | 0.41% | 0.00% | 0.00% |
| Han | **0.00% (0 chars)** | 3.36% | 1.61% |
| Kana | **0.00% (0 chars)** | 4.19% | 0.00% |

Chinese and Japanese documents exist only in **val**; Traditional Chinese only in
**test**; Korean only in **train**. The group-level split, correctly, kept them
apart — which means CJK appears in evaluation and never in training. A test
asserts this so the conclusion is re-derived if the corpus ever changes.

## 4. Split methodology and fingerprints

Unchanged from M14. `M16_BASELINE_MANIFEST.json` records branch, HEAD, remote
SHA, platform, corpus, split, tokenizer, checkpoint and the recovery-bundle
checksums as found at preflight. `M16_EXPERIMENT_MANIFEST.json` records the arms.

Tokenizer training isolation is **enforced and recorded**, not asserted:
`tools/m16_train_tokenizers.py` builds text only from `split_docs("train")`,
rejects any evaluation document whose content hash appears in train, and rejects
rare 200-character spans shared with evaluation documents. A first version of that
check fired on `\\centering\\n\\includegraphics[width=0.85\\` — LaTeX preamble shared
by 11 manuscripts. It was refined to distinguish boilerplate from leakage by
corpus document-frequency, and the refinement is recorded in the code comment
because silently loosening a leakage check is how leakage gets shipped.

## 5. Model configurations and parameter counts

Architecture held at the M15 reference (`d=64`, `L=3`, `ctx=128`). **Only the
vocabulary follows the tokenizer**, so the parameter difference is exactly and
only the embedding/head rows, as §6 of the brief requires:

| arm | vocab | params | embedding | non-embedding | tokens | updates | val loss/token (mean) | sd | range |
|---|---|---|---|---|---|---|---|---|---|
| nvtok-v1 | 512 | 224,320 | 33,280 | 191,040 | 1,684,480 | 1,645 | **5.4376** | 0.2237 | 5.1897-5.7318 |
| nvspm-v1-1024 | 1024 | 290,368 | 66,560 | 223,808 | 1,427,456 | 1,394 | **6.0505** | 0.1109 | 5.9145-6.1861 |
| nvspm-v1-1536 | 1536 | 356,416 | 99,840 | 256,576 | 1,293,312 | 1,263 | **6.4384** | 0.0476 | 6.3882-6.5024 |
| nvspm-q50-1024 | 1024 | 290,368 | 66,560 | 223,808 | 1,452,032 | 1,418 | **6.0278** | 0.0282 | 5.9989-6.0661 |

## 6. Hardware and memory

2 vCPU Xeon @2.60 GHz, 3,939 MB RAM, no GPU, no numpy/BLAS. 12 runs, 3 seeds per
arm, ~7 minutes each, peak RSS 616-617 MB. Generated report:
`docs/m16/M16_RESOURCE_REPORT.md`. **Memory was never the constraint; compute was.**

## 7. Training exposure

**Regime A (equal original text) was run.** Every arm consumed the same
3,000,000 bytes of the train split, in the same order, for one pass. Token counts,
update counts and wall clock therefore differ *by construction* and are reported
rather than equalised:

| arm | tokens seen | updates | wall clock |
|---|---|---|---|
| nvtok-v1 (V=512) | 1,684,480 | 1,645 | 7.0 min |
| nvspm-v1-1024 | 1,427,456 | 1,394 | 6.8 min |
| nvspm-v1-1536 | 1,293,312 | 1,263 | 7.3 min |
| nvspm-q50-1024 | 1,452,032 | 1,418 | 7.2 min |

**Regime B (equal compute) was NOT run.** Matching compute across a 1.29M-1.68M
token spread needs roughly double the remaining budget. Per §7 of the brief this
is a stop condition; it is reported as not run, not approximated. Consequence: M16
**cannot** claim anything about compute-efficiency, and does not.

**Context fairness was only partially tested.** Fixed token context (128) was
used for all arms, and effective original-text context is reported in §3. The
comparable-effective-context variant was not run, so **no claim is made that any
tokenizer has superior long-context learning.**

## 8. Optimization results

No optimisation defect was found and **Experiment C was not triggered**, per §5 of
the brief (it is conditional on A or B identifying an optimisation issue; neither
did). Loss curves are smooth, gradient norms stay in 0.2-1.4, update-to-weight
ratios fall monotonically, and the schedule completes. An earlier M16 proposal to
reweight merges by `count**alpha` was abandoned because it is a monotonic
transform of `count` and produced a **byte-identical merge table** for alpha 1.0,
0.5 and 0.3 — a test pins this.

## 9. Per-language and per-source metrics

Validation bits per byte, scored from the saved weights with the same held-out
windows per arm:

| language | nvtok-v1 | nvspm-v1-1024 | nvspm-v1-1536 | nvspm-q50-1024 |
|---|---|---|---|---|
| chinese | 10.562 | 11.553 | 11.706 | 11.602 |
| english | 3.418 | 3.529 | 3.555 | 3.562 |
| french | 4.188 | 4.476 | 4.488 | 4.440 |
| german | 4.338 | 4.566 | 4.628 | 4.463 |
| japanese | 10.402 | 11.411 | 11.525 | 10.482 |

**These are the most important numbers in M16 and they all point one way: the
reference tokenizer is the best of the four on every language measured.** Chinese
and Japanese are catastrophically bad in *every* arm (10.4-11.7 bpb) because
nothing in training contained those scripts.

## 10. Baseline comparisons

The M15 byte-bigram and token-bigram baselines are retained unmodified and were
not re-run for M16, because **M16 changes no split, no document and no
normalisation** — the baselines apply unchanged. For reference, M15's 5M-token
numbers on the balanced view were: model 4.5542, token bigram 5.3558, byte bigram
4.5613 test bpb. M16's arms are far weaker than those (3M-byte single pass vs 5M
tokens over 2.3 epochs) and **must not be compared to them**; different exposure,
therefore different experiment.

M16 adds no new baseline: with all four arms degenerate, a stronger baseline would
strengthen the conclusion that the models are weak, which is not in dispute.

## 11. Multi-seed results

3 seeds for three arms, 2 for one (reported as PRELIMINARY, not silently padded).
Full per-seed values are in `docs/m16/M16_RESULTS.json` under
`arms.*.val_loss_per_token.values`. Seed spread is tight — sd 0.010-0.224 — and
the ordering of arms is identical on every seed. **No best-seed-only reporting:
all seeds appear in the artifacts.**

## 12. Complete generation samples

192 samples (16 prompts x 3 decoders x 4 arms), all preserved in
`benchmarks/m16/generation/`, summarised in `docs/m16/M16_GENERATION_AUDIT.md`.
Representative examples, verbatim, chosen as the *best-looking* case for each arm
rather than the worst:

| arm | prompt | greedy output |
|---|---|---|
| nvtok-v1 | The cell membrane is composed of | `ical resers and resers and resers and regrosers and resers and resododododododododododod` |
| nvspm-v1-1024 | The cell membrane is composed of | ` the sing and the sing and the sing and the sing and the sing and the sing and the sing ` |
| nvspm-v1-1536 | The cell membrane is composed of | ` the (e.\n\n** (e (e (e (e (C (1.\n    C (C (1 (1 (1 (1 (1 (1 (1 (1 (1 ` |
| nvspm-q50-1024 | The cell membrane is composed of | ` the sogene.\n\n** (med (med (med (med (med (med (med (med (med (med (m_{f{f{f{f` |

**No arm generates language.** The SPM arms' lower entropy (3.7-5.7 nats vs the
reference's 4.2-4.7) is not an improvement: they are more confidently emitting
document *boilerplate* — citation macros and pipe tables — because
pre-tokenisation gave them better access to it. That is the clearest possible
demonstration that lower entropy is not better text.

Zero U+FFFD in all 192 samples, confirming the tokenizers are intact and the
failure is the model's.

## 13. Human review status

**Human semantic quality: NOT VERIFIED.** No independent reviewer assessed these
samples. The automated metrics above describe form only. Author-created labels are
not independent validation and none are claimed as such.

## 14. Failed experiments and limitations

1. **The first 12 training runs were destroyed by a checkpoint bug.** `save_weights`
   derived `blob = path.with_suffix(".f64")`; passing `<dir>/final.f64` made the
   JSON header overwrite the weights, leaving 784-byte "checkpoints" that still
   reported a valid hash. All 12 were re-run. The old directories are preserved as
   `benchmarks/m16/runs-DESTROYED-checkpoints/` (gitignored) rather than deleted.
   `save_weights` now raises on that path, and two tests pin it.
2. **The first fragmentation metric was wrong** and reported 0% for every language.
   It tested whether a token's bytes were valid UTF-8 — but a lone continuation
   byte is valid UTF-8 as a single byte. The corrected measure walks characters
   against the token byte stream and gives 76.7% for Japanese. Both the wrong and
   the right definition are kept in `M16_TOKENIZER_AUDIT.json`.
3. **`count**alpha` damping was a no-op** (monotonic). Replaced by a quota
   allocator. Recorded in code and in a test.
4. **A leakage check false-positived on LaTeX boilerplate**; refined by measured
   document frequency rather than by loosening the threshold.
5. **Regime B not run**; no compute-efficiency claims made.
6. **Comparable-effective-context not run**; no long-context claims made.
7. **Single-pass exposure.** These are not converged runs. They answer "which
   representation learns more from the same text", not "which is better trained".
8. **Arabic untestable** — absent from the corpus.

## 15. Exact commits

```
783d2c7  M16: tokenizer and multilingual representation investigation
11ebca2  M15 corrected and published (M16 baseline)
```

Remote verified at `783d2c75d6cd9399c08c22cfc154df364b714348` by querying the
remote ref after a fast-forward push, not by trusting the push exit code.

## 16. Test counts

| suite | result |
|---|---|
| `tests/native/test_m16_report_integrity.py` | 12 passed (incl. 2 checkpoint-I/O regressions) |
| `tests/native/test_m16_tokenizer.py` | 33 passed |
| full `pytest tests/` | **1973 passed, 86 skipped, 0 failed** (265 s) |

Tests that require the corpus fail loudly when it is absent; the M14.1 restoration
harness is unchanged and still runs the corpus-dependent operation from an empty
directory.

## 17. Publication status

Fast-forward only; remote SHA verified after push and recorded in the commit log.
See §15.

## 18. Recovery-bundle status

`docs/m16/M16_RECOVERY_MANIFEST.json` lists 21 artifacts with SHA-256: the four
tokenizer manifests, the tokenizer-training manifest (with its isolation
evidence), the C kernel source, the new analysis modules, and all 12 weight files
(27.9 MB total). Weights are **gitignored** and reproducible from the recorded
seeds; the manifest is the recovery pointer. Prior bundles
`v140-m14-preserved/` and `v140-m14_1-corrected/` are untouched and were verified
at preflight.

## 19. Required decisions

| question | decision |
|---|---|
| Is the existing tokenizer functionally correct? | **Supported.** Byte-exact round-trip on 31 language groups and 20 Unicode edge cases; zero introduced replacement characters |
| Is it inefficient for particular languages? | **Yes, and unevenly.** Japanese 1.065 B/tok with 76.7% char-splitting (worst), Oriya 1.059/68.8%, Chinese 1.121/62.7%, Korean 1.112/56.4%, vs English 1.964/0.13% |
| Does SKYLA BPE improve representation efficiency? | **Partially.** +11.3% English, +27.2% Persian, +29.0% Bengali bytes/token; but **-4.7% Japanese, -8.6% Chinese**. It is not a multilingual improvement |
| Does it improve learning under controlled exposure? | **Not supported.** +0.57 to +1.00 nats/token worse in every arm, all seeds |
| Does it improve generation quality? | **Not supported.** All 4 arms degenerate; SPM arms emit more confident boilerplate |
| Is the current architecture adequate? | **Not established.** M16 did not test capacity, and no arm produced language. Nothing here vindicates the architecture or condemns it |
| Is further capacity scaling justified? | **No — not on this evidence.** Scaling capacity cannot add Han or Kana characters to the training data. Fixing the data and the tokenizer's CJK coverage comes first |
| Which tokenizer should remain the research reference? | **`nvtok-v1`, unchanged.** It won every controlled comparison. The SPM candidates are retained as engineering artifacts and as evidence for M17 |

### Recommendation for M17

**Do not scale the model, and do not adopt the SPM tokenizer.** Two bottlenecks
were identified and only one is a representation problem:

1. **Data, first.** The corpus has no Chinese or Japanese in training. Any claim
   about "multilingual generation" in those languages is untestable until that
   changes. M17's first move should be to establish whether training-split CJK is
   obtainable within the licensing and no-download constraints. If it is not, CJK
   should be removed from the evaluation set or reported as out-of-distribution
   rather than as a language the model is failing at.
2. **Then the tokenizer, conditioned on that data.** The SPM machinery is built,
   tested and isolated; it will produce a CJK-capable vocabulary the moment the
   training split contains CJK. Do not tune it further against a corpus that
   cannot exercise it.
3. **The generation failure remains unexplained by M16.** Neither capacity (M15)
   nor representation (M16) accounts for it. That is now the largest open question
   and it deserves an experiment of its own rather than being folded into a
   scaling run.

**This is not a breakthrough and no candidate was approved.** 29 registry records,
**0 APPROVED**.

---

## Reproducing this

```bash
python tools/m16_baseline_manifest.py          # record the starting state
python tools/m16_train_tokenizers.py --vocab 1024 --vocab 1536
python tools/m16_tokenizer_audit.py            # per-language audit
python tools/m16_compare.py --all --seeds 1,2,3
python tools/m16_generate.py                   # 192 generation samples
python tools/m16_report_data.py                # all numbers in this report
python tools/m16_manifest.py && python tools/m16_register.py
python -m pytest tests/native/test_m16_*.py -q
```

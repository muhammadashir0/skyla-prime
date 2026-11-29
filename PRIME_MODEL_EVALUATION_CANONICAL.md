# PRIME MODEL EVALUATION — CANONICAL

**Status:** authoritative for SKYLA v0.1. Supersedes every earlier bits/byte
figure for this checkpoint, including those in `PRIME_MODEL_EVALUATION.md` and
`CORRECTED_EVALUATION.md`.
**Correction (later):** the figure is reproducible but **not held out** — the
scored text is 99%+ present in v0.1's training corpus. See §1a–1c. The
generalisation-equivalent figure is 4.0346 on a leak-free retrain.
**Manifest:** `experiments/canonical_eval.json`
**Producer:** `experiments/canonical_eval.py`
**Run date:** 2026-11-28

---

## 1. The canonical result

| Region | Scored tokens | Scored bytes | Cross-entropy (nats/token) | Perplexity | **bits/byte** |
|---|---|---|---|---|---|
| `val_tail_10pct` | 60,910 | 121,350 | 5.2811 | 196.58 | **3.8242** |
| `test_tail_5pct` | 30,455 | 60,265 | 5.3104 | 202.43 | **3.8716** |

**Headline: SKYLA v0.1 = 3.8242 bits/byte** on the 10% held-out tail of
corpus `v2-65079d9e8791`.

---

## 1a. The number is canonical but it is not held out

This section was added after the rest of the document, because a check the
document had never performed turned out to fail.

The split is canonical: region boundaries, token and byte counts, and the
identity hash all reproduce exactly across runs. What was never checked is
whether the scored text had actually been withheld from training. It had not.

| Region | Bytes | 500-char windows found verbatim in v0.1's training corpus |
|---|---|---|
| `val_tail_10pct` | 121,351 | **241 of 242 (99.6%)** |
| `test_tail_5pct` | 60,268 | **119 of 120 (99.2%)** |

v0.1 was trained on a corpus of 1,888,822 characters harvested from the same
tree that the frozen corpus samples. The 10% "tail" is a position in a
concatenation, not a disjoint set of documents — the same files appear in both.
The model was scored on text it had already read.

**What this means:**

- `3.8242` is a valid, reproducible measurement of v0.1's loss on that text.
- It is **not** an estimate of held-out performance, and must not be quoted as
  one. It is closer to a training-set loss.
- Comparisons *between models scored on the same text* remain valid, because
  the leak applies equally to every skyla checkpoint. Comparisons against
  n-gram baselines do not, and are handled in §1b.

Reproduce with `experiments/verify_holdout.py`, which writes
`experiments/holdout_check.json`. It is a committed check precisely so this
cannot be re-forgotten.

## 1b. What it does to the trigram comparison, and why the gap is worse

`baseline_comparison.json` scored v0.1 against n-gram baselines on 5 held-out
documents (4,214 bytes, verified against the recorded set). Those documents
are **100% present verbatim in v0.1's training corpus**; the trigram has never
seen them, being fit on the same documents at scoring time with no pretraining.

So the headline comparison —

| Model | bits/byte |
|---|---|
| trigram | 2.9564 |
| skyla v0.1 | 4.0192 |

— hands v0.1 every advantage: it was scored on memorised text, against a
baseline that had no prior exposure to anything. **The measured gap of 1.06
bits/byte is therefore a lower bound on v0.1's real disadvantage, not an upper
bound.**

That is the unusual direction for this kind of error, and it is the one that
matters here: the honest correction makes the model look *worse*, so there is no
temptation to leave it undocumented.

## 1c. What the leak is worth, measured

A leak is only worth quantifying if it can be quantified. The sanitized
checkpoint (`checkpoints/v0.2-sanitized-500steps-s1337/`) is the same
architecture, the same corpus, the same 500 steps, the same seed and the same
tokenizer as v0.1 — trained by the corrected script, which splits 90/95/100
exactly as this evaluation does, so it never saw the scored regions.

| Checkpoint | val_tail_10pct | test_tail_5pct | Trained on scored text? |
|---|---|---|---|
| v0.1 `14ee6821…` | **3.8242** | **3.8716** | **yes — 99%+** |
| v0.2-sanitized `eef73dd9…` | 4.0346 | 4.0722 | no |
| Difference | +0.2104 | +0.2006 | |

So the memorisation is worth about **0.21 bits/byte** on this corpus — roughly
5.5% of the measured loss, and about **8× the entire multi-seed effect the
milestone once claimed**.

Two things follow.

1. **It changes the headline interpretation.** 3.8242 is not "what the model can
   do on new text". 4.03 is closer to that, and the honest statement of v0.1's
   capability is the second row.
2. **It does not change the milestone's conclusion.** The sanitized checkpoint
   is *worse* on both regions. A model that generalises less well is still
   worse than a trigram, and the leak was flattering skyla in the comparison
   that mattered. Every conclusion drawn from "v0.2 does not improve on v0.1"
   survives, because both are measured on the same text.

What must not be done is subtracting 0.21 from the old number and calling it a
correction. These are two different checkpoints; the comparison is a
measurement of the leak's size, not an adjustment to a score.

---

## 2. Experimental conditions (the manifest)

Two evaluations are the same evaluation only if every one of these matches. The
manifest records all of them and hashes the set into `identity_sha256`.

### 2.1 Model

| Field | Value |
|---|---|
| Checkpoint file SHA-256 | `1ab02ffbf1b1dbfb7c2dce111f71a634673018f1db595648c40f06ee07907577` |
| Parameter fingerprint | `14ee6821204c5162b92dc7ac62d8e35d9198d7ff2a3ccb26e1777a05cfec0ff5` |
| Training steps | 500 |
| Parameters | 112,560 |
| Configuration | L=3, H=4, C=48, block=64, vocab=512, tied embeddings |

### 2.2 Tokenizer

| Field | Value |
|---|---|
| File SHA-256 | `11f8126bee130ec620a4df22934deab1af7e1faa300caaea1244e2f2860dab91` |
| Vocabulary | 512 (byte-level BPE) |

### 2.3 Corpus

| Field | Value |
|---|---|
| Version | `v2-65079d9e8791` |
| Fingerprint | `65079d9e8791…` (full value in the manifest) |
| Snapshot text SHA-256 | `a4351d92f78fb32566d3544e1b9c87508e82adb86a4edb2f8835dc317ad56e31` |
| Documents | 132 |
| Tokens | 609,102 |
| Source | `experiments/corpus_snapshot.txt` — **frozen**, not the live tree |

The corpus is read from a frozen snapshot rather than the repository. This is
required for reproducibility: the corpus fingerprint is computed over the
repository tree, so committing a source file changes it. Without freezing, a
re-run after any edit would silently score different text.

### 2.4 Scoring code

| Field | Value |
|---|---|
| Repository commit | `22e26834d90eb6831f752f588765468991715d70` |
| `token_scoring.py` SHA-256 | `18a24bf91fbf9df7c0cf68862c626b187e01177c58887a653712390844ec0c10` |

### 2.5 Formula

```
bits_per_byte = total_nll_nats / (n_scored_bytes * ln 2)
```

where `total_nll_nats` is the sum over scored positions of `-ln p(target|prefix)`,
and `n_scored_bytes` is the number of UTF-8 bytes in exactly those target
positions. Each position is scored once. Overlapping windows are refused rather
than re-weighted.

The formula is implemented in exactly one place,
`skyla/evaluation/canonical.py::bits_per_byte`, and is shared with
`token_scoring.py` and the CLI.

### 2.6 Region and evaluation parameters

| Field | `val_tail_10pct` | `test_tail_5pct` |
|---|---|---|
| Region start (token index) | 548,191 | 578,646 |
| Region end | 609,102 | 609,102 |
| Scored tokens | 60,910 | 30,455 |
| Scored bytes | 121,350 | 60,265 |
| Source bytes | 121,351 | 60,268 |
| Block size | 64 | 64 |
| Seed | 1337 | 1337 |
| Total NLL (nats) | 321,670.3 | 161,728.0 |

Exactly one token per region is unscored (the final token, which has no
next-token target). Scored bytes are one fewer than source bytes for the same
reason. **The invariant `n_scored_bytes <= source_bytes` holds**, and it is
asserted in code.

---

## 3. Why the earlier figures differ

Four figures were in circulation. Each is now accounted for.

### 3.1 0.6422 — wrong formula, and never reproducible

**Cause:** the denominator used a token-position count where a UTF-8 byte count
belongs.

Reproducing it exactly: `440,708 / (990,264 × ln2) = 0.6421`. That is 0.6422 to
the published precision, and the derivation is confirmed by the
`test_the_original_defect_is_reproduced_by_the_wrong_denominator` test.

**But:** 440,708 nats is not the NLL of this checkpoint on the region it
claims. The live checkpoint scores 318,967 nats over 60,389 tokens on the 10%
tail. So the published figure is consistent with a *wrong formula* applied to a
*different parameter state*, and cannot be reconstructed from any preserved
artifact.

**Status: invalid.** Both the formula and the underlying run are wrong.

### 3.2 3.2050 — right formula, wrong numerator

**Cause:** the denominator was corrected (198,426 bytes) but the numerator
(440,708 nats) was carried over from the invalid run.

**Status: superseded, not reproducible.** The formula in it is correct, which is
why it is closer to the truth than 0.6422, but the nats figure it divides does
not belong to the checkpoint it names.

### 3.3 3.8343 and 3.8137 — this project's own earlier corrections

`CORRECTED_EVALUATION.md` reported 3.8343 (val) and 3.8137 (test), computed
from the preserved checkpoint with byte accounting applied. Those numbers were
**mechanically correct** for the corpus and tokenizer in use at that time:
`527,367 nats / (198,425 × ln2) = 3.8343`.

**Status: superseded by region and corpus change, not by error.**

The differences from the canonical result are fully explained by two changed
conditions:

| Condition | Then | Canonical | Effect |
|---|---|---|---|
| Corpus | `v2-535af6290086` (129 docs, 1,175,401 chars) | 65079d9e8791 (131 docs, 1,195,366 chars) | different text scored |
| Val region | token 543,503 of the older corpus — same index, different text | different index and text | different documents |
| Tokens in region | 99,934 (10% of a different corpus) | 60,389 | smaller region |

**The key lesson:** a bits/byte number is meaningless without the corpus version
attached. 3.8343 was not wrong; it described a corpus that no longer exists in
that form. This is exactly why the canonical manifest hashes the corpus text
rather than naming it.

### 3.4 3.9505 — a different evaluation entirely

The PRIME EVAL figure of 3.9505 is a **matched-document** comparison: five
documents totalling 29,202 bytes, scored by v0.1 and by uniform/unigram/bigram/
trigram baselines on identical text.

**Status: valid, but measures something else.** It is a model-versus-baseline
comparison on a small document set chosen for comparability, not a
whole-partition evaluation. It must never be quoted alongside 3.8242 as though
the two were the same measurement.

| Figure | What it measures | Comparable to 3.8242? |
|---|---|---|
| 0.6422 | nothing valid | no |
| 3.2050 | invalid numerator | no |
| 3.8343 | same checkpoint, now-superseded corpus | no (corpus changed) |
| 3.9505 | 5 matched documents, 29,202 bytes | no (different region intent) |
| **3.8242** | **10% tail, frozen corpus v2-65079d9e8791** | **canonical** |

---

## 4. Reproducing the canonical result

```bash
python experiments/freeze_corpus.py     # only if the snapshot is absent
python experiments/canonical_eval.py
```

The second command prints both regions and writes `experiments/canonical_eval.json`.
A re-run must produce the same `identity_sha256`:

| Region | `identity_sha256` |
|---|---|
| `val_tail_10pct` | `c17d2eec8d675d0468aad70f092fe0864509876f9fb4628574c465a5f675383a` |
| `test_tail_5pct` | `801f8736311a390389e4c124b8a422e14bd9b7c938a014d319910dc3af75b413` |

If it does not, one of the manifest fields has changed and the run is not a
reproduction.

**Verified.** Two independent runs produced identical NLL values to the last
floating-point digit (321,670.3 nats and 161,728.0 nats) and identical
`identity_sha256` values.

An earlier version of this section quoted a different identity hash, and the
first reproducibility check failed because of it. The cause was a design flaw
rather than a numerical one: `scoring_commit` was part of the identity, so
committing a documentation change between two runs made identical results look
incomparable. The commit is now recorded as `provenance` and excluded from
identity; `scoring_module_sha256`, which hashes the scoring source itself, is
what decides comparability. Pinned by
`test_a_commit_change_alone_does_not_break_comparability`.

Verification performed:

- The formula reproduces the historical 0.6421 and 3.2043 to three decimals
  from their own stated inputs, confirming it is the same arithmetic.
- The checkpoint's parameter fingerprint recomputes to `14ee6821…` from the file.
- The corpus snapshot's SHA-256 is verified on load and raises on mismatch.
- Scored bytes never exceed source bytes, checked in code.

---

## 5. What this establishes, and what it does not

**Establishes:** a single, fully specified number for SKYLA v0.1 that any third
party can re-derive from the repository contents, and a complete account of why
four earlier figures disagreed.

**Does not establish:**

- That v0.1 is good. At 3.82 bits/byte it remains worse than a trigram baseline
  (3.11) on matched documents. The canonical evaluation makes the number
  trustworthy; it does not make the model better.
- That the model generalises. Both regions are in-domain repository text.
- Any capability, reasoning or intelligence claim.

---

## 6. Historical documents

| Document | Status after this one |
|---|---|
| `PRIME_MODEL_EVALUATION.md` | **superseded**, already carries a banner |
| `CORRECTED_EVALUATION.md` | **superseded**; its arithmetic is correct, its corpus is not current |
| `experiments/screening.json` | valid; a different experiment |
| `experiments/canonical_eval.json` | **canonical** |

None of the earlier documents has been edited to match this one. They remain as
the record of what was believed and why.

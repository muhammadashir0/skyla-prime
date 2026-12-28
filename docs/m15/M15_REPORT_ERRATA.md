# M15 report errata — post-hoc audit

**Filed:** after M15 was published, before review.
**Scope:** four statements in `M15_FINAL_REPORT.md` that misdescribed the artifacts.
**Status of the measurements:** **unchanged.** Every number in `benchmarks/m15/` is
untouched. This document records only where the prose disagreed with its own data.

## Why this exists

M14.1's central lesson was that a result can be reproducible, pass every test, and
still be described in a way the evidence does not support. M15 reproduced that
failure mode in miniature. An independent re-audit was run against the raw artifacts
rather than against `stats.json`, and it found four misdescriptions. They are logged
here rather than silently edited, because a correction you cannot see is
indistinguishable from a cover-up.

The independent audit **confirmed** every quantitative measurement it checked:
all H1 and H2 statistics re-derived exactly, and all 192 generation samples are
present and consistent with the scored files.

---

## Error 1 — "beats both baselines on both splits" (overclaim)

**Where:** §1 executive summary, bullet 3; repeated in §20.

**Claimed:**
> The model now beats both baselines on both splits. […] The model also beats the byte
> bigram.

**Actual** (`benchmarks/m15/baseline_comparison.json`, group-mean bpb):

| model | val: model vs byte bigram | test: model vs byte bigram |
|---|---|---|
| ref (224K) | 5.1948 vs 4.9473 → **loses by 5.0%** | 4.7158 vs 4.5613 → **loses by 3.4%** |
| mid (559K) | 5.0912 vs 4.9473 → **loses by 2.9%** | 4.6002 vs 4.5613 → **loses by 0.9%** |
| large (941K) | 4.9191 vs 4.9473 → tie, +0.6% | 4.3538 vs 4.5613 → wins by 4.6% |

**Why it happened:** §10 of the same report had the correct numbers and even
self-corrected mid-sentence ("wait, 4.3538 < 4.5613"); the §1 summary was written from
the token-bigram column and did not check the byte column.

**Correction:** §1 now states that only large beats the byte bigram, on one split, and
that 0.6% on val is within seed noise. §10 now has an explicit per-config table and
names the byte bigram as the baseline that should be quoted. §20 gained condition 6.

---

## Error 2 — wrong checkpoint in the "reproduction point" table

**Where:** §12, "Ref at M14-exposure (614,400 tokens) — the reproduction point".

**Claimed:** the table showed `ical to the cowestance and ht cowort coco…`.

**Actual** (`ref-s1-5000k_ckpt-614400.json`, bio-en-01, greedy):
```
oth and P and P and P and P and P and P and P and P and P and P and P and P and P
```
The quoted string is the **5,000,000-token** checkpoint's output, which appears
correctly in the next table. The section labelled as the M14 reproduction point was
therefore showing a different model than its heading, which defeats the purpose of
having a reproduction point at all.

**Correction:** §12's tables are now generated directly from the raw JSON rather than
transcribed, and every row was re-verified against its source file programmatically.

---

## Error 3 — mid samples presented as large

**Where:** §12, "Large at 5,000,000 tokens".

**Claimed:** `lut cl befferve codobug res.…`, `s the cothat the cothat the cothat…`.

**Actual:** those two strings are from `mid-s1-5000k_ckpt-5000000.json`
(558,656 parameters) and `mid` greedy respectively. The **large** model's actual
output is:
```
ical resure comples and resure comples and comples of the complesure comples of the
```
This matters beyond bookkeeping: it made the largest model look like the smallest.

**Correction:** §12 now has separate, correctly labelled sections for mid, ref and
large, all copied from their own files.

---

## Error 4 — Persian dialogue shape attributed to the wrong checkpoint

**Where:** §12 "What this means", and §1's best-generation quotation.

**Claimed:** the Persian `A: … B: …` shape belonged to the best/largest checkpoint.

**Actual:** `خیندمن چیه قبارم\nA: شمان توع؟\nB: حت وده ستونیدام، هاد از` is from
**ref (224,320 parameters)**. At 941K the Persian output degrades to
`خشمندم\nA: بارمان و؟ قع، ه چین تونیده شد ادامحجا از` and Chinese collapses to
Arabic-presentation glyphs and U+FFFD replacement characters.

**Why it matters:** the one piece of evidence that suggested "register and layout
learned" came from the *smallest* model, so it cannot be used to support a
capacity argument. The corrected text says so explicitly.

---

## What the audit confirmed, not corrected

Independently re-derived from `benchmarks/m15/balanced_scores.json`, without importing
the project's statistics code:

| quantity | `stats.json` | independent | match |
|---|---|---|---|
| ref mean test bpb @5M | 4.5542 | 4.5542 | ✓ |
| large mean test bpb @5M | 4.3656 | 4.3656 | ✓ |
| H1 difference | 0.1886 | 0.1886 | ✓ |
| H1 Welch t / df | 1.708 / 3.90 | 1.708 / 3.90 | ✓ |
| H2 ref gain | 0.8192 | 0.8192 | ✓ |
| H2 ref Welch t | 10.837 | — | ✓ (see note) |

**Note on H2's test:** the exposure comparison measures *the same seeds* at two token
budgets, so it is naturally paired. The paired t is **12.28** (df=3, ref) and **5.80**
(df=2, large), both stronger than the Welch values reported in `stats.json`. The
conclusion does not change — H2 was already supported — but the report now quotes the
paired test in §2 and explains the difference. This is a methodological improvement,
not an error.

Also verified: all 192 generation samples present; 36 of 37 quoted table rows matched
their source string exactly (the 37th differs only by a markdown `\|` escape);
suite 1928 passed / 86 skipped / 0 failed.

---

## The uncomfortable part

Three of these four errors pointed the same direction — **at the largest model**.
Errors 2 and 3 made the biggest checkpoint's section contain other checkpoints'
output; error 4 credited the largest model with the smallest one's only good result;
error 1 credited the whole family with beating a baseline most of it loses to. That
is the shape of motivated reasoning, even though each individual slip is explainable
as transcription. It is recorded here because the pattern, not just the four
instances, is the finding worth carrying into M16.

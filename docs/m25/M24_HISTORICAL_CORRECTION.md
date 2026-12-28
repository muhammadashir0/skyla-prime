# M24 historical correction

**Scope: retrieval-benchmark claims only.** Nothing else in M22–M24 is affected, and no result
is marked invalid without a stated mechanism.

M25's audit of the M24 benchmark found two defects that make M24's *retrieval capability*
numbering wrong. The original records are preserved unchanged; this page states what they are
and why they cannot be used.

## What is invalid

| M24 statement | status | why |
|---|---|---|
| "answer-only supervision 0.655 vs all-position 0.305" | **INVALID as a capability measure** | Generator sampled values with replacement (D1). A query-agnostic model scores 0.625 on that generator, so 0.655 was ~0.03 above a broken floor, not "above chance". |
| "order-5 n-gram reaches 0.670" | **INVALID** | Same generator defect, plus the n-gram stored windows of length `order-1` while looking them up at length `order` (D2). The correctly indexed n-gram scores ≤0.12 on the fixed map. |
| "the model is at n-gram parity, not above it" | **INVALID** | There was no valid n-gram bar to be at. The real bar is ~chance, and the model was measured against a defective one. |
| "query sensitivity rose to 1.34 bits" | **MISATTRIBUTED** | The value is a consequence of the leaky generator. Measured on a valid split, sensitivity is *larger* (6.4 bits) but **anti-correlated with correctness** — the model moves its distribution in the right direction and is still wrong. The M24 number understated the phenomenon and misread its meaning. |
| "positional schemes all land in a 0.63–0.67 band" | **INVALID as stated** | Same generator. The conclusion (position is not the lever) is unchanged and is now supported by a valid measurement: all four schemes sit at or below the floor with query sensitivity ≤0.023 bits. |
| "the model learned copy-the-first-value" | **NOT CONFIRMED as a copy of slot 0** | On the corrected benchmark the model does not read a slot; it answers from a **memorised key→value table** and largely ignores the context (0.463 with the query corrupted, 0.012 with it intact). The M24 description named a shortcut that this model does not use. |

## What survives, verified

- M23's architecture correctness work (FD 5.6e-7, C==Python 1e-16, one head not four) —
  independent of the generator.
- The loss mask: verified bit-identical when unused, gradient-correct, and genuinely helpful
  (+0.331 on the split M24 used). M25 additionally found it was never wired into the production
  training path (`train_kernel.train()`), which is now fixed in `skyla/native/episode_train.py`.
- The four positional schemes: still gradient-correct and still irrelevant to retrieval. The
  claim that RoPE is not the answer stands, now on valid data.
- Every M22 language-model result (bits/token, context sweeps, champion score). None of it
  depends on the retrieval generator.

## Unvalidated pending re-measurement

These were produced against the same generator or the same assumed 0.5 floor and should be
re-derived before being cited again:

- M23's retrieval table (2/4/8-pair accuracies 0.043 / 0.035 / 0.020), the distance sweep, and
  the multi-head H2/H4 comparison (0.360/0.300). The *conclusion* — no attention — is very
  likely right and is now supported directly by M25, but the numbers themselves are floors
  measured against a task that permitted above-chance guessing.
- M24's scale-up table (0.384 / 0.133 / 0.048) and its query-KL figures.
- Any statement anywhere of the form "chance is 0.5" for this generator family. Chance is
  `1/n_pairs`, computed per episode; M25 computes it and never assumes it.

## Records preserved

`docs/m24/seeds_duplicate_values.json`, `docs/m24/pos_compare_kernel_duplicate_values.json` and
the M24 decision report are kept verbatim. Nothing was rewritten. The M24 report carries a
pointer here.

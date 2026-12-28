# M14.1 erratum — the M14 model is 224,320 parameters, not 1,116,672

**Filed during M15 preflight.** `docs/m14_1/M14_1_FINAL_REPORT.md` states the
model as "1,116,672 parameters (d_model 128, 1 layer, ctx 128, vocab 512)" in §5
and again in the recommendation. That is wrong. The model is **224,320
parameters, `d_model=64`, 3 layers, `ctx=128`, `vocab=512`, single head**.

## What is wrong and what is right

| claim | M14.1 report | actual |
|---|---|---|
| parameters | 1,116,672 | **224,320** |
| `d_model` | 128 | **64** |
| `n_layer` | 1 | **3** |
| context / vocab | 128 / 512 | 128 / 512 (correct) |

Verified three independent ways at M15 preflight:

1. `checkpoints/m14-native-v1/run.json` records `"parameters": 224320`.
2. `checkpoints/m14-native-v1/params.json` loads with
   `TrainConfig(d_model=64, n_layer=3, ctx=128, vocab_size=512)`; the loader sums
   the tensors to 224,320.
3. The C kernel reproduces 224,320 for the same configuration, and a test asserts
   it (`test_kernel_matches_reference_on_the_real_config`).

## How the error happened

It was a transcription error in the M14.1 report, not a measurement. M14's own
documents are correct throughout — `docs/m14/M14_FINAL_REPORT.md` line 117 gives
224,320 and `docs/m14/M14_ARCHITECTURE.md` derives the count tensor by tensor at
`d=64, L=3`. The figures 1,116,672 / `d=128` / `L=1` appear **only** in the M14.1
report; nothing measured them, and no experiment used them.

## What this does and does not change

**Does not change:** every M14 and M14.1 measurement. Loss, bits per byte, the
val/test composition analysis, the entropy figures, the decoding experiment, the
bigram audit and the restoration test were all computed from the real checkpoint
and are unaffected. The report's numbers are right; one architectural description
inside it is wrong.

**Does change:** the framing of the recommendation. M14.1 argued the model was too
small, citing 1.1 M parameters. It is five times smaller than that. The argument
that capacity was a binding constraint is therefore **strengthened**, not weakened
— and M15's capacity hypothesis was designed against the true scale point rather
than the reported one.

**Also changes:** the throughput attribution. M14.1 reported 175 tokens/s forward
and described training as 37 tokens/s at this size. 37 tok/s was correct. The
report's inference that "1.1 M parameters seeing each token less than once" was
the bottleneck is arithmetically right about exposure —
`614,400 tokens processed / 2,144,351 in the corpus = 0.287 epochs` — but it
described a model five times larger than the one that ran.

## Procedure

The M14.1 report is **not rewritten**, per the standing instruction not to
silently revise historical results. This erratum is a separate, dated file, and
`docs/m14_1/M14_1_FINAL_REPORT.md` carries a pointer to it. The erroneous sentence
stays visible where it was written so the correction can be audited against it.

# M22 — Sequence Construction Audit

What the training stream actually contains, measured on the real corpus and split rather
than inferred from the code. Script: `/tmp/m22/sequence_audit.py`, output
`/tmp/m22/sequence_audit.json`. Regression tests: `tests/m22/test_sequence_construction.py`.

## Method

Tokenise the 319 training documents with `nvtok-v1`, under two schemes:

- **plain** — `tok.encode(text)`, which is what `train.py` and the M19/M21 runs used;
- **boundaries** — `tok.encode(text, add_bos=True, add_eos=True)`.

Then audit the windows that `make_batches` would produce (ctx 128, batch 8), and
independently check the input/target shift.

## Findings

| property | measured |
|---|---|
| training tokens, plain | 2,144,294 |
| training tokens, with BOS/EOS | 2,144,932 (+638 = 2 × 319) |
| documents longer than one 128-token window | **319 / 319** |
| longest document | 73,112 tokens |
| windows spanning two documents, plain concat | 1.7% |
| windows spanning two documents, BOS/EOS | 1.3% |
| padding tokens | 0 |
| `<pad>`/`<bos>`/`<eos>` used as a target | 0 (plain) |
| tokens lost to the final window remainder | 38 (0.0018%) |
| input/target alignment | **correct**, `target[i] == input[i+1]` |

## Two claims I had to retract

**1. "The targets come from a different position in the stream."** My first probe
reported `ok_shift = False`. That was a bug in the probe: it advanced the infinite
generator twice and compared the *second* step's inputs against the *first* step's
targets, and it also treated `make_batches`'s yield value as a pair of lists when it is a
list of pairs. Measured properly, alignment is exact. The regression test
`test_targets_are_the_next_token` asserts it at batch sizes 1, 4 and 8 so the question
cannot be left ambiguous again.

**2. The tail-window bug is real but small.** `train_kernel.make_batches` iterated
`range(0, n_windows - batch_size + 1, batch_size)`, which stops before the final partial
batch. At n = 16,752 windows and batch 8 that leaves **8 windows — 1,024 tokens, 0.048% of
the corpus —** that no epoch ever drew. It is a correctness bug and it is fixed (iterate
the whole shuffled order, keep the remainder batch), but it is *not* an explanation for
incoherent output. Stated here so it is not later cited as one. The Python reference
implementation in `skyla/native/train.py` never had this bug; only the kernel path that
every real run uses.

## One audit finding that is not a defect but does constrain generation

This tokenizer exposes ~211 characters at ctx 128 and ~844 at ctx 512, while the median
complete code function is **479 tokens**. Only **5%** of complete functions fit a
128-token window; **55%** fit 512. So at ctx 128 the model never sees a complete function
body in one window, which is a plausible reason for code outputs degenerating into
indentation and identifier fragments rather than structure. This is the justification for
the context experiment, and it is measured rather than assumed.

## The defect that does explain the missing termination

Under plain encoding `<eos>` appears **zero** times in the training stream, so it is never
a target and its probability can never be learned. EOS 0/8 — reported in M21 and again in
every M22 run — is therefore **guaranteed by construction**, not a modelling failure. With
BOS/EOS each special is 319 of 2,144,932 tokens = **0.0149%**, i.e. one draw in 6,724;
that rarity is why M21's boundary variant only reached p(EOS) = 0.011 while still never
terminating. Numbers: `/tmp/m22/eos.py`, `/tmp/m22/eos.json`.

Also measured: **77 of 512 vocabulary entries never occur** in the training stream
(`/tmp/m22/vocab.json`), including all three specials and token 0, which the tokenizer
decodes as a literal NUL byte. Generated text in the domain probe contained runs of those
NUL bytes, so the model does place mass on unreachable tokens.

## Consequence for the milestone

Sequence construction is **not** the cause of the word-salad output. Alignment, masking,
padding and cross-document contamination are all either correct or negligible. The
construction layer *does* fully determine termination (no `<eos>` target ⇒ no `<eos>`
generation), and that single defect is cheap to fix and separately testable.

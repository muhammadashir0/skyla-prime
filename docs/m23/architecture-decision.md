# M23 — Architecture Decision

## The question

M22 showed: no benefit from context beyond ~16 tokens, parity with an order-5 n-gram, and
unlearnable EOS. M23 asked whether that is a defect in SKYLA's implementation or a limit of
its architecture.

## Decision: implementation is CORRECT; architecture is INSUFFICIENT for contextual learning

Not a bug. Verified to exhaustion, in this order:

| candidate | verdict | evidence |
|---|---|---|
| input/target alignment, causal masking | correct | M22, re-verified; 1e-16 C-vs-Python on attention-dependent sequences |
| attention mathematics | correct | finite differences 2e-6; C == Python 1e-16 |
| backward pass | correct | eps-swept finite differences across Q/K/V/Wout/W1/LN |
| optimiser, init, checkpointing | correct | line-by-line + round-trip |
| position table dead | not dead, but weak | 0.13 bits of value, 28% of token magnitude |
| head count | not the cause | validated multi-head 2/4 heads: 0.36 / 0.30 at chance 0.50 |
| init scale, lr, depth | not the cause | 0.257–0.383 across every setting |
| value-path gradient dominance | symptom only | damping V to zero changed nothing |

And the decisive measurement: **replacing attention with uniform averaging improves the
champion by 0.029 bits.** The trained model gains nothing from attention.

## The specific limitation, stated precisely

The architecture has one attention head, position added to the *input* embedding, and is
trained by full-batch SGD with momentum. In that configuration, on every task tested, the
model converges to a **position-free, frequency-matching** solution: its output is invariant
to which key was asked about (0.007 bits KL, 0/40 predictions changed) while it scores 1.000
on tasks that need no conditioning.

Two properties of the architecture contribute measurably:

1. **Position is added at the input**, so it flows into queries and keys. In layer-0 key space
   the same token at two positions has cosine **−0.063**, while two different tokens at the
   same position have **+0.054**. Content matching must fight the position channel to work at
   all.
2. **A single head cannot separate "which position" from "which token" within one softmax.**
   This is not proven impossible in general — the one-line rule scores 1.000, so a solution
   exists — but it is not reachable by this optimiser in any budget tested.

## What the evidence does NOT support

- **Not "transformers cannot do this."** The result is about *this* configuration: one head,
  absolute position at input, SGD+momentum, 60k–220k parameters, ≤2500 steps.
- **Not a claim that scaling up would fail.** Nothing here tests more data or steps on a
  *solvable* task; the failure was reproduced at the smallest possible scale, which is
  evidence about the mechanism rather than the budget.
- **Not a licence to add size.** M21 already showed 6× parameters buys 0.21 bits. Adding
  parameters to a model whose output ignores its input is spending money on a dead end.

## Recommended next milestone (M24), in priority order

Each is cheap, testable at synthetic scale, and falsifiable. **None is adopted in M23** —
the brief forbids redesign before the audit is complete, and a redesign deserves its own
predeclared success criteria rather than being smuggled into this milestone's last hour.

1. **Rotary or relative position in the attention score** (`q·k` computed from *relative*
   offset, not from input-added absolute vectors). This directly addresses finding (1): it
   lets content match independently of absolute position. Cheapest single change with the
   clearest mechanism. Success test: the T1 retrieval task.
2. **Multiple heads with genuinely separate Q/K projections** (the current `Wqkv` is one
   matrix; the multi-head variant I validated splits it per head). Success test: T1 with
   2 and 4 heads at matched parameters — I measured 0.36/0.30 with a *shared* input and
   per-head projections, so this needs the Q/K split done properly before it is judged.
3. **Q/K-specific learning-rate treatment or a warmup on the value path**, only if a
   gradient ratio test shows it changing selection; my damping experiment says the naive
   version does not work, so this is lowest priority.
4. **Curriculum** from the copy task (T2) to retrieval (T1), since induction heads are
   known to bootstrap from copying. Cheap to test.

A redesign is only worth adopting if it passes T1 at synthetic scale, reproducibly, across
seeds — that is the gate M23 has established and quantified a baseline for.

## Production status

Unchanged. `n_approved` = 0. The champion remains
`benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json`. No M23 artifact is a
production candidate, and none is proposed as one.

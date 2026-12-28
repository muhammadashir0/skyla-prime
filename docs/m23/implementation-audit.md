# M23 — Transformer Implementation Audit

Audit of SKYLA's native transformer (`skyla/native/model.py` reference and
`skyla/native/kernels/skyla_native.c` kernel), with independent reference checks.

**Bottom line: the implementation is mathematically correct. It computes gradient-descent
on the right function. The limitation is structural — the trained model conditions on
nothing that requires attention.** Evidence for both halves follows.

---

## 1. Attention

| item | implementation | verdict |
|---|---|---|
| Q/K/V projections | one `Wqkv` of shape `(3d, d)`, rows split into three `d`-blocks | **correct**, verified numerically |
| score | `q_t · k_s` | correct |
| scaling | `1/sqrt(d)` — note `d`, not `d/heads`; there is only one head (see below) | correct for one head |
| softmax | max-subtracted before `exp` (both C and Python), so numerically stable | **correct** |
| causal mask | C forward loops `s <= t`; Python slices `range(t+1)`; backward likewise | **correct** |
| output projection | `Wout`, added to residual | correct |
| gradient of the attention path | finite differences agree to **1.95e-6** (eps 1e-4) and 4e-7 at eps 1e-5 | **correct** |

### Correction to the project's own documentation

Every prior milestone describes the model as **"d64 L3 heads4"**. It has **one attention
head**. `model.py` line 123: *"Decoder-only transformer with a single attention head."*
`NativeKernel.__init__` takes `(V, d, L, T)` and has no head parameter. The "heads4" in the
reports is wrong and has been carried for at least four milestones.

This matters: it means the project has never tested multi-head attention, and the 0.21-bit
return on 6× parameters in M21 was measured on single-head models only.

### Attention is uniform in two of three layers

Attention entropy per layer on held-out corpus text (uniform over `t+1` positions is the
maximum possible):

| checkpoint | layer 0 | layer 1 | layer 2 | uniform |
|---|---|---|---|---|
| champion (M19) | 4.63 | **5.24** | **5.24** | 5.25 |
| M22 ctx128 | 5.13 | **5.24** | **5.24** | 5.25 |
| **untrained init** | 5.24 | 5.24 | 5.24 | 5.25 |

Layers 1 and 2 are at the uniform bound and are **indistinguishable from a freshly
initialised model**. Mean (max weight − min weight) at the answer position: layer 0
`0.107`, layer 1 `0.0014`, layer 2 `0.0028`.

### Ablation: attention contributes nothing, and removing it helps

Replacing every attention output with the *uniform average of values* — discarding the head
entirely — on held-out corpus text:

| checkpoint | normal | attention → uniform average | delta |
|---|---:|---:|---:|
| champion | 5.9413 | 5.9120 | **−0.0293 bits** |
| M22 ctx128 | 5.9520 | 5.9408 | **−0.0112 bits** |

Discarding attention **improves** both models. The champion is a bag-of-tokens model with a
transformer's parameter names. This single measurement explains M22's three findings at once:
unusable long context (nothing reads distant positions), n-gram parity (an n-gram is the same
kind of model but cheaper), and the uniform layers above.

The reimplementation was validated against the repo model's own `forward()` first: both
return 5.9413 bits, so the ablation is measuring the real model, not a lookalike.

## 2. Position information

| item | finding |
|---|---|
| implementation | learned table `pos_emb[t]`, **added at the input** to `tok_emb[tok]` |
| positions distinguishable among themselves | yes: mean pairwise cosine `+0.13`, mean abs `0.51` |
| magnitude | `‖pos‖ ≈ 0.41` vs `‖tok‖ ≈ 1.48` → **28% of the token signal** |
| does changing position change the prediction? | **barely**: 0.007–0.022 bits KL across 64 positions |
| does zeroing it hurt? | yes, by 0.128 bits (champion) — so it *is* used, just weakly |

### The structural problem with where position is added

Because position is added at the input, it propagates into queries and keys. Measured
consequence in layer-0 key space:

| comparison | cosine |
|---|---:|
| the **same token** at positions 10 vs 90 | **−0.063** |
| **different tokens** at the same position | **+0.054** |

**Position dominates token identity in key space.** Two occurrences of one token look less
alike as keys than two unrelated tokens at the same offset. Content matching ("attend to the
position whose token equals my query") is therefore structurally unreliable: the thing the
head must compare is mostly the position, not the token.

This is not the whole story — pinning `pos_emb` to zero throughout retrieval training still
only reached 0.273 (chance 0.50) — but it is a real obstruction that a design adding
position to keys/queries (or using relative position) would not have.

## 3. Feed-forward and residual paths

- Activation: **ReLU** (not GELU/SiLU), `W1` `d→4d`, `W2` `4d→d`. Correct.
- Residual outputs (`Wout`, `W2`) are initialised at `sigma/sqrt(2L)` to stop the residual
  stream growing with depth. Measured `‖x‖` after each block: 2.24 → 2.49 → 2.67. Rising
  slowly, consistent with pre-norm and not diverging. **Correct and effective.**
- Normalisation: LayerNorm, `eps=1e-5`, pre-norm, final norm before the head. Backward
  verified against finite differences.
- Gradient propagation: per-layer gradient norms on real corpus text (champion) —
  layer 0 `‖∇Wqkv‖ 1.95`, layer 1 `0.48`, layer 2 `0.48`. Depth attenuation of ~4× but no
  vanishing; all layers receive signal.

## 4. Training

| item | finding |
|---|---|
| input/target alignment | correct, `target[i] == input[i+1]`, tested at batch sizes 1/4/8 |
| causal loss masking | correct: nothing after position `t` influences position `t` (verified by C vs Python agreement to 1e-16 on retrieval sequences) |
| gradient accumulation | per-sequence `scale=1/batch`, summed — verified against reference `train()` (2.8% difference, explained by warmup) |
| optimiser | SGD + momentum 0.9, global-norm clip 1.0, no weight decay; update math checked line by line |
| weight init | `sigma=0.02`, residual-scaled outputs; verified |
| numerical stability | max-subtracted softmax; no overflows observed at lr up to 0.2 |
| checkpoint save/restore | round-trip verified; champion loads at 224,320 params, `T=128` |

### Gradient correctness: independent finite-difference check

Central differences on the reference model, including the attention path, on a sequence
whose target can only be predicted by attending:

| parameter | best relative error (eps 1e-4) |
|---|---:|
| `l0.Wqkv` Q block | 5.6e-7 |
| `l0.Wqkv` K block | 2.0e-6 |
| `l0.Wqkv` V block | 3.9e-10 |
| `l0.Wout` | 1.7e-7 |
| `l1.W1` | 1.6e-7 |
| `l0.ln1_g` | 1.7e-5 |
| `tok_emb` / `pos_emb` | 2.9e-9 / 1.9e-8 |

The error grows as eps shrinks (1e-4 → 1e-8), which is the signature of finite-difference
round-off, not a bug. **An earlier version of my own check reported 1.06e-4 on `Wqkv` and
looked like a mismatch; the eps sweep showed it was my probe's truncation error.** Recorded
because it is exactly the kind of false positive that would have sent this milestone down
the wrong path.

### C kernel vs Python reference

Max relative logit difference on retrieval sequences (which depend on attention):
**1.1e-16 / 1.4e-16 / 3.9e-16** for `d=16 L=1`, `d=16 L=2`, `d=64 L=2`. Bit-level agreement.
The existing 66 kernel/reference/gradient tests also pass.

## 5. What is *not* an implementation defect

Ruled out by measurement, in the order they were tested:

1. **Alignment / loss masking** — correct (M22, re-verified).
2. **Attention math** — correct; C equals Python to 1e-16.
3. **Backward pass** — correct; finite differences agree to 2e-6.
4. **Causal direction** — correct.
5. **Position table collapse** — positions are distinguishable and are used (0.13 bits).
6. **Head count** — a validated, parameter-matched multi-head implementation (2 and 4 heads,
   gradient-checked to 2e-6) also failed retrieval: 0.36 and 0.30 against chance 0.50.
7. **Init scale** — scaling Q/K up to 8× moved retrieval from 0.257 to 0.383, far from
   solved.
8. **Learning rate** — 0.02 to 0.2, 1 to 3 layers, all pinned at 0.260.

## 6. The one real imbalance (a symptom, not the cause)

`‖∂L/∂V‖` is **66–107×** `‖∂L/∂Q‖` on retrieval, and 55–90× in champion layers 1–2 — the
dead layers. Cause, isolated: the softmax Jacobian `w(1−w)` gates the Q/K gradient while the
value path is gated only by `w`. Sharpening attention 1×→10× cuts the ratio 49→8.6, and it
shrinks with sequence length. This is a mathematical property of softmax attention.

Dampening the V step to 0.3/0.1/0.03/**0.0** of the rest changed retrieval accuracy not at
all (0.257 at every setting). **So V dominance is a symptom of a uniform head, not the reason
it stays uniform.** I record this because the obvious "fix" does not work, and a report that
only listed the imbalance would mislead the next milestone into trying it.

## 7. Verdict

The implementation does what it says: correct forward pass, correct gradients, correct
optimiser, verified against an independent reimplementation. Nothing needs to be repaired
mathematically.

What the trained result shows is different: **the model's answer does not depend on the part
of the input that determines the answer.** Switching only the query key changes the output
distribution by 0.007 bits and changes the prediction in **0 of 40** cases, while the same
model scores 1.000 on a task that needs no query conditioning. That is a statement about what
this architecture learns under this training recipe — not about whether its arithmetic is
right.

The architecture decision that follows from this is in `docs/m23/architecture-decision.md`.

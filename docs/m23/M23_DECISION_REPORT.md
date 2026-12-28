# M23 — Decision Report

**Milestone:** Native Transformer Capability Audit & Contextual Learning Breakthrough
**Branch:** `arena/2a497c0e-skyla-prime`
**Checkpoint approval decision: NOT APPROVED — `n_approved` remains 0.**

M23 asked whether SKYLA's native transformer can learn contextual and compositional
relationships beyond local n-gram statistics. **It cannot, on any task tested.** The
implementation is correct; the architecture does not learn to attend. Both halves are
established with reproducible measurement.

---

## 1. Publication status — NOT PUBLISHED

Verified against the remote, not assumed. The GitHub API reports the branch at
`0512758d` / tree `de1c4eca`, which is **M21**. All M22 and M23 commits exist only locally.

Blocker: `github.com:443` is unreachable (DNS resolves; TCP times out; four push attempts
failed at ~130 s each). `api.github.com` returns 200, so authentication and the API proxy are
fine — the git host specifically is blocked. No firewall, proxy or transport was modified.
Full detail, including the API path I deliberately did not take and why:
`docs/m23/preflight-and-publication.md`.

## 2. M22 reproduction — reproduced

| checkpoint | published | reproduced |
|---|---:|---:|
| champion (M19) | 5.4843 | **5.4843** |
| M22 ctx128 s1 | 5.5875 | 5.5885 |
| M22 ctx256 s1 | 5.7662 | 5.7672 |
| M22 ctx512 s1 | 6.0515 | 6.0516 |

The ≤0.001 differences are the eval-protocol difference M22 documented (joined-then-encoded
vs per-document concatenation). M22's context ordering, n-gram baseline, context-utilisation
curve, EOS finding and generation samples all re-derive correctly.

## 3. Implementation audit — CORRECT

Exhaustively verified; details in `docs/m23/implementation-audit.md`.

- C kernel vs Python reference on **attention-dependent** sequences: max relative logit
  difference **1.1e-16 – 3.9e-16**.
- Analytic gradients vs central differences: **5.6e-7** (Q), 2.0e-6 (K), 3.9e-10 (V), 1.7e-7
  (`Wout`). An error I first measured at 1.06e-4 was **my own probe's truncation error**,
  established by an eps sweep — recorded because it would have sent the milestone hunting a
  bug that does not exist.
- Causal masking verified by perturbation (changing a future token leaves earlier logits
  bit-identical); softmax verified stable with 200×-scaled Q/K; token order changes output.

### Two documentation corrections

1. **The model has ONE attention head, not four.** Every report since M15 says "heads4";
   `model.py` and `NativeKernel` have no head parameter. The project has never tested
   multi-head attention.
2. **Layers 1 and 2 are at the uniform-attention bound** (entropy 5.24 vs uniform 5.25) and are
   numerically **indistinguishable from an untrained initialisation**.

## 4. Independent correctness tests

`tests/m23/test_math_correctness.py`, 7 tests: numerical stability, causal-by-perturbation,
order sensitivity, gradient-vs-finite-difference, kernel-vs-reference on an
attention-dependent sequence, finite gradients, and the untrained-uniformity property.

## 5. Synthetic contextual benchmark — the architecture fails

`docs/m23/synthetic-benchmark.md`, harness in `tests/m23/synthetic_benchmark.py`.

| task | native | order-1 | order-2 | order-5 | chance |
|---|---:|---:|---:|---:|---:|
| C1 constant-after-SEP (control) | **1.000** | 0.000 | 1.000 | 0.350 | — |
| C2 fixed bigram (control) | **1.000** | 0.000 | 0.020 | 0.435 | — |
| T1 retrieval, 2 pairs | 0.043 | 0.000 | 0.030 | 0.507 | 0.500 |
| T1 retrieval, 4 pairs | 0.035 | 0.000 | 0.015 | 0.065 | 0.250 |
| T2 copy-4 | 0.015 | 0.000 | 0.020 | 0.020 | 0.250 |

Controls pass at 1.000 — so the trainer works. Retrieval never exceeds 0.383 across
lr 0.02–0.2, layers 1–3, 1200–2500 steps, and 2/4/8 keys; it pins at 0.257–0.260 in most
configurations.

**The cause, in one line:** switching only the query key moves the output distribution by
**0.00729 bits** and changes the prediction in **0 of 40** cases. The model predicts the two
most frequent values regardless of what was asked, while scoring 1.000 on a task that needs no
query conditioning. A one-line lookup rule scores 1.000 on the same data, so the task is
solvable.

## 6. Context-distance evaluation — flat

| distance | 2 | 4 | 8 | 16 | 32 | 64 |
|---|---:|---:|---:|---:|---:|---:|
| native | 0.113 | 0.140 | 0.153 | 0.107 | 0.113 | 0.123 |
| shuffled control | 0.130 | 0.033 | 0.027 | 0.030 | 0.033 | 0.017 |

Accuracy does not decline with distance — it is **constant at chance from 2 to 64 positions**,
which is the signature of a model that never reads the distant information rather than one
that forgets it. The shuffled control confirms it: perturbing the query the model *does* see
moves it more than any amount of relevant context does.

Note the shuffled control needs care: at gap 0 (distance 2) the informative pair *is* the
relevant one, so there is no distractor to switch to and both columns coincide. That row is
reported rather than smoothed away.

## 7. Special-token and generation correction

M22 established that `<eos>` is never a target under plain encoding, so termination is
unlearnable. M23 **confirms and quantifies** this (0 occurrences plain; 319 with boundaries,
1 in 6,724 tokens) and pins it with regression tests in `tests/m22/test_objective_reachability.py`,
including the guard that `forward()` now refuses misaligned targets. No change to the decoder
was needed or made: the decoder stops correctly *if* EOS is reachable, and the defect is in the
target stream.

**Not done this milestone, deliberately:** making EOS learnable is a change to the target
distribution, which alters the objective. Section 7 of the brief forbids redesign before the
audit finishes, and the audit found the termination gap is not the binding constraint — the
model does not attend, so better termination would only end word-salad sooner.

## 8. Architecture decision

**Implementation correct, architecture insufficient.** Recommended next milestone is in
`docs/m23/architecture-decision.md`: relative/rotary position in the attention score first
(it directly addresses the measured obstruction that position dominates token identity in key
space: same token at two positions has cosine **−0.063**, different tokens at one position
**+0.054**), then genuinely separate per-head Q/K projections, tested against the T1 retrieval
benchmark that now exists.

**Ruled out as causes, each by experiment:** head count (validated multi-head: 0.36/0.30, still
chance), init scale (0.257→0.383 at 8×), learning rate, depth, and value-path gradient
dominance (damping the V step to **zero** changed nothing). That last one matters: the V
gradient is 66–107× the Q gradient, which looks like an obvious culprit, but fixing it does not
work, and the softmax-Jacobian explanation (ratio falls 49→8.6 as attention sharpens) makes it
a symptom.

## 9. Resource usage

CPU only, no GPU/cloud/paid data. Peak RSS ≤ 301 MB; on idle 2 cores the repo trainer runs at
6,509 / 6,888 / 5,860 tok/s for ctx 128 / 256 / 512. Synthetic runs: 8k–10k examples/s at
ctx ≤ 18, 60–120 s per config; the pure-Python multi-head study ran at ~40 examples/s and was
scaled down rather than left running, per §9's "avoid lengthy experiments". Total M23 compute
≈ 1.2 CPU-hours.

## 10. Real-corpus evaluation — NOT PERFORMED, and correctly so

§8 makes real-corpus evaluation conditional on synthetic contextual learning working. It did
not work. Running the corpus evaluation anyway would produce another lower-loss checkpoint that
cannot generate language — exactly what the brief says not to deliver. The M22 numbers remain
the corpus record: champion 5.4843 id / 11.4169 OOD, order-5 n-gram 5.102.

## 11. Success criteria — verdict

| criterion | result |
|---|---|
| learn one reproducible contextual task n-grams cannot solve | **FAIL** — none learned |
| correct generalisation to held-out examples | **FAIL** — at chance on all contextual tasks |
| implementation audited and proven correct | **PASS** |
| independent mathematical correctness tests | **PASS** — 7 added, all passing |
| special-token / termination defect documented and pinned | **PASS** (fix deferred by §7) |
| architecture recommendation with evidence | **PASS** |

**M23 does not succeed on its stated success criterion.** It does establish, reproducibly and
at multiple levels of evidence, *why*: the trained network's output does not depend on the
input that determines the answer, and attention contributes nothing (replacing it with uniform
averaging **improves** the champion by 0.029 bits).

## 12. Provenance and recovery

| item | value |
|---|---|
| branch | `arena/2a497c0e-skyla-prime` |
| parent commit | `69232d4` (M22 tip, local only) |
| tests added | `tests/m23/` — 13 tests, all passing; `tests/m22/` 14 unchanged |
| registry | `docs/m19/M19_EXPERIMENT_REGISTRY.json` updated, `n_approved` = 0 |
| recovery bundle | `docs/m23/` — 12 documents + 22 measurement JSONs; scripts reproduced in `tests/m23/` |
| M23 commit | `de058f25b0a4d8006f181af5f703a42550816e7c` |
| M23 tree | `69b1660b5e8933aa9d151030ec4e9b6d2c82a77d` |
| remote SHA at time of writing | `0512758dfdfec2588dd48b2b1b6dfd30499c8247` (M21) |
| remote tree at time of writing | `de1c4eca52584786e0b3b59d5c973588a5e808bc` (M21) |
| publication | **NOT PUBLISHED** — five attempts; remote independently confirmed still at M21 |

Negative results are preserved in full, including the two methodological errors I made and
corrected (an invalid "control" task, and an n-gram baseline that scored itself only on
examples it had memorised, producing a spurious 100%), and the 1.06e-4 gradient "mismatch"
that turned out to be my probe's precision.

## 13. Remaining blockers

1. **The architecture does not attend.** Root cause of everything from M21 onward. The next
   milestone's gate is the T1 retrieval benchmark now committed in this repo.
2. **Termination still unlearnable** as configured (unchanged from M22, quantified here).
3. **77/512 vocabulary entries unreachable**, including token 0 (a literal NUL).
4. **78% of training tokens are one biology textbook** — every in-distribution number is
   largely a biology number.
5. **Publication blocked** on GitHub egress.
6. Carried and still open: memory expiry/secret detection, prompt-injection defence for
   retrieved documents, per-identity execution limit, encryption at rest, backup automation,
   Arena admin UI, 14 outstanding `M20_*` documents, `pipe-008` retraction unrecorded.

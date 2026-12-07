# M25 — Decision Report

**Milestone:** Query-Conditioned Learning — Benchmark Validation, Learning Signals, Generalization
**Branch:** `arena/2a497c0e-skyla-prime`
**Gate 0: PASSED (after repair) · Gate 1: PASSED · Gate 2: FAILED**
**Final status: BASIC LEARNING ONLY**
**`n_approved` unchanged at 0. Nothing published.**

---

## A. What was independently reproduced

| M24 claim | M25 re-derivation | verdict |
|---|---|---|
| The kernel lacked a loss mask; it is now present | Confirmed in source. `nlp_forward_masked` with `w == NULL` is bit-identical to `k = scale/T`; M24's 27 tests still pass | **reproduced** |
| A mask is not exercised in the production pathway | Confirmed: `train_kernel.train()` never passes `loss_weights`. Only reference scripts used it | **new defect, fixed** (§B) |
| Answer-only supervision helps on the corrected task | Confirmed in direction: +0.331 on the split M24 actually used (0.459 vs 0.128) | **reproduced** |
| The model learns to copy a fixed value rather than retrieve | Confirmed, and the mechanism is now identified (§E) | **reproduced** |
| Held-out values score 0.000 | Confirmed at 0.000 in every configuration and every seed | **reproduced** |
| The model has negligible query sensitivity | Partly contradicted: sensitivity is *large* (6.4 bits) but **anti-correlated with correctness**. M24's low figure came from the wrong split | **corrected** |

Basic learning was reproduced through the real kernel: a constant-answer task and a
read-slot-0 task both reach **1.000 train and 1.000 held-out** in 600 steps at d=32, and a
2-pair copy task reaches **1.000** at d=64/L=2. The training pathway works.

## B. Benchmark defects found or ruled out

Four defects were found. Two were inherited from M24, one was new, and **one was mine**.

**D1 — duplicate values (inherited from M24, already fixed in M24).** A query-agnostic model
scored 0.625 on a task labelled "chance 0.5". Confirmed absent from the M25 generator and
pinned by `test_values_are_never_duplicated_within_an_episode`.

**D2 — the n-gram order was mislabelled (inherited from M24, NOT fixed in M24).** `ngram_eval`
stored windows of length `order-1` and looked them up at length `order`. The longest stored
window was structurally unreachable, so every table silently fell back one order; the reported
"order-5 n-gram = 0.695" was really order-4, evaluated on a generator that also inflated
query-agnostic accuracy. Corrected indexing is in `retrieval_v2.ngram_baseline`, and the honest
number on a fixed map is **≤0.12, i.e. chance**. This means M24's conclusion *"the model is at
n-gram parity"* was wrong in the model's favour: there was no n-gram bar to be at.

**D3 — the mask was never used in the production training path (new).**
`train_kernel.train()` has no `loss_weights` parameter, so the M24 feature existed in the
kernel and in reference scripts but not in the pathway that trains models. Fixed by
`skyla/native/episode_train.py`, which imports the production `lr_at`/`TrainConfig` and follows
`train()`'s update rule line for line. Every M25 number goes through the mask in the real kernel
entry point.

**D4 — my own "unseen bindings" split was mostly seen bindings (new, found by my own test).**
With 8 keys × 8 values there are only 64 possible bindings, so 800 training episodes covered
**47%** of the bindings I was evaluating on. The split now declares 16 withheld bindings
explicitly (covering all 8 keys and all 8 values, so every symbol stays familiar) and trains on
the complement. Verified overlap: **0/1200**. This error inflated my first headline from 0.047
to 0.459, and it is the single most important correction in this milestone.

**Ruled out:** fixed-slot prediction (uniform over slots by construction, 0.35–0.65 CI),
target leakage through tokenisation or ordering (measured, not assumed — see the Gate 0 table),
and non-reproducible generation (same seed ⇒ identical fingerprint).

## C. What the model demonstrably learned

- **A constant answer** — 1.000 train, 1.000 held-out, loss 0.000 (T1a).
- **To read a fixed position and copy it** — 1.000/1.000 (T1b, `read-slot-0`).
- **A copy rule over variable content** — 1.000/1.000 at d=64/L=2 (T1c).
- **A key→value lookup table, perfectly** — 1.000 train and 1.000 test on a fixed map, all
  three seeds, with train loss **0.000** under answer-only supervision.
- **To answer from that table with no reference to the context** — §E.

These are real capabilities of the training pathway. None of them is retrieval.

## D. What it demonstrably failed to learn

- **Retrieval of a held-out binding.** 0.047 (3 seeds, range 0.022–0.065) against a measured
  floor of 0.520. Below chance, significantly.
- **Generalisation from a memorised map to new bindings of the same symbols.** The model trained
  on a fixed map scores 1.000 on that map and 0.115 on novel bindings — it has no mechanism to
  transfer. Providing the *training* bindings makes it worse, not better.
- **Use of the query when the answer is not in its table.** §E.
- **Any use of unseen key symbols** beyond chance (B: 0.10–0.18, floor 0.542).
- **Any use of unseen value symbols at all** (C: 0.000 in all 12 runs, as expected structurally
  and reported separately, not as evidence about relational learning).

## E. Query-conditioning evidence

This is the section that decides the milestone, and the answer is unambiguous.

Measured on the held-out split (600 episodes, d=64/L=2, 4000 steps, seed 1):

| probe | result | reading |
|---|---|---|
| accuracy, correct query | **0.012** | essentially never right |
| accuracy, query corrupted to an absent token | **0.463** | answering *without* a valid query works |
| sensitivity (KL between paired queries) | **6.43 bits** | the output moves enormously |
| directed movement toward the new correct answer | **+0.809** | the movement is *correctly directed* |
| tracking (both swaps answered right) | **0.000** | and it is never actually right |
| distractor insertion preserves answer | **0.000** | one unrelated pair changes everything |

**What this means.** Queries are not ignored. The model computes the queried key, retrieves
that key's value from its memorised table, and places it at the answer position — a directed,
query-dependent, internally coherent operation. It scores 0.012 because on held-out bindings
the memorised value is *the wrong answer*, and it is confidently wrong. Corrupting the query
destroys the lookup and the model falls back on a generic prior that happens to be right 46% of
the time.

So the failure is not "the query has no influence". The failure is that **the model uses the
query to index a table instead of to search the context.** That is a sharper and more useful
diagnosis than M24's, and it also explains why distractors destroy it (0.000): the lookup is
keyed on a position-free table, and any change to the context invalidates the assumption that
the table's answer is admissible.

**Sensitivity is defined as** mean KL(P(answer | context, q₁) ‖ P(answer | context, q₂)) in
bits over paired episodes differing only in the query token. It is reported alongside
**directed movement** precisely because a large sensitivity with zero tracking is a warning, not
a success — which is exactly the pattern measured here.

## F. Generalization results

d=64, L=2, ctx=6, batch 32, lr 0.05, 4000 steps, 2000 training episodes, 3 seeds per cell.
Every cell shows mean accuracy over seeds; floors are computed per episode from 1/n_pairs and
measured empirically, never assumed.

| training | test split | seed 1 | seed 2 | seed 3 | mean | floor |
|---|---|---:|---:|---:|---:|---:|
| random map (novel bindings) | memorized | 0.525 | 0.447 | 0.528 | 0.500 | 0.508 |
| random map | **A_novel (held-out bindings)** | 0.053 | 0.065 | 0.022 | **0.047** | **0.520** |
| random map | B unseen keys | 0.462 | 0.532 | 0.453 | 0.482 | 0.542 |
| random map | C unseen values | 0.000 | 0.000 | 0.000 | 0.000 | 0.522 |
| random map | D permutation | 0.603 | 0.460 | 0.578 | 0.547 | 0.527 |
| fixed map (memorised) | memorized | 1.000 | 1.000 | 1.000 | **1.000** | 0.508 |
| fixed map | **A_novel** | 0.115 | 0.115 | 0.115 | **0.115** | 0.520 |
| fixed map | B unseen keys | 0.103 | 0.105 | 0.120 | 0.109 | 0.542 |
| fixed map | C unseen values | 0.000 | 0.000 | 0.000 | 0.000 | 0.522 |
| fixed map | D permutation | 1.000 | 1.000 | 1.000 | **1.000** | 0.527 |

All-position supervision, for the same cells: random map 0.000 / 0.000 / 0.000 (seeds 1–3) on
A_novel; fixed map 1.000 on memorized and 0.115 on A_novel. The mask is worth +0.331 on the
split M24 used and +0.047 on the genuinely held-out split — the difference between those two
numbers is entirely the split defect D4.

**D_permutation = 1.000 while A_novel = 0.115 is the load-bearing contrast.** The same model,
same symbols, same query, permuted context: perfect. Change only the binding: 0.115. Order
invariance is therefore satisfied and irrelevant; what the model lacks is association
generalisation.

## G. Comparison with non-neural baselines

All measured on the identical evaluation sets, every example scored, none skipped.

| baseline | A_novel (held-out) | memorized |
|---|---:|---:|
| uniform random (1/n_pairs, computed) | 0.500 | 0.500 |
| copy first value | 0.475 | — |
| copy last value | 0.525 | — |
| most-frequent value | 0.475 | — |
| copy second value | 0.525 | — |
| **best query-independent** | **0.525** | 0.508 |
| order-5 n-gram (correctly indexed) | ≈0.04 | ≈0.02 |
| **native transformer, answer-only** | **0.047** | **1.000** |

The model does not beat any query-independent baseline on the held-out split; it is far below
them. On the memorised split it beats everything trivially, which is what memorisation looks
like. **No neural advantage over an n-gram is claimed, because none was measured** — and on
this task the n-gram is also at chance, so "n-gram parity" would equally be an empty claim.

## H. Training objective and gradient findings

Answer-only supervision concentrates the full loss on one position and multiplies the effective
step there by the sequence length (6 at ctx 6). Recorded for every run: gradient norm by group
(`tok_emb`, `Whead`, and Q/K/V/Wout per layer, with Q/K/V split inside the shared `Wqkv` matrix,
which a single Wqkv norm cannot distinguish).

Final gradient norms, random-map task, seed 1:

| group | norm | ratio to Q |
|---|---:|---:|
| `tok_emb` | 0.275 | 1.3× |
| `Whead` | 0.205 | 0.9× |
| `l0.Q` | 0.218 | 1.0× |
| `l0.K` | 0.169 | 0.8× |
| `l0.V` | 0.135 | 0.6× |
| `l0.out` | 0.083 | 0.4× |
| **`l1.Q`** | **0.0028** | **0.013×** |
| `l1.K` | 0.0034 | 0.016× |
| `l1.V` | 0.030 | 0.14× |

Two findings. First, the **second layer's Q and K receive ~1/80th of the first layer's
gradient** — the second attention block is effectively not being trained, whatever the first one
does. This is not the dV/dQ imbalance M23 chased (here V is *smaller* than Q at layer 1); it is a
layer-depth effect and it is new. Second, the mask changes the *magnitude* of gradient reaching
the embeddings but not the ordering, so it does not repair the depth asymmetry.

No gradient multiplier was introduced; the brief forbids it without a mathematically justified
experiment, and this measurement does not yet justify one — it identifies a locality to test.

## I. Gate decisions

**Gate 0 — Benchmark validity: PASSED, after repair.**
32 automated assertions in `tests/m25/test_benchmark_invariants.py`: unique keys and values per
episode, exactly one correct answer, no fixed slot predicting the answer (0.35–0.65), measured
query-independent floors, zero binding overlap between training and the held-out split, disjoint
symbol splits, counterfactual answers that change with the query, reproducibility from seed, and
distinct fingerprints per split. Three of these tests failed on first run and each failure was a
real defect — including one in my own design (D4).

**Gate 1 — Basic learning: PASSED.**
T1a 1.000, T1b 1.000, T1c 1.000, T2 (single pair) 1.000, all through the real kernel path with
held-out verification.

**Gate 2 — Query-conditioned relational learning: FAILED.**

| criterion | result |
|---|---|
| strong performance on unseen bindings | **FAIL** — 0.047 vs floor 0.520 |
| materially above the strongest query-independent baseline | **FAIL** — 0.047 vs 0.520 |
| query-dependent selection under paired counterfactuals | **PARTIAL** — directed (+0.809) and sensitive (6.43 bits), but tracking 0.000 |
| robustness to pair order and query position | **PARTIAL** — order invariant only where the table applies (D=1.000); distractor insertion 0.000 |
| consistency across three seeds | PASS — sd 0.022 |
| paired statistical comparison vs baseline | **FAIL** — mean 0.047, lowest 95% bound 0.009, against a 0.520 baseline |

Two partial passes and four failures. **No claim of contextual relational learning is made.**

**Gate 3 — Language capability: outside scope, not attempted.** Synthetic results here say
nothing about generation quality, and no model is promoted.

## J. Tests and repository integrity

- `tests/m25/test_benchmark_invariants.py` — 32 tests, **32 passing, 0.5 s**.
- `tests/m24/` — 27 tests, still passing (mask bit-identity, four positional schemes,
  champion load).
- Total suite for M24+M25: **59 passing**.
- The champion checkpoint is unchanged and still loads with 224,320 parameters at ctx 128; no
  architecture, tokenizer, corpus or inference default was touched.
- The mask default remains backward-compatible (all-ones/`None` bit-identical), pinned by test.
- No reset, rebase, discard or overwrite of M24 work. I committed only at the end on explicit
  instruction for a final state record.

## K. Artifacts and registry changes

| artifact | contents |
|---|---|
| `tests/m25/retrieval_v2.py` | generator, invariant checker, five splits, six baselines, fingerprints |
| `tests/m25/tasks.py` | graduated task suite T1a–T2 |
| `tests/m25/exp_phase_c.py` | mask × map pilot |
| `tests/m25/exp_phase_d.py` | counterfactual, permutation, distractor, corruption probes |
| `tests/m25/exp_final.py` | 12-run, 3-seed paired confirmation |
| `tests/m25/test_benchmark_invariants.py` | Gate 0 assertions |
| `skyla/native/episode_train.py` | production-path episode trainer with the mask |
| `docs/m25/data/*.json` | every number in this report |
| `docs/m25/M24_HISTORICAL_CORRECTION.md` | what M24 got wrong and what survives |
| `docs/m25/benchmark_spec.md` | generator invariants and split definitions |
| registry | M25 record added, `n_approved` **0** |

## L. Remaining uncertainties

1. **Whether a retrieval mechanism is reachable at this scale at all.** The failure is
   consistent and the mechanism is understood, but I have not shown that any amount of this
   training would produce search-over-context. Longer runs to 16k steps showed accuracy crawling
   0.31→0.47 on the *leaky* split, which no longer corresponds to a real held-out result.
2. **The layer-1 Q/K gradient collapse (1/80th).** Measured, not explained. It may be the
   proximate reason a second attention block cannot learn to combine query and context.
3. **Whether the fixed-map 1.000 is genuinely "learned" in any generalisable sense.** It is a
   64-entry table fitted perfectly; nothing transfers. Calling it learning is defensible only
   because it is learned through the same pathway as everything else.
4. **Single architecture family.** All conclusions are for this d=64/L=2/ctx=6 kernel. M22's
   context results and M23's multi-head results were not re-tested against the corrected
   benchmark, and now that the benchmark has changed twice, they should be treated as unvalidated.
5. **Two-task extrapolation.** T1c and T3 differ in more than "query selectivity" (T1c's answer
   is always the last pair, so it may admit a cheaper solution). The T2→T3 step is cleaner, and
   both fail the same way.

## M. Recommended M26 direction

The evidence points at one specific, cheap, falsifiable experiment rather than more scale:

1. **Test whether a context-search mechanism can be induced at all with an explicit two-term
   score**: content similarity plus relative offset, i.e. give attention *separate* channels for
   "which key is this" and "where is it", instead of hoping one dot product learns both. This is
   a minimal architectural change with a clear prediction — if content-matching alone cannot
   drive selection, the failure is representational, not an optimisation accident.
2. **Investigate the layer-1 Q/K gradient collapse before adding capacity.** ~1/80th of the
   layer-0 gradient is a concrete anomaly with a concrete test (per-layer LR or residual
   scaling), and it may be the whole story.
3. **Keep Gate 0 as a gate, not a footnote.** Three of its tests failed on first run; two caught
   real defects and one caught mine. Any future task change must re-pass it before a number is
   read.
4. **Do not** add parameters, context, heads or training steps for this question. M21 showed 6×
   parameters bought 0.21 bits; M25 shows the failure is structural, not budgetary.

---

### Status

**BASIC LEARNING ONLY.** The model learns constants, positions, copies and tables, exactly and
across seeds. It does not learn to retrieve a value for a key it has not memorised, and it fails
in a specific, diagnosed way: it answers from its table and ignores the context. Gate 2 is not
met, no candidate is approved, and nothing is published.

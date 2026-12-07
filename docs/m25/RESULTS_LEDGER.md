# M25 results ledger — what every number is, and whether it may be cited

The brief requires each headline result to reference its exact split, configuration, seed,
checkpoint and evaluator. This ledger is the single place those attributions live. Nothing here
is inferred: every row is backed by a file in `docs/m25/data/` or was re-derived during the
reconciliation pass and is reproducible from the commands in each section.

**Evaluator version.** All M25 numbers use `tests/m25/retrieval_v2.py` at commit `b592863`,
whose evaluator seeds are train `1000+seed` and test `777`. Numbers produced with the M24
evaluator (`tests/m24/retrieval_benchmark.py`) are marked separately and are **not** comparable.

---

## 1. VALID — cite these

| result | value | split / config | seeds | source |
|---|---|---|---|---|
| Memorised table, fully fitted | **1.000**, train loss 0.000 | `memorized`; d64 L2 ctx6 · 4000 steps · batch 32 · lr 0.05 | 1,2,3 | `data/phaseC_3seed.json` |
| Holdout **leak fixed** — genuinely unseen bindings | **0.047** (0.053 / 0.065 / 0.022) | train `A_novel_train` → test `A_novel`; same config; floor **0.520** | 1,2,3 | `data/phaseC_3seed.json` |
| Same, independent reproduction | **0.012** | train `A_novel_train` → test `A_novel`; **d32 L1 ctx6 · 6000 steps**; floor 0.513 | **7** | reconciliation run, §F/R8 |
| Fixed map → novel bindings | **0.115** | train `memorized` → test `A_novel`; d64 L2 | 1,2,3 | `data/phaseC_3seed.json` |
| Order invariance where the table applies | **1.000** | `D_permutation` after `memorized` training | 1,2,3 | `data/phaseC_3seed.json` |
| Unseen value symbols | **0.000** | `C_unseen_vals`; floor 0.522 | 1,2,3 | `data/phaseC_3seed.json` |
| Unseen key symbols | 0.482 | `B_unseen_keys`; floor 0.542 | 1,2,3 | `data/phaseC_3seed.json` |
| Query-independence floor | **0.500–0.542** measured; 0.500 theoretical | all splits, n=5000 | — | `retrieval_v2.all_query_independent` |
| Correct n-gram baseline | **≤0.12** (chance) | `memorized` and `A_novel`; orders 1–7, corrected indexing | — | reconciliation §B |
| Mask helps on the split M24 used | +0.331 | random map, answer-only vs all-position | 1,2,3 | `data/phaseC_3seed.json` |
| Mask helps on the genuinely held-out split | +0.047 | same, `A_novel` | 1,2,3 | `data/phaseC_3seed.json` |
| Basic learning | 1.000 ×4 | constant, slot-0, copy-last, single pair | 1 | reconciliation §F |
| Layer-1 Q/K gradient starvation | ≈1/80 of layer 0 | d64 L2, random map | 1 | `data/phaseD_heldout_probe.json` |
| Update-rule equivalence | 6.9e-18 | `episode_train` vs hand-transcribed reference rule | — | `tests/m25/test_production_path.py` |
| Duplicate-value inflation (M24 defect) | **0.625** vs labelled 0.5 | reproduced from the original generator | — | reconciliation §B |

## 2. INVALID — do not cite as capability evidence

| result | why invalid |
|---|---|
| M24: answer-only **0.655**, all-position **0.305** | Duplicate-value generator. The query-agnostic floor on that generator is **0.625**, so 0.655 was 0.03 above a broken floor. |
| M24: **"order-5 n-gram = 0.670"** | Same generator, plus the n-gram stored `order-1` context and looked up `order`. Correctly indexed the baseline is ≈chance. |
| M24: **"at n-gram parity"** | There was no valid n-gram bar. The real bar is ≈chance. |
| M24: **"query sensitivity rose to 1.34 bits"** | Consequence of the leaky generator. On a valid split sensitivity ranges 2.4–17.2 bits; the magnitude was never the discriminating quantity. |
| M24: **"positional schemes all land at 0.63–0.67"** | Leaky generator. The *conclusion* (position is not the lever) stands and is now measured validly. |
| M24: **"learned copy-the-first-value"** | Not what the corrected benchmark shows. The fixed-map model indexes a **table**; the random-map model does something weaker still (see §3). |
| M23: retrieval 0.043 / 0.035 / 0.020, distance sweep, multi-head H2/H4 0.360/0.300 | Produced against the same generator family and an assumed 0.5 floor. The conclusion — no attention — is very likely right and is now supported directly, but the numbers are unvalidated. |

## 3. SUPERSEDED — kept for the record, with the reason

| result | superseded by | reason |
|---|---|---|
| M25: **0.459** on "A_novel" | 0.047 | My own split had **47% binding overlap** with training. With 8×8 symbols only 64 bindings exist, so a random map covers nearly all of them. Found by my own invariant test failing. |
| M25: mask effect **+0.331** | +0.047 | Same defect: the +0.331 was measured on the leaky split. Both are valid numbers for *different* splits; they must never be averaged or compared. |
| M25 `data/phaseD_longrun.json` trajectory 0.31→0.47 | 0.047 | Predates the split fix, so it is **not** a held-out result. Kept only to document why longer training was attempted. |
| M25: single sensitivity value quoted as "the" figure | 2.4–17.2 range | Sensitivity varies with split and seed. The stable finding is the decomposition (directed vs tracking), not the magnitude. |

## 4. The two failure modes, not one

The original report presented one mechanism. Reconciliation separates two, and they belong to
different models:

| model | trained on | correct query | corrupted query | mechanism |
|---|---|---:|---:|---|
| fixed-map | one memorised table | 0.012 | **0.463** | indexes the table, ignores the context |
| random-map | novel bindings each episode | 0.128 | 0.110 | barely conditions on the query at all |

Neither is retrieval. The fixed-map failure is an inductive-bias problem; the random-map failure
is the stronger statement, because the model cannot memorise its way out and still does not learn
to use the query.

## 5. Configuration provenance

| field | value |
|---|---|
| kernel | `skyla/native/kernels/skyla_native.c`, positional scheme `absolute` |
| trainer | `skyla/native/episode_train.py::train_episodes`, verified bit-identical to the reference update rule |
| reference runs | d=64, L=2, ctx=6, batch 32, lr 0.05 constant, no warmup, clip 1.0, momentum 0.9, 4000 steps, 2000 training episodes |
| reproduction | d=32, L=1, ctx=6, same optimiser, 6000 steps, seed 7 |
| checkpoints | **none saved.** M25 trained from `init_kernel_weights(seed)` and discarded weights; the champion `ckpt-8593` was never loaded for training. Every M25 result is therefore reproducible only by re-running, not by restoring a checkpoint. |
| evaluator | `tests/m25/retrieval_v2.py`, test seed 777, floors computed per episode |

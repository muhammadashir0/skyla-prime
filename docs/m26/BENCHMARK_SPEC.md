# M26 Four-Task Benchmark Specification (`tasks_v1`)

**Version:** `tests/m26/tasks_v1.py` (Gate 0 validated by `tests/m26/test_m26_tasks.py`, 23 tests).
**Seed / Split:** Eval `n=400–600`, `seed=777`; Train `n=3000`, `seed=10`.
**Cross-process reproducibility:** Verified via `zlib.crc32` (after patching M25 `retrieval_v2.py` from `hash(split)` to `zlib.crc32(split.encode())`).

## Tasks

| Task | Pattern | Reference Rule | Max Len | Uniform | Best Fixed Slot | N-gram 5 | Fingerprint (seed 777, n=600) |
|---|---|---|---|---|---|---|---|
| **A_identity** | `COPY X -> X` | 1.000 | 2 | 0.125 | 1.000 @1 (by construction) | 1.000 | `66328ff696d6527c` |
| **B_previous** | `t0..t_{m-1} PREV -> t_{m-1}` | 1.000 | 7 | 0.083 | 0.303 @3 | 0.309 | `20d90bf31a7eda1f` |
| **C_induction** | `... A B ... A -> B` | 1.000 | 19 | 0.021 | 0.111 @6 | 0.025 | `9fac4a0bd181ef76` |
| **D_binding (held)** | `K1 V1 ... Kx -> Vx` | 1.000 | 6 | 0.500 | 0.512 @3 | 0.615 | `06ca2d035e066181` |

## Invariants & Controls
- **Task C:** `max_prefix=10`, `max_gap=6`, `n_sym=48`; head symbol occurs exactly twice; 0 items solvable by previous-token rule; all fillers distinct per item; continuation never among fillers.
- **Task D:** Uses M25's `m25_binding_pools()` (48 train bindings, 16 disjoint held-out bindings). Training on `held` and evaluating on `held` gives 0.997 5-gram accuracy (leak control); honest `TRAIN_B -> HELD` stays <0.20 for n-gram.
- **Kernel guard:** `skyla/native/kernel.py` raises `ValueError` in `forward` and `backward` if `len(tokens) > self.T` (preventing silent `-1.0` stale-buffer reads).

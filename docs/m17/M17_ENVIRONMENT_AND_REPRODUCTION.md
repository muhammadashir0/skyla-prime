# M17 — Environment and Reproduction

Everything needed to rebuild or re-verify the M17 state.

---

## 1. Environment (from `M17_BASELINE_MANIFEST.json`)

| Property | Value |
|---|---|
| CPU | Intel Xeon @ 2.60 GHz, **2 logical cores** |
| RAM | 3 939.9 MB |
| Disk free at start | 10.46 GB |
| OS / kernel | Linux 6.1.158+ x86_64, glibc 2.36 |
| Python | 3.11.2 (`/tmp/env4/bin/python`) |
| numpy | **absent** |
| torch | **absent** |
| Compiler | gcc 12.2.0, OpenMP headers present |
| GPU | **none** |
| Baseline fingerprint | `18224d7848052d6cf689f04a30f652f4085892d3a5537549e749d8a3b4f657ce` |

The manifest is frozen. `--write` refuses to overwrite it; use `--verify` to detect
host drift:

```bash
python -m skyla.m17.baseline --verify docs/m17/M17_BASELINE_MANIFEST.json
```

The M16 baseline tool was deliberately **not** re-run, so M16's numbers keep the
environment they were measured on.

---

## 2. No-dependency constraint

Nothing in M17 imports numpy, torch, scipy or any package outside the standard
library plus the project's existing FastAPI/httpx stack. Consequences that shaped the
implementation:

| Constraint | Effect |
|---|---|
| No numpy | the reference implementation (`reference_impl.py`) is pure Python; the Bradley-Terry matrix inverse is hand-written Gauss-Jordan; evaluation is loop-based |
| No torch | inference runs on the project's own C kernel via ctypes |
| No PyPI | the network was unreachable for installs; every tool was written, not fetched |

The pure-Python reference is a *feature* here: an implementation that shared code
with the kernel could not be used to verify it.

---

## 3. Reproducing the verification

### 3.1 Kernel arithmetic (fast, ~1 s)

```bash
python - <<'PY'
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from skyla.m17 import reference_impl as R
k = NativeKernel(V=64, d=16, L=2, T=32); init_kernel_weights(k, seed=7)
toks = list(range(1, 13))
print(R.compare_forward(k, toks).summary())
print(R.numeric_gradient_check(k, toks[:-1], toks[1:], "l0.Wqkv", n_indices=3)["passed"])
PY
```

Expected:

```
max|diff|=7.286e-17 mean|diff|=6.666e-18 ... -> PASS
True
```

### 3.2 Learning levels (~10 min for L1, longer for L4)

```bash
python -m skyla.m17.learning_verify --only L1 L3
python -m skyla.m17.learning_verify            # all levels
```

### 3.3 Corpus manifest

```bash
python -m skyla.m17.corpus_manifest            # prints partitions, no write
```

Expected: 319 train / 79 val / 53 test, 0 cross-partition duplicates, and
`train_script_chars` containing **no** `han` or `kana` key.

### 3.4 Model evaluation

```bash
python -m skyla.m17.evaluation --out docs/m17/M17_MODEL_EVALUATION.json
```

Requires a checkpoint at `SKYLA_M17_CHECKPOINT`. Without one, every axis reports
`unmeasured` — deliberately, rather than reporting zero.

### 3.5 Full test suite

```bash
python -m pytest tests/ -q
```

### 3.6 The product, locally

```bash
export SKYLA_EGRESS_MODE=policy
export SKYLA_M17_CHECKPOINT=benchmarks/m17/runs/lvl4-english/final.json
python -m uvicorn skyla.api.app:app --host 0.0.0.0 --port 8000
# then open http://localhost:8000/chat/
```

---

## 4. Rebuilding from nothing

| Step | Command | Notes |
|---|---|---|
| 1 | clone the repository at the M17 commit | checksums are not needed for source |
| 2 | restore M16 weights if you need them | `/home/user/v150-m16-preserved/weights-m16.tar.gz`, verify with `SHA256SUMS.txt` |
| 3 | confirm the corpus | `datasets/` must exist; the suite fails loudly if not |
| 4 | recompile the C kernel | automatic at first import; requires gcc + OpenMP |
| 5 | regenerate the convergence checkpoint | `benchmarks/m17/runs/lvl4-english/` is not committed |
| 6 | run the suite | `python -m pytest tests/ -q` |

Step 5 is the expensive one (~7 h). It is reproducible in *procedure* and in
*seeding*, but not bit-for-bit across different CPU counts: the kernel uses OpenMP
with `schedule(static)`, and reduction order across threads changes the last bits of
a gradient. Two runs on the same host with the same thread count are deterministic;
across hosts they are statistically, not bitwise, reproducible. This is stated rather
than glossed because "reproducible" is often claimed to mean something stronger.

---

## 5. Determinism

| Component | Deterministic? | Condition |
|---|---|---|
| Forward pass | yes | same weights, same input, same thread count |
| Greedy generation | yes | temperature 0 |
| Sampled generation | yes | same `seed` |
| Training | yes on one host | same thread count; see §4 step 5 |
| Reference implementation | yes | pure Python, single-threaded |
| Bradley-Terry | yes | fixed iteration count, no random init |

---

## 6. Timing observed (for budgeting)

| Operation | Time on the baseline |
|---|---|
| `reference_impl` forward comparison (V=64) | < 1 s |
| forward comparison at V=512, d=64, L=3 | ~30 s |
| L1 gate (300 steps) | 8–13 min |
| one training step (batch 8 × 128) | ~2.1 s under load |
| convergence run (≈11.7 K steps) | ~7 h |
| full test suite (pre-M17 baseline) | 265 s |
| `corpus_manifest` build | ~85 s |

These are wall-clock numbers on a contended 2-core host. A dedicated host would be
several times faster; the report does not claim otherwise.

# M14 — State Preservation Audit

**Run before any M14 change. Date:** 2026-12-01
**Branch:** `arena/2a497c0e-skyla-prime`

---

## 1. Git state

| Check | Result |
|---|---|
| Local HEAD | `0dad391720eb8c359eea946f3d24b3cc41c4351b` |
| Branch | `arena/2a497c0e-skyla-prime` |
| Working tree | **clean** (no modified, no untracked) |
| M13 commit `0dad391` present | yes (`git cat-file -t` → commit) |
| Remote HEAD (via API) | `0dad391720eb8c359eea946f3d24b3cc41c4351b` |
| Local == remote | **YES** |

## 2. Preservation bundle

| Item | Result |
|---|---|
| `/home/user/v130-m13-preserved/` | present |
| `sha256sum -c SHA256SUMS.txt` | **3/3 OK** (bundle, tarball, manifest) |
| Restoration | previously verified by cloning and running the suite in the clone |

## 3. Knowledge engine (frozen for M14)

| Check | Result |
|---|---|
| Corpus fingerprint | `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` |
| Documents / chunks | 451 / 10,336 |
| Engine files vs M12 frozen manifest | **no drift** (7/7 hashes match) |
| M12/M13 benchmark labels | untouched |
| Retrieval thresholds | untouched (0.80) |

## 4. Test baseline

```
1716 passed, 86 skipped, 0 failed  (165.57 s)
```

## 5. Model artifacts present before M14

| Artifact | Status | Relevance to M14 |
|---|---|---|
| `skyla/prime/` (v0.1 stack) | prior milestone code | **superseded**, not reused |
| `checkpoints/v0.1` | **contaminated** | **must not be used** |
| `checkpoints/WITHDRAWN-leaked-split-*` | withdrawn | must not be used |
| `checkpoints/v0.2-sanitized-500steps-s1337` | experimental | superseded |
| `skyla/prime/artifacts/checkpoint/params.json` | ignored, generated | not a record |

### Why the prior v0.2 checkpoint is not reused

Its own `PROVENANCE.json` records a fatal methodological problem for M14's
purposes:

> `"split": "train [0, 90%) / val [90%, 95%) / test [95%, 100%)"`

That is a **contiguous token range**, i.e. a random-window split. M14 §6
requires splits by **document or source group**, with near-duplicate detection
between splits. A contiguous slice of a corpus assembled from whole documents
puts pieces of the *same document* on both sides of the boundary, which leaks.

The prior run also states of itself: *"Trained at 0.12 epochs. Expected held-out
performance is indistinguishable from v0.1. Do not cite this as an improvement."*

M14 builds a new pipeline with document-level splits. It reuses no weights, no
tokenizer, and no split manifest from any earlier model.

## 6. Secret and credential scan

| Check | Result |
|---|---|
| Quarantine list (`QUARANTINED_FILES`) | 2 entries, **neither present in the corpus** |
| Credential patterns (`CREDENTIAL_PATTERNS`) | 7 patterns |
| Scan across all 451 corpus documents | **0 hits** |

The corpus is clean of credential material. The scanner is reused, not rewritten,
because it is already tested (`tests/prime/test_corpus_policy.py`).

## 7. Environment, measured

| Resource | Value | Method |
|---|---|---|
| CPU cores | 2 | `nproc` |
| RAM total / available | 3939 MB / 3331 MB | `free -m` |
| GPU | **none** | no `/dev/nvidia*`, no `/dev/kfd` |
| SIMD | avx512f, avx2 | `/proc/cpuinfo` |
| Python | 3.11.2 | `python -V` |
| numpy / torch / jax / tensorflow | **all ABSENT** | import attempt |
| Effective matvec throughput | **~40 MFLOPS** | measured, 48→160 dim |

**There is no numerical library and none can be installed** (PyPI unreachable,
and M14 forbids installing unreviewed packages). Every multiply-add is an
interpreted loop iteration. This single fact determines the architecture, and
§8 of `M14_ARCHITECTURE.md` works through the consequences.

## 8. Verdict

**PASS.** No expected state is missing or inconsistent. Proceeding to
architecture design.

The one deviation from a naive reading of "preserve prior state" is that M14
does **not** extend `skyla/prime/`; it supersedes it with a new package. The
prior code is left in place, untouched, and its contaminated checkpoints remain
marked as such. Superseding is recorded here rather than done silently.

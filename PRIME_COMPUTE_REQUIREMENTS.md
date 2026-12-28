# PRIME Compute Requirements

**Milestone:** 6 · **Status: proposal only. Nothing has been purchased or provisioned, and nothing may be without explicit authorisation.**

---

## 1. Current environment, measured

| Resource | Value |
|---|---|
| CPU | 2 cores |
| RAM | 3,939 MB total, ~3,325 MB available |
| GPU | none |
| Disk | 21 GB total, 17 GB free |
| Python | 3.11.2, standard library only |
| Installed third-party | `fastapi`/`starlette` for the API layer only |
| Network | restricted; no package installation |

Measured, not inferred: `nproc` = 2, `free -m` = 3,939 MB, `df -h` = 17 GB free.

### What this environment has actually done

| Task | Result |
|---|---|
| Full test suite (1,421 tests) | 136 s |
| Data suite (382 tests) | 47 s |
| Quality/coverage report over 132 docs | 4 s |
| Domain corpus build + store, 3 areas | 20 s |
| Batching 59,390 windows | < 1 s |
| Smoke training, 30 steps, 1-layer model | ~40 s |
| Full M6 rehearsal, end to end | **52 s** |
| Milestone 5 rehearsal, 40 steps | recorded |

This is genuinely sufficient for everything in Milestone 6: metadata, processing,
deduplication, provenance, quality measurement, versioning and small bounded tests.
It is not sufficient for tokenisation at scale, model training beyond a toy, or
evaluation over a real benchmark.

---

## 2. What is being proposed, and why each item is needed

### 2.1 The problem the current hardware cannot solve

The corpus is 1.2 MB and the largest model that fits is one layer with a 16-wide
embedding. A 30-step run on that model reaches val_bpb 5.98 from a fresh
initialisation. **Nothing about model quality can be concluded from a run this size**,
and requirement 9 forbids drawing a conclusion anyway.

To evaluate a *data* change — "is corpus B better than corpus A" — you need enough
model capacity that the data is the binding constraint, and enough runs that seed
variance is smaller than the effect. Neither is available here. That is the gap.

### 2.2 Option A — CPU only (minimum viable)

| Item | Specification | Why |
|---|---|---|
| CPU | 16–32 cores | tokenisation and data loading are the actual bottleneck at this corpus size |
| RAM | 64 GB | hold a few GB corpus in memory, with room for the OS page cache |
| Storage | 500 GB NVMe | 100 GB corpus + versions + checkpoints + datasets |
| GPU | none | honest ceiling: small models only, days per run |
| Duration | 2–3 weeks of wall-clock for one comparison | |
| Cost | ~$150–300/month cloud, or a one-off ~$2,500 for a workstation | |

At this level one can train a ~10M-parameter model on a 100 MB corpus to a
reasonable loss, and run the 3-seed × 2-corpus matrix that a real comparison needs.
It cannot train anything a reasonable person would call a language model.

### 2.3 Option B — single GPU (recommended)

| Item | Specification | Why |
|---|---|---|
| GPU | 1 × 24 GB (RTX 4090 / A5000 class) | fits a ~125M-parameter model at this block size |
| CPU | 16 cores | dataloading must not starve the GPU |
| RAM | 128 GB | corpus + tokenised cache |
| Storage | 2 TB NVMe | full corpus, tokenised shards, checkpoints |
| Duration | 1–2 weeks for a 6-run comparison | |
| Cost | ~$400–800/month rented, or ~$4,000–6,000 purchased | |

This is the smallest configuration where a data-quality question can be answered
rather than merely asked: a ~125M-parameter model, a 1–2 GB corpus, and enough runs
for the interval to exclude zero.

### 2.4 Option C — multi-GPU (not recommended now)

4–8 × A100/H100 class. Justified only once a single-GPU study has shown an effect
worth scaling. Proposing it now would be proposing a large purchase to answer a
question that has not yet been shown to be answerable.

---

## 3. The study that would justify the hardware

The compute proposal is not "more machines". It is a specific experiment:

| Element | Specification |
|---|---|
| Corpora | A: current 86-document selection; B: A + phase-2 OpenStax mathematics/science |
| Model | identical architecture, identical parameter count, fresh init per run |
| Seeds | **≥ 5 per corpus** — the M4 experience showed a single seed produced a −0.0072 difference that did not replicate |
| Metric | val_bpb on the protected test partition, with a bootstrap interval |
| Decision rule | report `difference_of_means().excludes_zero`; **do not** declare a winner on a point estimate |
| Cost | 10 runs × ~12 h = ~5 GPU-days, ~$100–200 rented |

`skyla/data/rigor.py` implements the statistics: percentile bootstrap intervals,
difference of means with `excludes_zero`, and Cohen's d with the Hedges correction.
Verified: n=12 vs 21 gave Δ −0.129 [−0.181, −0.079], `excludes_zero True`, d −1.546.

This is why the interval is a function and not a spreadsheet: Milestone 4's
multi-seed study produced a difference smaller than the seed spread, and the correct
outcome was "not established".

---

## 4. Reproducibility infrastructure

Needed regardless of hardware choice:

1. **Pinned environment.** Current state is stdlib-only by necessity. A real
   environment needs a lockfile with hashes, and a container image digest recorded in
   every manifest (`manifest.code` already captures commit and dirty state).
2. **Deterministic data pipeline.** Already satisfied: all fingerprints are
   content-derived, no wall-clock enters an identity, `store()` refuses to overwrite.
3. **Tokenised shard cache.** Tokenisation at scale is the CPU bottleneck. Shards
   must be content-addressed by (corpus fingerprint, tokenizer fingerprint).
4. **Checkpoint discipline.** Every checkpoint carries its manifest id. A checkpoint
   without a manifest is not a result.
5. **Evaluation isolation.** The holdout registry and selection gate must run on the
   target machine, not be assumed. Verified here; must be re-verified there.

---

## 5. Cost summary

| Option | Up-front | Monthly | Capability |
|---|---|---|---|
| Current (2 CPU / 3.9 GB) | $0 | $0 | data governance, bounds tests, toy training |
| A: CPU only | ~$2,500 | ~$150–300 | ~10M params, 3-seed comparisons |
| B: single GPU | ~$4,000–6,000 | ~$400–800 | ~125M params, publishable data study |
| C: multi-GPU | $50,000+ | $5,000+ | not justified |

**Nothing has been purchased, provisioned or reserved.** Requirement 11 forbids it
without explicit authorisation, and the recommendation is Option B *after* the
expansion plan's Phase 0 approval — because buying compute for a corpus that has not
been approved is buying capacity for data that cannot be used.

---

## 6. What the current environment should keep doing

Data work is not a poor substitute for training; at this stage it is the higher-value
activity. The four empty taxonomy areas are a data problem. The 14 unreviewed
quarantine documents are a review problem. The unrotated credential is a security
problem. None of these is solved by a GPU, and all three are solved by work this
machine can already do.

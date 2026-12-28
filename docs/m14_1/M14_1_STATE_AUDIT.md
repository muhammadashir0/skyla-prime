# M14.1 — Phase 1 State Preservation Audit

**Run before any M14.1 modification.** Date: 2026-12-02
**Branch:** `arena/2a497c0e-skyla-prime`

---

## 1. Git state

| Check | Expected | Observed | Result |
|---|---|---|---|
| Local HEAD | `fe8c01b` | `fe8c01bc8d335b69bfd108dae1f31978488d6ce8` | PASS |
| Branch | `arena/2a497c0e-skyla-prime` | same | PASS |
| Working tree | clean | clean (no modified, no untracked) | PASS |

### The five unpublished commits

Confirmed present and in order, all descendants of M13's `0dad391`:

| # | SHA | Subject |
|---|---|---|
| 1 | `8ba2425` | M14: native model package — tokenizer, data pipeline, transformer, training |
| 2 | `e637cd2` | M14: training run, evaluation, registry record, final report |
| 3 | `ad36f06` | M14: correct doc drift found while verifying the report |
| 4 | `22434e2` | M14: correct a false claim about corpus availability in the recovery bundle |
| 5 | `fe8c01b` | M14: record the final publication status accurately |

`git log --oneline 0dad391..HEAD` returns exactly these five.

## 2. Recovery bundle (M14, to be preserved unchanged)

`/home/user/v140-m14-preserved/` — `sha256sum -c SHA256SUMS.txt` → **3/3 OK**

| Artifact | SHA-256 |
|---|---|
| `m14.bundle` | `c4b05700b01c747d4b0319b1ac84fe821fd9e38d24c0ebdeced7c8a89eb854dc` |
| `tree-fe8c01b.tar.gz` | `96631168cbf2995afe3c4b69d969f020d87206e71c7ce8983afc990fda5ffd8e` |
| `datasets-v7.tar.gz` | `f5193b7a600e5983871defb581799c36701c14cca525761ceb9c9298aa0c6aea` |

This bundle is **not modified** by M14.1. A separately identified corrected bundle
is created in §6 of the M14.1 work.

## 3. Fingerprints

| Artifact | Fingerprint |
|---|---|
| Corpus | `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` (451 docs / 10,336 chunks) |
| Split manifest | `b37a12d1e86b25553e66d44ecdcd455b07898e9dcb7d26b8af2a73a8d42ccff1` |
| Tokenizer `nvtok-v1` | `b1754fd1349a8e811ad08d5fd7125c4a48c12d3eb041a4eda3786d050ea51b87` |
| Checkpoint weights | `9a054db6e83d28926145f345303c72f6dfc938e85493e1f7ce972410b56f454e` |

Checkpoint integrity re-derived from the file, not read from metadata:

| Check | Result |
|---|---|
| `registry.hash_weights(params.json)` | `9a054db6…454e` |
| equals registry key | **yes** |
| equals `run.json.weights_sha256` | **yes** |
| registry status | `EVALUATED` (not `APPROVED`) |

## 4. Original M14 results preserved

`benchmarks/m14/eval.json` SHA-256 = `6b919a480a163d17d3aff6550484a542ff33b53ec14496c23f085c883622df10`

| Metric | Value |
|---|---|
| Val bits/byte | 4.815294 |
| Val bits/token | 7.407280 |
| Val loss (nats/token) | 5.134335 |
| Test bits/byte | 3.839934 |
| Test bits/token | 6.588160 |
| Test loss (nats/token) | 4.566565 |
| Test byte bigram bpb | 4.472731 |
| Test token bigram bpb | 3.714670 |
| Val byte bigram bpb | 5.7856 |
| Val token bigram bpb | 5.1337 |

**All 18 generation samples present and intact**: 6 prompts × 3 settings. Immutability
anchor — first sample's text hashes to `735bfc4939f0cb72…` and reads
`'l resure cl bocl bocl bococl bepts and cocl bocl bocl bocl b…'`. M14.1 will not
modify this file or these samples.

## 5. Knowledge engine and prior milestones

| Check | Result |
|---|---|
| Engine files vs `benchmarks/m12/frozen_baseline_manifest.json` | **0/7 drift** (chunk, corpus, admission, assemble, score, search, text all OK) |
| Recorded engine `git_head` | `37bd826dc08d6301c14b93a99cc13c7e3affab0f` |
| Default scorer | `bm25` (unchanged) |
| Live corpus vs frozen record | fingerprint identical, 451 docs / 10,336 chunks |
| M12/M13 benchmark labels | untouched (no diff since `0dad391`) |

## 6. Verdict

**PASS.** Every expected artifact is present, consistent, and hash-verified. No
state is missing.

Proceeding to Phase 2 (validation/test discrepancy investigation) with the M14
test set, model, and results frozen as read-only inputs.

**Standing constraints for all M14.1 work:**

* The original test split and its result are **not** modified or re-optimised against.
* The original 18 samples remain immutable.
* Prior milestones, the knowledge engine, and the M14 bundle are not altered.
* Any new evaluation gets its own source-level split and a fingerprint **before**
  the model is evaluated on it.

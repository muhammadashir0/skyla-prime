# PRIME KNOWLEDGE Feasibility

**What works, what it costs, what breaks at scale, and what cannot be built in
this environment.**

---

## 1. Verdict

| Question | Answer |
|---|---|
| Does retrieval work on real approved data? | **yes** — 451 docs, 10,336 chunks |
| Are citations verifiable to the byte? | **yes** — 100% re-verify |
| Is it reproducible? | **yes** — from a clean checkout, same fingerprints |
| Can it abstain? | **yes** — 3/3 correct, 1 documented false negative |
| Can it generate grounded answers? | **no** — no deployable checkpoint |
| Can it retrieve semantically? | **no** — no embeddings exist |
| Does it fit the hardware? | **yes** — 40.7 MB of 3.9 GB |
| Would it work at 100× corpus size? | **no, not without sharding** |

---

## 2. Measured costs

On 2 CPU / 3.9 GB / no GPU:

| Operation | Time | Memory |
|---|---|---|
| Load 4 datasets + build index | **8.0 s** | 40.7 MB index + 4.6 MB text |
| Single query (mean) | **76 ms** | — |
| Single query (p95) | 267 ms | — |
| Full evaluation (28 × 4 scorers) | 25 s | — |
| Full test suite | 175 s | — |

Per-query latency by domain: multilingual 8 ms, science 89 ms, mathematics
150 ms. The variation is candidate-set size, not domain complexity.

### Storage

| Component | Size |
|---|---|
| Source tarballs (not committed) | 21 MB |
| Dataset versions on disk | 12 MB |
| Index (in memory only, not persisted) | 40.7 MB |

The index is **not persisted**. An 8 s rebuild is cheaper than a cache with an
invalidation bug — a stale index serving a quarantined document is exactly the
failure the trust model exists to prevent.

---

## 3. What breaks at 100×

Extrapolating the measured 3,941 bytes/chunk:

| Corpus | Chunks | Index | Fits in 3.9 GB? |
|---|---|---|---|
| current | 10,336 | 40.7 MB | yes (1.0%) |
| 10× | 103,360 | ~407 MB | yes (10%) |
| **100×** | 1,033,600 | **~4.1 GB** | **no** |
| 1000× | 10.3M | ~41 GB | no |

At 100× the design must change: shard by domain, mmap the postings, or move to
SQLite FTS5. The inverted index here is a flat dict of `array('i')` — it has no
partial-load capability.

**The candidate-generation design does scale.** Candidates come from postings
unions, never a scan, so query cost is linear in *matching* chunks, not corpus
size. The memory ceiling is the constraint, not the time.

---

## 4. What cannot be built here

| Capability | Blocker | Lift condition |
|---|---|---|
| **Semantic retrieval** | no embedding model, no download, no training data | SKYLA-owned embeddings, evaluated |
| **Grounded generation** | 0 deployable checkpoints | a non-withdrawn checkpoint |
| **Cross-lingual retrieval** | no translation, no multilingual embeddings | one of the above |
| **Stemming** | would need a table or a dependency | a vetted stemmer |
| **General-knowledge retrieval** | 0 approved sources | M7's `PRIME_ACQUISITION_BLOCKERS.md` |
| **Programming retrieval** | M6 corpus is under taxonomy v1, not indexed here | rebuild or relabel |

### On semantic retrieval

Requirement 3 says: *"Design an embedding interface for future SKYLA-owned
embeddings, but do not pretend semantic vector retrieval exists until the
embeddings are actually developed and evaluated."*

**No `embed()` interface was written.** An abstract `Embedder` class with no
implementation is a stub that invites a caller to believe the capability is one
configuration flag away. It is not: there is no model, no training corpus for
one, and no way to evaluate whether a hypothetical embedding is better than BM25
on these queries.

What exists instead is the honest position: BM25 is the retrieval method, it is
measured, and its ceiling is stated. When embeddings exist, they slot in at
`score.py` as a fifth scorer alongside the four compared here — the evaluation
harness already accepts any scorer name in `SCORERS`, and adding a fifth entry
means adding one function and one row to the comparison table.

That is a smaller commitment than an interface, and it is true.

---

## 5. Interface feasibility for requirement 10

Requirement 10 asks to *"prepare the architecture for future PRIME interfaces"*
while forbidding *"a decorative dashboard without functioning retrieval
operations"*. No UI was built. What exists is the operation layer a UI would call:

| Interface feature | Backing operation | Status |
|---|---|---|
| Conversational knowledge search | `engine.ask()` | **works** (evidence mode) |
| Source inspection | `Citation.as_dict()` — full path, ranges, hashes | **works** |
| Referenced answers | `Response.render()` with `[n]` + source list | **works** (no prose) |
| Follow-up questions | `engine.ask()` is stateless; caller holds history | **works**, unexercised |
| Document exploration | `ic.chunks` + `chunk_by_ord()` | **works** |
| Knowledge collections | `domain:` / `source:` filters | **works** |
| Domain-specific search | `domain:` filter, 4 domains | **works** |

Every row is a callable function with tests behind it. No row is a placeholder.
A UI built on this would show real retrieval; one built on a mock would not,
which is why none was built.

---

## 6. Honest risk register

| Risk | Severity | Mitigation |
|---|---|---|
| Relevance labels are self-authored | **high** | published; provenance stated everywhere |
| 3 documents excluded but probably safe | low | exclusion is conservative; reported |
| Abstention is token-level, not semantic | **medium** | benchmark records the false negative |
| Title-derived queries inflate recall | medium | `title_overlap_rate` reported |
| Index is memory-only, no persistence | low | 8 s rebuild |
| Two retrieval systems in one package | medium | documented in ARCHITECTURE §4 |
| Credential still **NOT ROTATED** | **high** | unchanged, excluded material untouched |
| No stoplist for 27 languages | low | short documents; stated |

---

## 7. What the next milestone should do

In order of value:

1. **Train a deployable checkpoint.** Everything about grounded generation is
   blocked on this. 0 of 4 registered checkpoints are usable.
2. **Get a second annotator** to re-judge ~50 queries. Every number in
   `PRIME_RETRIEVAL_EVALUATION.md` is currently agreement with its author.
3. **Acquire general knowledge.** M7 recorded the blockers;
   `PRIME_ACQUISITION_BLOCKERS.md` §2 gives the unblock conditions.
4. **Persist the index** only once the quarantine registry is stable enough that
   invalidation is tractable.
5. **Merge `knowledge/store.py` and this package** into one retrieval surface.

What the next milestone should **not** do: add a vector store and claim semantic
retrieval without an evaluation that compares it to the BM25 numbers here.

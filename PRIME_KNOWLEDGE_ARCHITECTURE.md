# PRIME KNOWLEDGE — Architecture

**Milestone 8 · SKYLA's own retrieval and grounding engine**

Commit `c835a72`. 451 indexed documents (3 quarantined), 10,336 chunks,
40.7 MB index, 165 new tests.
Pure Python, stdlib only, no external model, no hosted service.

---

## 1. The claim this architecture makes, and the one it refuses

**Makes:** SKYLA can find passages in its own licensed corpora, say exactly
where each one came from, and present them with a verifiable citation. Every
step is reproducible from a clean checkout.

**Refuses:** SKYLA can *understand* what it found. There is no semantic
retrieval — no embedding model exists, none was downloaded, and bag-of-words
matching cannot answer a question phrased differently from the source. The
benchmark measures this honestly at **nDCG@5 0.672** and **recall@5 0.735** on
28 authored queries, which is mediocre and is reported as mediocre.

The objective was "SKYLA must be able to find, understand the provenance of, and
use its own knowledge before attempting to generate answers from it." This
milestone delivers **find** and **understand the provenance of**. "Use" is
delivered as verified evidence assembly. Generation is reported unavailable
because no deployable checkpoint exists.

---

## 2. Pipeline

```
datasets/*.jsonl  (immutable registry, M5–M7)
        │
        ▼
  corpus.load ──► trust gate ──► parse ──► chunk ──► index
        │            │            │         │         │
        │      licence,      spans with  citable   inverted
        │      quarantine,  exact offsets  units    postings
        │      verification
        ▼
    IndexedCorpus  (docs, chunks, postings, per-language metadata)
        │
        ▼
  query ──► parse ──► candidates ──► score ──► constraints ──► dedupe
                                        │
        ┌───────────────────────────────┘
        ▼
   evidence.assemble ──► verify citation ──► conflict detection
        │                                        │
        ▼                                        ▼
   context.assemble (bounded)            abstention when evidence
        │                                 cannot support an answer
        ▼
   generation.answer ──► validate ──► answer / degrade to evidence-only
```

Every arrow is a module boundary with its own tests. The pipeline can be entered
at any stage: `search()` without citations, `assemble()` without context,
`assemble_context()` without generation.

---

## 3. Modules

| Module | Responsibility | Lines |
|---|---|---|
| `text.py` | normalization, tokenization, script detection | 200 |
| `parse.py` | Markdown/Python/YAML → spans with exact offsets | 270 |
| `chunk.py` | spans → citable chunks | 210 |
| `metadata.py` | trust gate (licence, quarantine, verification) | 130 |
| `corpus.py` | registry → in-memory index, no second catalogue | 240 |
| `search.py` | query → ranked chunks, filters, dedup | 330 |
| `context.py` | bounded assembly, derived summaries segregated | 210 |
| `engine.py` | `ask()` / `search()` / `explain()` façade | 150 |
| `stopwords.py` | English stoplist, and why there is no stemmer | 60 |
| `retrieval/index.py` | postings, positions, statistics, memory accounting | 230 |
| `retrieval/score.py` | BM25, TF-IDF, exact, phrase | 190 |
| `retrieval/query.py` | query language | 110 |
| `evidence/citation.py` | verified citations | 160 |
| `evidence/assemble.py` | selection, conflicts, abstention | 330 |
| `generation/answer.py` | model interface, answer validation | 330 |
| `eval/benchmark.py` | isolated benchmark, metrics | 230 |
| `eval/harness.py` | scorer comparison, reporting | 280 |

---

## 4. Why this is independent of `skyla.knowledge.store`

A `skyla/knowledge/store.py` already existed: a SQLite FTS5 store serving
`skyla/api/app.py` and the research workflow. **It is untouched.**

This package was added *beside* it rather than replacing it. Replacing it would
have broken `app.py`, `workflows/operations.py` and three security tests for no
benefit — the existing store solves a different problem (user-uploaded documents,
tenant-isolated memory) with a different storage model.

Two retrieval systems in one package is a real cost and is stated rather than
hidden:

| | `store.py` (existing) | this package (new) |
|---|---|---|
| Storage | SQLite FTS5, persistent | in-memory inverted index |
| Scope | user uploads + memory | approved datasets |
| Provenance | source string, licence string | full citation with byte ranges |
| Quarantine | none | enforced at index and result time |
| Abstention | none | first-class outcome |

A future milestone should merge them. Doing so was out of scope here, and doing
it silently would have been worse than doing it later.

---

## 5. Trust model

Three gates, deliberately separate:

1. **Corpus admission** (`corpus.load`) — a document enters the index only if it
   is licensed, verified, and not quarantined. Protected benchmark documents are
   excluded outright.
2. **Result admission** (`assemble`) — every retrieved document is re-checked
   before it becomes evidence. Necessary because the quarantine registry can
   change after indexing, and an index can be loaded from a file built earlier.
3. **Citation verification** (`build_citation`) — the quoted text is re-read from
   the stored dataset and compared character for character, including the
   document's SHA-256. A mismatch raises; there is no best-effort citation.

Gate 1 alone would be enough if neither the corpus nor the registry ever
changed. Neither is true.

---

## 6. Resource envelope

Measured on 2 CPU / 3.9 GB, no GPU:

| Item | Cost |
|---|---|
| Index build | 8.0 s |
| Index memory | **40.7 MB** (3,941 B/chunk) |
| Chunk text | 4.6 MB |
| Query latency (mean) | **76 ms** |
| Query latency (p95) | 267 ms |
| Full evaluation (28 queries × 4 scorers) | 25 s |
| Test suite | 175 s |

The index is 1.0% of available RAM. At 100× the corpus (1M chunks) it would be
~4 GB and would need sharding — recorded in `PRIME_KNOWLEDGE_FEASIBILITY.md`,
not solved here.

---

## 7. Deliberate omissions

| Not built | Reason |
|---|---|
| Embedding / vector search | no model, no dependency, no way to evaluate honestly; interface defined, never claimed as working |
| Stemming | silent failure mode, `pref:` operator covers the real cases |
| Learned re-ranker | no relevance judgements except my own 37 |
| Persistence of the index | 8 s rebuild is cheaper than a cache-invalidation bug |
| Third-party reranking | forbidden by the milestone |
| Web UI | requirement 10 asks for architecture, not a decorative dashboard |

---

## 8. Failure modes this design accepts

* **Vocabulary mismatch.** "How do plants make food" will not find
  "photosynthesis". No synonym expansion exists. This is the dominant cause of
  the recall ceiling.
* **Title bias.** The benchmark's queries are drawn from source titles; 10.7% of
  them occur in the document they should retrieve. Reported as
  `title_overlap_rate`.
* **Abstention is token-level.** It detects *unknown words*, not unanswered
  *questions*. "Byzantine empire trade routes" is answered from biology passages
  because one unknown in four is below the threshold. Recorded in the benchmark
  as query `a02` with the correction, not fixed by narrowing the threshold.
* **Chunk sizes are uneven** (median 42 words, max 540) because chunks are whole
  structural spans. Uniform windows would rank better and cite worse.

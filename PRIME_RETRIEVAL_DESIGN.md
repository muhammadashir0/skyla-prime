# PRIME Retrieval Design

**What was compared, what won, what it cost, and where it fails.**

---

## 1. The four scorers

| Scorer | Formula | Purpose |
|---|---|---|
| `bm25` | `Σ idf(t)·tf·(k1+1)/(tf + k1(1−b+b·dl/avgdl))`, k1=1.2, b=0.75 | default |
| `tfidf` | cosine-normalized TF·IDF | classic baseline |
| `exact` | count of distinct query terms present | the floor |
| `phrase` | BM25 + 0.5 × adjacent-term hits | adjacency bonus |

All four share `_tf_table` and the same IDF, so the comparison isolates length
normalization, saturation and adjacency rather than conflating several changes.

### The IDF choice

`log(1 + (N − df + 0.5)/(df + 0.5))` rather than `log((N − df + 0.5)/(df + 0.5))`.

The classic form goes **negative** for a term in more than half the chunks, which
means a common term *penalises* a chunk for containing it. On a 454-document
corpus common terms are common, so the pathology is not hypothetical. A test
asserts `idf >= 0` for every term in the vocabulary.

---

## 2. Results

28 queries, 19 with graded relevance judgements, 37 judgements total.

| Scorer | R@1 | R@5 | MRR | nDCG@5 | Latency | Citation accuracy |
|---|---|---|---|---|---|---|
| **phrase** | **0.417** | **0.735** | **0.717** | **0.686** | 53 ms | 1.00 |
| bm25 | 0.394 | 0.735 | 0.695 | 0.672 | 76 ms | 1.00 |
| tfidf | 0.455 | 0.674 | 0.717 | 0.662 | 28 ms | 1.00 |
| exact | 0.288 | 0.667 | 0.600 | 0.556 | 26 ms | 1.00 |

**What this says, plainly:**

* **Phrase matching wins on nDCG@5**, as a phrase bonus should. Before the
  adjacency bug was fixed (§5.3) it scored *identically* to BM25, which is what
  an inert bonus looks like.
* **TF-IDF has the best recall@1 and is 3× faster**, but ranks second and third
  items worse. It is the right choice if latency mattered more than ordering.
* **The exact-match floor is clearly worst**, which is the sanity check that the
  weighted scorers are doing something.
* **Citation accuracy is 1.00 for every scorer** — every one of the citations
  these runs produced re-verifies against the stored bytes.
* **Absolute numbers are modest.** nDCG@5 0.686 means the top five are ordered
  reasonably but not well, and recall@5 0.735 means a quarter of the documents I
  judged relevant are not in the top five.

---

## 3. Parameter sensitivity — measured, not tuned

I ran a 3×3 grid over k1 ∈ {0.9, 1.2, 1.6} and b ∈ {0.5, 0.75, 0.9}:

| k1 \ b | 0.50 | 0.75 | 0.90 |
|---|---|---|---|
| 0.9 | **0.722** | 0.676 | 0.670 |
| 1.2 | **0.722** | 0.672 | 0.660 |
| 1.6 | 0.704 | 0.674 | 0.674 |

The grid's best point (k1=0.9–1.2, b=0.5) reaches nDCG@5 **0.722** versus the
default's **0.672**, a gain of **+0.05**.

**The defaults were kept.** Tuning on the benchmark and then reporting the tuned
score makes the number a property of the benchmark rather than of the method,
and with 19 graded queries the gap is well inside noise. Both numbers are
published. If a future milestone tunes parameters, it must report the tuned and
untuned values side by side, as this table does.

The finding that would matter: `b=0.5` beating `b=0.75` suggests length
normalization is doing too much work — consistent with chunk sizes ranging from
3 to 540 words. That is a chunking problem expressing itself as a scoring
parameter, and changing `b` would hide it.

---

## 4. Index structure and cost

### Postings

`term → array('i') of chunk ordinals`, plus per-chunk positions when enabled.

`array('i')` rather than a Python list: 4 bytes per ordinal versus 28. At 10,336
chunks and 65,852 terms this is the difference between a 40 MB index and a
200 MB one.

### The position-storage decision

Positions roughly double index size and are only needed for phrase matching.
Storing them naively — one `array` object per (term, chunk) pair — cost
**479,449 array objects at 64 bytes of header each to carry one 4-byte int**:
about 31 MB of pure object overhead.

Storing a **bare `int` when a term occurs once**, and an `array` only when it
occurs several times, cut the index from **68.3 MB to 40.7 MB** (−40%) with no
API change. `positions_of()` normalizes to a list so callers never see the
distinction.

| Mode | Memory | B/chunk |
|---|---|---|
| positions, naive | 68.3 MB | 6,634 |
| positions, singleton-optimized | **40.7 MB** | **3,941** |
| no positions | 19.8 MB | 1,920 |

Full index, measured by `memory_bytes()` which walks the actual structures rather
than estimating: 3.9 GB available, 40.7 MB used — **1.0%**.

### Candidate generation

Candidates come from the **union of postings lists**, never from a scan.
Complexity is linear in matching chunks, not corpus size.

Measured per query: 12 to 455 candidates depending on term commonness.

---

## 5. Bugs that shaped the design

Each was found by a test or a measurement, not by review. They are recorded
because the same mistake is easy to repeat.

### 5.1 Stopwords caused an 17× latency regression

A query containing "and" scored **15,498 candidates** — of which 6,953 were
chunks matching only "and". Mean latency was **1,017 ms**, worst case **4,916 ms**.

BM25 gives a stopword almost no weight, but IDF does not remove the posting
merge. An English stoplist took mean latency to **59 ms** and worst case to
**267 ms**, and slightly improved ranking by removing near-zero- score
contributions from tie-breaking.

There is no stoplist for the 27 non-English corpora. Stated, not glossed: their
function words are indexed normally.

### 5.2 Tokenizer contract mismatch broke every non-Latin language

`index.build()` tokenizes by script: whitespace words for Latin/Cyrillic, character
bigrams for Thai/Han/Japanese. `search()` used the raw whitespace-split query
terms.

```
query "こんにちは"  → candidate term "こんにちは" → 0 postings
index holds        → bigrams  "こん","んに","にち","ちは"
```

Result: a Japanese query against a corpus containing that exact sentence
returned *"no matching documents"*. It looked like a coverage gap and was a
contract violation.

Fix: `_index_terms()` is now the single place the contract is enforced, used by
both candidate generation and scoring. Tests assert that Japanese, Thai, Chinese,
Korean and Persian queries each retrieve their own language.

### 5.3 Phrase matching was completely inert

`phrase` computed adjacency as `(start + 1) in positions`. Positions are
**character offsets**, not term indices, so "natural selection" at offsets 0 and
8 never matched. `phrase_hits` was 0 for every real query, and `phrase` scored
identically to `bm25` — visible in the first evaluation table as two identical
rows.

Fix: tokenize the chunk and match the phrase's term list as a contiguous
sublist. Exact, and it still rejects "equi" inside "equilateral".

### 5.4 Prefix-only queries returned nothing

`pref:equilater` produced 12 candidates and **0 results**: the query had no free
terms, so `qterms` was empty and every candidate scored 0. Fixed by expanding the
prefix against the vocabulary (capped at 64 terms so a one-letter prefix cannot
turn into a corpus scan).

### 5.5 Deduplication compared chunks against a stale slot

`seen_docs.setdefault(doc_id, len(kept))` recorded the index of the *first* kept
chunk of a document. On the second chunk, the comparison ran against a chunk
from a different position. Fixed by tracking the last accepted shingle per
document explicitly.

---

## 6. Deduplication

Three mechanisms, each for a distinct problem:

| Mechanism | Detects | Threshold |
|---|---|---|
| Cross-document weighted Jaccard | same text under two ids | 0.85 |
| Same-document Jaccard | neighbouring chunks sharing a boundary | 0.5 |
| `max_per_doc = 2` | one chapter filling the result list | cap |

### Why weighted, not plain, Jaccard

TheAlgorithms modules wrap each function in identical doctest boilerplate:

```
>>> from math import isclose
>>> isclose(object_distance(30, 20), -60.0)
True
```

Two *different* functions in `physics/mirror_formulae.py` shared 37 of 82
shingles — plain Jaccard **0.291**, comfortably under any threshold, but the
boilerplate dominated the intersection. Weighting each shingle by `1/(1+df)`
turned it into **0.154**, because those shingles appear in hundreds of chunks.

This is IDF applied to duplicate detection instead of ranking.

### The result on a real corpus

`"natural selection"` suppressed **362** duplicate results. Those are the
textbook's repeated "Learning Objectives" / "Review Questions" templates across
44 chapters. Without suppression the top ten for any concept query would be ten
copies of the same template.

---

## 7. Query language

Deliberately small: six operators, each with a stated reason.

| Operator | Example | Why it exists |
|---|---|---|
| free terms | `equilateral triangle` | default |
| `"phrase"` | `"natural selection"` | exact adjacency |
| `pref:` | `pref:equilater` | inflection recovery without a stemmer |
| `field:value` | `domain:science lang:de` | metadata filtering |
| `,` in filters | `domain:science,mathematics` | OR within a field |
| `-term` | `-congruent` | exclusion |

Unknown fields (`ratio:2`) are treated as literal terms rather than raising: a
user typing a colon should get results, not an error.

---

## 8. What would improve retrieval most

| Change | Expected gain | Cost |
|---|---|---|
| Semantic embeddings | large — fixes vocabulary mismatch | needs a model; not permitted |
| Stemming | moderate | silent merge errors |
| Tune `b` | +0.05 nDCG@5 measured | hides a chunking problem |
| Query expansion from the corpus vocabulary | unknown | needs an evaluation to avoid fooling itself |
| Better relevance judgements | makes every number trustworthy | needs a human reviewer |

The last is the real bottleneck. Every figure in this document is measured
against **labels I wrote after reading the corpus**. A retrieval system evaluated
only by its author is measuring agreement with its author.

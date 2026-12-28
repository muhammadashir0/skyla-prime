# PRIME Combined Corpus Report — Milestone 7

**`skyla-knowledge-v7-497fabc5fd92` · 454 documents · 4,926,405 bytes · 4 licences · 4 sources**

---

## 1. Identity

| Field | Value |
|---|---|
| Version | `skyla-knowledge-v7-497fabc5fd92` |
| Fingerprint | `497fabc5fd92…` |
| Documents | 454 |
| Bytes | 4,926,405 |
| Sources | 4 |
| Licences | 4, none unverified |
| Split | `split-9878a49d6644` — train 328, val 55, test 71, protected 0 |
| Frozen check | **ok**, 5 versions re-read and re-hashed |

Reproduced from a clean checkout by one command (§7).

---

## 2. Constituents

Exact versions, fingerprints and counts:

| Version | Documents | Bytes | Split | Sources |
|---|---|---|---|---|
| `skyla-science-v7-91be3fbd0ed1` | 69 | 3,631,644 | 55/0/14 | 2 |
| `skyla-multilingual-v7-7728a31858c5` | 206 | 792,843 | 206/0/0 | 1 |
| `skyla-language-v7-6cc5f70696c7` | 20 | 224,610 | 20/0/0 | 1 |
| `skyla-mathematics-v7-c8b4ff0b5f5d` | 159 | 277,308 | 102/0/57 | 2 |

Each constituent records its own taxonomy id, labels and source manifest.
The combined dataset records the full mix manifest in `quality.mix`.

---

## 3. Mixing ratios — declared versus realised

| Constituent | Declared | Realised byte share | Documents |
|---|---|---|---|
| science | 0.25 | **0.7372** | 69 |
| multilingual | 0.25 | 0.1609 | 206 |
| mathematics | 0.25 | 0.0563 | 159 |
| language | 0.25 | 0.0456 | 20 |

**The declared mix is not achievable and the gap is published.** Four equal
weights over constituents ranging from 20 to 206 documents cannot produce equal
byte shares without discarding material.

Three options existed:

1. **Subsample** science down to 25% — destroys 52 biology chapters and makes the
   dataset differ from its constituents.
2. **Declare a mix that matches reality** (0.74/0.16/0.06/0.05) — honest, but
   implies the imbalance was intended.
3. **Declare an intended mix and report the realised one** — what was done.

The third is chosen because it distinguishes an intention from an outcome. A
consumer reading this manifest learns both that equal weighting was the goal and
that it was not met, which is more informative than either alternative.

**Why science dominates.** 55 biology chapters average 65,220 bytes. 159
mathematics documents average 1,744 bytes. Prose is 30× heavier per document than a
mathematics module. Any byte-weighted mix will be dominated by the textbook until the
other areas acquire comparable prose.

---

## 4. Duplication

### 4.1 Cross-domain (the requirement-7 check)

```
total documents: 454
unique content hashes: 454
collisions: 0
```

Every document is assigned to exactly one domain. This was checked by content
hash, not document id, because a copy would carry a different id.

The check exists because the natural failure is real: Euclid is mathematics *and*
classical prose; TheAlgorithms is code *and* physics. The resolution chosen is
single assignment with editorial reasoning recorded per source, not duplication.

### 4.2 Exact duplicates within the combined corpus

| Measure | Value |
|---|---|
| Unique texts | 454 |
| Duplicate groups | 0 |
| Redundant fraction | **0.0** |

### 4.3 Near-duplicates

| Measure | Value |
|---|---|
| Clusters | 453 |
| Multi-document clusters | **1** |
| Redundant documents | 1 |
| Redundant fraction | 0.0022 |

The single pair is `hindi/coversations.yml` and `hindi/greetings.yml` from the
dialogue source — 1,013 and 1,064 bytes, Jaccard above 0.8. The first filename
contains a typo (`coversations`) that exists upstream.

**It is left in place.** Deduplication that removes a document changes a frozen
constituent's content, and the near-duplicate is one pair in 454 documents. It is
reported so a consumer can decide, rather than silently resolved by this
pipeline.

---

## 5. Language and domain distribution

**Languages** (by document): English 216 (language area 20 + English dialogue
inside multilingual), then Italian 18, Korean 18, Ukrainian 18, Japanese 17,
Persian 17, Dutch 16, Chinese 15, Traditional Chinese 15, Portuguese 12,
Spanish 9, Turkish 6, Bengali 5, French 5, German 5, Swedish 5, Indonesian 4,
Hebrew 3, Hindi 3, Odia 3, Russian 3, Marathi 2, Tamil 2, Thai 1, Telugu 1,
Urdu 1, Yoruba 1, Hinglish 1.

**Domains** (recorded labels): mathematics 159, multilingual 206, science 69,
language 20.

Per-leaf detail is in `PRIME_DOMAIN_COVERAGE_V2.md`.

---

## 6. Relationship to prior corpora

| Dataset | Documents | Relationship |
|---|---|---|
| `skyla-corpus-dfa32f8b7cb6` (M5) | 132 | **unchanged**, separate |
| `skyla-combined-m6-9f4cf01a43e0` (M6) | 132 | **unchanged**, separate |
| `skyla-knowledge-v7-497fabc5fd92` (M7) | 454 | this milestone |

The M7 corpus does **not** include the M5/M6 first-party corpus. Combining them
would be a further step, and it would mix a licence position (first-party MIT)
with four acquired ones in a single version whose provenance spans five sources.

That combination is not performed here because requirement 7 of Milestone 6 asked
for source-disjoint training, and a five-source corpus with two partition-able
groups would not improve on the four-source one. The two corpora coexist and a
future milestone can combine them deliberately with a recorded mix.

---

## 7. Reproducibility

```bash
# from a clean checkout, with vendor/sources/*.tar.gz re-fetched at the pins
python -c "
from skyla.data import knowledge as K
r = K.acquire_all(); c = K.domain_corpora(r)
s = K.build_domain_versions(c)
print(K.combine_all(s)['version'])
"
# skyla-knowledge-v7-497fabc5fd92
```

Verified by building twice from separate extractions. The combined fingerprint
depends on document ids, content hashes, source ids, licence ids and the split —
none of which involve a timestamp, a file path outside the archive, or
dictionary iteration order.

`verify_frozen()` re-reads all five versions from disk and confirms each still
hashes to its recorded fingerprint:

```json
{"ok": true, "n_versions": 5, "changed": [], "missing": [], "unreadable": []}
```

---

## 8. Constraints and stated limitations

* **Three constituents cannot supply evaluation partitions.** Their split notes
  say so: a single-origin corpus cannot produce source-group-disjoint
  train/val/test, and the splitter refuses to fake one. Mathematics and science
  have two origins each and do supply partitions.
* **The combined split is source-disjoint at 4 groups**, reported by the splitter
  as a caution rather than a guarantee — 4 groups across 3 partitions is thin.
* **Benchmark separation is verified separately**: 0 documents registered in the
  protected set appear anywhere in this corpus, by id or by content hash.
* **The corpus is 4.93 MB.** That is small. It is 454 real documents in four
  previously-empty domains rather than a target volume, and no claim is made that
  it is sufficient to teach any of them.
* **Adding to any constituent requires a new version.** `store()` refuses to
  write to an existing directory, so this corpus cannot be mutated in place.

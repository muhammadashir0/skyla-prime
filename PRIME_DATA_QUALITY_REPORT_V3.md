# PRIME Data Quality Report v3

**`skyla-knowledge-v7-497fabc5fd92` · 454 documents · 4,926,405 bytes**
**Machine-readable:** `reports/data_governance/m7_quality_v3.json`

---

## 1. What this report does and does not measure

It measures automated, checkable properties of the acquired corpora: licence
clarity, provenance completeness, duplication, secret contamination, encoding,
length distribution, language inventory.

It does **not** measure whether the material is correct, useful or well-written.
**Human factual and technical review is NOT ASSESSED.** No qualified reviewer or
factual oracle exists in this environment, and the difference between "this is
licensed biology prose" and "this is correct biology" is the difference between
what this milestone did and what it did not.

Any quality number below should be read with that in mind.

---

## 2. The required checks

| Check | Result |
|---|---|
| Exact duplicate detection | 0 duplicate groups, 0.0 redundant fraction |
| Near-duplicate clustering | 1 multi-document cluster, 1 redundant document (0.22%) |
| Source-group separation | 4 groups; 4-group split reported as a caution |
| Secret scanning | 0 BLOCK, 5 REVIEW across 3 documents |
| Licence validation | 4/4 verified from artefact; 0 unverified documents |
| Document completeness | 100% fully attributed (origin, method, date, hash) |
| Encoding validation | strict UTF-8; 0 documents re-decoded |
| Language detection | by source layout, not by detector — 28 languages |
| Domain coverage analysis | 4 of 7 areas populated, 35 of 71 leaves empty |

---

## 3. Distribution

### 3.1 By licence

| Licence | Documents | Share |
|---|---|---|
| BSD-3-Clause | 226 | 49.8% |
| PD-US | 102 | 22.5% |
| MIT | 71 | 15.6% |
| CC BY 4.0 | 55 | 12.1% |
| **unverified** | **0** | **0.0%** |

### 3.2 Document length

| Bucket (words) | Documents |
|---|---|
| <50 | 10 |
| 50–199 | 114 |
| 200–599 | 209 |
| 600–1999 | 69 |
| ≥2000 | 52 |

46% of documents fall in the 200–599 word band, which is where a dialogue file or
a mid-sized algorithm module lands. The 52 documents over 2,000 words are the
biology chapters — they carry the byte weight and are the only long-form prose in
the corpus.

The 10 documents under 50 words are kept because they are the only material in
their language (Thai, Telugu, Urdu, Yoruba, Hinglish). A one-document language is
reported as one document, not excluded to make the distribution look tidier.

### 3.3 By source

| Source | Documents | Bytes |
|---|---|---|
| `src7-dialogue-corpus` | 237 | 1,021,946 |
| `src7-euclid-heath` | 102 | 151,109 |
| `src7-algorithms-python` | 71 | 170,711 |
| `src7-biology-textbook` | 55 | 3,587,132 |

Document count and byte count tell opposite stories — the textbook is 12% of
documents and 73% of bytes. Both are reported because either alone is
misleading.

---

## 4. Quarantine

| Measure | Value |
|---|---|
| BLOCK findings | **0** |
| REVIEW findings | 5 |
| Documents carrying them | 3 |
| Reviewed | **0** |
| Excluded from training | **3** |

| Document | Rule | Assessment on inspection |
|---|---|---|
| `maths/euclidean_distance.py` | `card_number_like` | false positive — long float |
| `maths/weddles_rule.py` | `card_number_like` | false positive — long float |
| `english/coding.yml` | `password` | false positive — dialogue mentions one |

All three are excluded from the training selection. That is the gate working:
a false positive that a human has not cleared is still uncleared, and a machine's
opinion that a string is harmless does not convert it into a review.

---

## 5. Duplication detail

| Measure | Value |
|---|---|
| Exact duplicate groups | 0 |
| Near-duplicate clusters | 453 clusters over 454 documents |
| Multi-document clusters | 1 |
| Redundant fraction | 0.0022 |

One Hindi dialogue pair (`coversations.yml` / `greetings.yml`) exceeds 0.8
Jaccard at 5-word shingling. Left in place — removing it would change a frozen
constituent, and one pair in 454 documents does not justify that.

Cross-domain duplication: **0 collisions** by content hash.

---

## 6. Encoding and text integrity

| Property | Result |
|---|---|
| Documents valid UTF-8 | 454/454 |
| Documents requiring re-decode | 0 |
| CRLF normalised | applied at extraction |
| Leading citation comments stripped | applied to Euclid only |
| Empty documents | 0 |
| Oversized documents rejected | 0 |

Invalid UTF-8 is refused at extraction, never re-decoded as latin-1. This matters
for the multilingual material specifically: a mis-decoded Japanese or Persian
document has a valid hash, valid length and no duplicate neighbours, so it would
pass every downstream check while being unusable.

---

## 7. Human review — NOT ASSESSED

```json
{"status": "NOT_ASSESSED",
 "reason": "no qualified reviewer or factual oracle is available in this
            environment; semantic correctness, pedagogical value and factual
            accuracy are therefore unmeasured",
 "n_reviews": 0}
```

Specific things that remain unmeasured:

* whether the biology chapters are factually correct;
* whether the Euclid transcription is faithful to Heath's 1908 text;
* whether the algorithm docstrings state their formulas correctly;
* whether the dialogue is idiomatic in each of 27 languages;
* whether any of it is pedagogically well-ordered.

There is no proxy for these. A perplexity measure would describe the model, not
the data; a length heuristic would describe formatting; a model's opinion of its
own training data is not evidence. The field reads `NOT_ASSESSED` and stays that
way until a reviewer exists.

---

## 8. Comparison with the first-party corpus

| Measure | M5 first-party (132 docs) | M7 acquired (454 docs) |
|---|---|---|
| Sources | 4 facets of 1 origin | 4 independent origins |
| Licences | MIT only | 4 |
| Domains | 3 of 7 | 4 of 7 |
| Language leaves | 1 | 28 |
| Long-form prose | none | 55 textbook chapters |
| Exact duplicates | 0 | 0 |
| REVIEW documents | 14 | 3 |
| Composite governance score | 0.9611 | **not computed** |

The M7 corpus has no composite score. The M5 score was a weighted geometric mean
over nine dimensions tuned for a homogeneous first-party repository; applying it
to four heterogeneous sources would produce a number whose weights were chosen
for different material. Reporting the individual measures is more informative
than reporting an aggregate that is not comparable across corpora.

---

## 9. Limitations

* **No content quality assessment.** See §7.
* **No composite score.** See §8.
* **Two of three partition-capable corpora only.** Language, multilingual and
  hence their constituents in the combined dataset have no val/test split.
* **Domain labels are editorial, not measured.** `SOURCE_LEAF` maps a source to a
  leaf by editorial decision. The keyword labeller disagrees with it substantially
  and both are published.
* **Near-duplicate detection is 5-word shingling at 0.8.** Short repetitive text
  does not register. A paraphrase longer than five words can evade it.
* **4.93 MB is small.** Quality measures on a small corpus are less stable than
  on a large one, and several distributions here (length, language) would look
  different at ten times the size.

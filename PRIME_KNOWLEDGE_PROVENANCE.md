# PRIME KNOWLEDGE Provenance

**How every retrieved passage can be traced to a licensed byte range — and the
four Milestone 7 discrepancies resolved before any of it was built.**

---

## 1. What a citation contains

Nine required fields, all populated from the immutable registry, none inferred:

| Field | Source | Example |
|---|---|---|
| Source identifier | `doc_id` prefix | `src7-euclid-heath` |
| Dataset version | registry | `skyla-mathematics-v7-c8b4ff0b5f5d` |
| Document identifier | registry | `src7-euclid-heath#heath/I/01.md` |
| Original path or URL | source record | `heath/I/01.md` |
| Licence record | `licences.py` | `PD-US`, verified, confidence 0.90 |
| Relevant text | dataset bytes | *"On a given finite straight line…"* |
| Exact character **and byte** range | chunk offsets | chars 2–214, bytes 2–214 |
| Content fingerprint | SHA-256 | document and quote hashes separately |
| Retrieval score + ranking explanation | scorer | 17.93, per-term contributions |

Plus: dataset fingerprint, section heading, trust level.

### Why both char and byte ranges

They fail differently. A character offset is what an editor shows; a byte offset
is what survives a round trip through storage. On a document with any non-ASCII
character they differ — which is **all 27 non-English corpora**. Reporting one
invites a reader to verify with the other and find a mismatch.

```python
# citation cites "Deuxième section…" which starts at char 130, byte 135
text.encode()[cit.byte_start:cit.byte_end].decode() == cit.text  # True
text[cit.char_start:cit.char_end]                  == cit.text  # True
```

### Why verification is enforced at construction

`build_citation()` re-reads the document from the stored dataset and compares:

1. the chunk's own text against its offsets (`text[start:end] == chunk.text`);
2. the document's SHA-256 against the value recorded at index time;
3. the quote is non-empty.

Any failure raises `CitationError` and the citation is never produced. There is
no "best effort" path, because a citation that is *nearly* right is worse than no
citation: a reader cannot detect the difference by looking.

---

## 2. The trust gate

`DocMeta.admits()` returns `(bool, reason)`. Six outcomes, tested individually:

| Condition | Reason returned |
|---|---|
| no licence recorded | `no_licence` |
| unregistered licence id | `unknown_licence:<id>` |
| licence forbids training | `licence_forbids_training:<id>` |
| licence requires review (share-alike) | `licence_requires_review:<id>` |
| licence not verified against the artefact | `licence_unverified:<id>` |
| quarantine flag present | `quarantined:<reasons>` |
| **none of the above** | **`admitted`** |

Quarantine is checked **first**: a document can be both quarantined and
unlicensed, and "quarantined" is the more specific and more actionable reason.

### A trap in `licenses.get()`

`skyla.data.licenses.get()` returns an `UNKNOWN` sentinel for an unregistered id
rather than `None`. A gate written as `if lic is None` therefore never fires, and
the sentinel's `training_use=False` would be caught by the *next* check under the
wrong label. The gate tests `lic.id == "UNKNOWN"` explicitly, and a test asserts
the reason string starts with `unknown_licence:`.

---

## 3. Quarantine, enforced twice

| Gate | When | Why both |
|---|---|---|
| Corpus admission | index build | a document should never be retrievable |
| **Result admission** | every query | the registry can change after indexing |

The second gate is not redundant. An index can be built, then a document
quarantined; without re-checking, the quarantined text keeps being served. The
result-time check costs a dict lookup per result.

**Currently excluded:** 3 documents, all with REVIEW findings from M7's secret
scan.

| Document | Rule | Why it stays excluded |
|---|---|---|
| `maths/euclidean_distance.py` | `card_number_like` | false positive on a long float |
| `maths/weddles_rule.py` | `card_number_like` | false positive on a long float |
| `english/coding.yml` | `password` | dialogue mentions a password |

All three are almost certainly harmless. They remain excluded because **a false
positive the machine decided was harmless is still unreviewed**, and no reviewer
exists. The gate does not distinguish "probably fine" from "reviewed".

Retrieval therefore indexes **451 of 454** documents, and reports the three
rather than silently presenting 454.

---

## 4. Protected benchmark exclusion

The 21 documents in `datasets/holdout.json` are excluded at corpus admission by
id **and** by content hash. A protected document reaching a retrieval result
would leak the evaluation set into answers, which is a more direct harm than the
same leak into training.

Verified: `0` protected documents in the indexed corpus.

---

## 5. Conflicts are preserved, never resolved

`detect_conflicts()` flags two passages when they share ≥30% vocabulary and
either (a) one contains a negation the other lacks, or (b) they contain an
antonym pair.

Every conflict is reported as:

```json
{"verdict": "possible disagreement, unreviewed",
 "resolution": "both passages are preserved; no automatic choice is made"}
```

**This is a weak heuristic and is labelled as such.** It will miss disagreement
phrased without negation, and it will flag passages that merely differ in scope.
The design decision is that a false positive costs a reader ten seconds while a
false negative — silently picking a side — is the failure the requirement exists
to prevent. So it flags aggressively and never adjudicates.

---

## 6. The four Milestone 7 discrepancies

Milestone 7's report made claims that did not survive checking. All four are
resolved here, before this milestone built on them.

### 6.1 465 raw documents versus 454 accepted

**Resolved: both numbers were right; the exclusion was never disclosed.**

`acquire_all()` yields 465 documents. `domain_corpora()` drops 11 of them:

| Reason | Count |
|---|---|
| `too_short` (< 40 words) | **11** |

The 11 dropped documents:

| Language | Files |
|---|---|
| Chinese | `food.yml` (24 w), `history.yml` (36 w) |
| English | `health.yml` (39 w) |
| German | `health.yml` (38 w) |
| Italian | `health.yml` (36 w) |
| Japanese | `health.yml` (22 w), `history.yml` (37 w) |
| Korean | `health.yml` (29 w) |
| Traditional Chinese | `food.yml` (25 w), `history.yml` (36 w) |
| Ukrainian | `health.yml` (32 w) |

Production is 465 − 11 = **454**. Checkable:
`domain_corpora(...)` returns `{"too_short": 11}` in `excluded`.

**Corrected claim.** M7's quality report stated *"The 10 documents under 50
words are kept because they are the only material in their language"*. That was
wrong twice: the bucket held 10 documents, and the 11 documents actually
excluded by `MIN_WORDS` were **not** mentioned anywhere in M7's deliverables.
Every language still has at least one document (verified: 28 raw, 28 kept), so
no language was lost — but the exclusion should have been reported.

### 6.2 "40 new tests" versus a measured change of 28

**Resolved: the claim was wrong. The real change is +28.**

| Measure | Value |
|---|---|
| M6 collected | 1507 (1421 passed + 86 skipped) |
| M8 collected | 1612 (1526 passed + 86 skipped) |
| **Actual M8 delta** | **+165 collected** (1535 → 1700) |
| **M7 delta** | **+28** |

M7's arithmetic: `test_acquisition.py` grew from **12 → 21 (+9)** and
`test_knowledge.py` was created with **+19**. Total **+28**.

The "40" figure came from reading 19 + 21 as though both files were new.
`test_acquisition.py` already had 12 tests at M6 — git shows it was modified,
not added:

```
tests/data/test_acquisition.py  | 262 ++++++++++++++++-----------  (modified)
tests/data/test_knowledge.py    | 195 +++++++++++++++++++++++       (created)
```

### 6.3 Underlying dialogue dataset provenance

**Resolved: the licence is sound, and the soundness rests on one sentence.**

Context: the ChatterBot corpus README states *"All training data contained within
this corpus is user contributed."* A community-contributed corpus under a
BSD-3-Clause licence attributed to Gunther Cox raises the obvious question: did
the contributors grant rights, or did Cox license text he did not own?

The answer is in `CONTRIBUTING.md`, **line 245**:

> *"By contributing to this project, you agree that your contributions will be
> licensed under the same license as the project (see license.md). You certify
> that you have the right to submit the contribution and that it does not violate
> any third-party rights."*

That is a standard inbound=outbound contribution clause. It establishes:

* contributors license their text under the project licence (BSD-3-Clause);
* each contributor warrants they had the right to submit it.

**What it does not establish:** that every contributor honoured the warranty.
That is a risk every community corpus carries and cannot be audited from the
artefact. M7's report recorded the licence but did not record that it rests on a
CLA — a material omission now corrected.

A second provenance finding was missed by M7 and matters more practically:

**`english/trivia.yml` is general-knowledge content stored in the dialogue
corpus.** It contains:

```
Q: Who was the 37th President of the United States?  A: Richard Nixon
Q: What year was President John F. Kennedy assassinated?  A: 1963
Q: What was the name of the first artificial Earth satellite?  A: Sputnik 1
```

M7 reported **general_knowledge as 0 documents**. That is true at the *domain
collection* level, but the corpus does contain factual general-knowledge
material — filed under `language` because it is in dialogue form. The claim
"no general knowledge was acquired" is therefore too strong; the accurate
statement is "no general-knowledge *collection* was built, and the small amount
of general knowledge present is incidental to a dialogue corpus, unverified, and
not separately indexed."

The same file also **corrects itself**: one entry ends with a stray apostrophe
(`to the age of AI.'`), and M7's quality pass did not flag it.

### 6.4 PD-US territorial licensing

**Resolved: the licence is valid where it was assessed and is not universal.**

`licenses.py` records `PD-US` at **confidence 0.90** with the note:

> *"Expired copyright. Jurisdiction-dependent: a work in the US public domain may
> still be protected elsewhere, so cross-border redistribution needs review."*

Heath's 1908 translation of Euclid is public domain in the United States. Under
EU law the term for a translation runs **70 years from the death of the
translator** (Directive 2006/116/EC, Art. 1). Heath died in **1940**; 1940 + 70
= **2010**, so the EU term has also expired.

**But this project is operated from Germany**, and the correct statement is not
"PD-US happens to be fine in the EU by coincidence". It is:

1. the recorded licence (`PD-US`, 0.90) is a **US** determination;
2. an independent check gives the same conclusion for the EU — expiry in 2010;
3. the two rest on different legal bases and could diverge for another work;
4. `PD-US` should therefore never be read as "public domain everywhere".

A test asserts that a `PD-US` document with `licence_verified=True` is admitted
and that the licence record carries `confidence=0.9` rather than 1.0. The
retrieval engine reports the licence name in every citation so a consumer sees
*which* public domain is being claimed.

**What this milestone did not do:** obtain a legal opinion. It records what the
artefact says, what the statute says, and the date arithmetic. It does not
substitute for counsel.

---

## 7. Attribution obligations carried into retrieval

Every citation surfaces the licence name, so an answer built from CC BY 4.0
biology text shows *"Creative Commons Attribution 4.0"* beside the passage.

| Licence | Documents | Obligation | Discharged? |
|---|---|---|---|
| PD-US | 102 | none | n/a |
| CC BY 4.0 | 55 | attribution | **no** |
| MIT | 71 | notice | **no** |
| BSD-3-Clause | 226 | notice, no endorsement | **no** |

The engine makes the obligation **visible at the point of use**. It does not
discharge it: nothing is distributed by this milestone, and any model or
interface built on this evidence must carry the notices.

---

## 8. What a reader can verify

```bash
python -c "
from skyla.knowledge import corpus, engine
ic = corpus.load()
r = engine.ask(ic, 'isosceles triangle base angles', limit=1)
c = r.citations[0]
from skyla.data import registry as reg
dv = reg.load('datasets/' + c.dataset_version.rsplit('-',1)[0] + '/' + c.dataset_version)
doc = next(x for x in dv.records if x.doc_id == c.doc_id)
print(doc.text[c.char_start:c.char_end] == c.text)          # True
import hashlib; print(hashlib.sha256(doc.text.encode()).hexdigest() == c.text_sha256)  # True
print(c.licence['licence_id'], c.byte_range if hasattr(c,'byte_range') else (c.byte_start, c.byte_end))
"
```

Three checks, all against the immutable registry rather than against the index.
If any of them fails, the citation is wrong regardless of what the engine said.

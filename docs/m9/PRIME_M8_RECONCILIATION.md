# Milestone 8 Reconciliation

**Exact reconciliation of the three discrepancies this milestone was asked to
resolve, each verified against the artefacts rather than against the previous
report.**

Baseline: HEAD `7a3feff`, clean tree, branch `arena/2a497c0e-skyla-prime`.
Committed separately from the Milestone 9 deliverables.

---

## 1. Document counts: 454 → 451

### 1.1 Verdict

**Intentional, and already documented in Milestone 8.** The three documents are
quarantined, not lost. There is no corpus inconsistency.

### 1.2 The three documents

Independently re-derived from `IndexedCorpus.stats["rejected_ids"]`:

| # | Document id | Secret-scan rule | Severity | Assessment |
|---|---|---|---|---|
| 1 | `src7-algorithms-python#maths/euclidean_distance.py` | `card_number_like` | REVIEW | false positive — a long float |
| 2 | `src7-algorithms-python#maths/weddles_rule.py` | `card_number_like` | REVIEW | false positive — a long float |
| 3 | `src7-dialogue-corpus#chatterbot_corpus/data/english/coding.yml` | `password` | REVIEW | false positive — dialogue mentions a password |

All three carry REVIEW findings, none carries a BLOCK finding. The exclusion
reason recorded by the loader is `unreviewed_quarantine`, which is accurate: the
findings are unreviewed, not confirmed.

### 1.3 Why the difference is intentional

The trust gate excludes a document when `_quarantine_for()` finds a REVIEW
finding with no clearing record in the review registry. No reviewer exists, so no
record exists, so the documents are excluded. This is the M7 quarantine decision
being *honoured* by M8, not a new exclusion.

The 454 figure is the **dataset** count. The 451 figure is the **indexed** count.
Both are correct and they measure different things:

| Quantity | Value | Where it comes from |
|---|---|---|
| Documents acquired (raw) | 465 | `acquire_all()` |
| Documents accepted into datasets | **454** | 465 − 11 dropped by `MIN_WORDS=40` |
| Documents admitted to the index | **451** | 454 − 3 quarantined |

### 1.4 Do the corpus manifests agree?

**Yes, exactly.** Verified from the immutable registry:

| Version | Documents | Bytes |
|---|---|---|
| `skyla-mathematics-v7-c8b4ff0b5f5d` | 159 | 277,308 |
| `skyla-science-v7-91be3fbd0ed1` | 69 | 3,631,644 |
| `skyla-language-v7-6cc5f70696c7` | 20 | 224,610 |
| `skyla-multilingual-v7-7728a31858c5` | 206 | 792,843 |
| **sum of constituents** | **454** | **4,926,405** |
| `skyla-knowledge-v7-497fabc5fd92` (combined) | **454** | **4,926,405** |

The combined manifest's own `quality.mix.constituents` records each constituent
with `n_documents`, `n_bytes` and `fingerprint`, and they sum to the combined
totals. No manifest reports 451; none reports a count inconsistent with its
constituents.

### 1.5 A documentation defect found during this reconciliation

`PRIME_KNOWLEDGE_ARCHITECTURE.md` line 5 reads:

> "Commit `c835a72`. 451 indexed documents (3 quarantined), 10,336 chunks, 40.7 MB index."

`c835a72` was the **code** commit, made *before* the README and the six
deliverables existed. The tree at `c835a72` contains 451 indexed documents in
the sense that the code was the same, but the sentence cites a commit for a
document that commit does not contain. Corrected in Milestone 9 to cite
`7a3feff`.

---

## 2. Retrieval metrics

### 2.1 Reproduction

Re-ran the committed harness against the committed benchmark,
`reports/data_governance/m8_retrieval_eval.json`, 28 queries, 19 graded, 37
judgements:

| Scorer | R@1 | R@5 | MRR | nDCG@5 | Reported in M8 | Match |
|---|---|---|---|---|---|---|
| **phrase** | 0.4167 | **0.7348** | **0.7174** | **0.6860** | 0.417 / 0.735 / 0.717 / 0.686 | **exact** |
| bm25 | 0.3939 | **0.7348** | 0.6947 | 0.6721 | 0.394 / 0.735 / 0.695 / 0.672 | **exact** |

All six requested figures reproduce to four decimal places.

### 2.2 Which scorer is the default?

**`bm25`.** Set in `search()` as `scorer: str = "bm25"`, and in `assemble()` as
`scorer: str = "bm25"`, and in `engine.ask()`. It is also the scorer used by the
trust gate, abstention and context assembly — those do not expose a scorer
choice.

Note a defect this exposes: `harness.run()` declares
`scorers=("bm25", "tfidf", "exact", "phrase")` and reports a
`best_scorer_by_ndcg@5`. That field names `phrase`, but **`phrase` is not the
default and nothing selects it automatically**. A reader could reasonably read
"best scorer: phrase" as "the system uses phrase". It does not. The field is
descriptive of the comparison, not of the deployed configuration. Milestone 9
records this explicitly in the benchmark document.

### 2.3 Which scorer's results does the clean-checkout evaluation reproduce?

**`bm25` only** — because the clean-checkout verification in Milestone 8 ran
`H.run(ic, scorers=('bm25',))`, a single-scorer call. It reproduced:

| Metric | Working tree (4 scorers) | Clean checkout (bm25 only) | Match |
|---|---|---|---|
| R@5 | 0.7348 | 0.7348 | **yes** |
| MRR | 0.6947 | 0.6947 | **yes** |
| nDCG@5 | 0.6721 | 0.6721 | **yes** |
| Citation accuracy | 1.000 | 1.000 | **yes** |
| Abstention | 0.9643 | 0.9643 | **yes** |
| Docs / chunks | 451 / 10,336 | 451 / 10,336 | **yes** |

The `phrase`, `tfidf` and `exact` figures were **not** independently reproduced
in a clean checkout during Milestone 8. They were only produced in the working
tree. This milestone re-runs all four in the working tree and records the
limitation: three of four scorers have never been verified from a clean checkout.

### 2.4 Pinned configuration

Everything needed to reproduce the figures above:

| Item | Value |
|---|---|
| Query set | `skyla/knowledge/eval/queries.json`, version `retrieval-bench-v1` |
| Queries / graded / judgements | 28 / 19 / 37 |
| Corpus | 4 domain versions, fingerprint `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` |
| Dataset fingerprint (combined) | `497fabc5fd923b5886e82490601284a38b8c5be3735accaa952e8bdc5ae6ecb4` |
| Scorers | bm25 (k1=1.2, b=0.75), tfidf, exact, phrase (bonus=0.5) |
| Dedupe threshold | weighted Jaccard 0.85, max 2 per document |
| Stopwords | English stoplist, `stopwords.ENGLISH` |
| Limit | 10 results per query |
| Abstention gate | unknown-term fraction ≥ 0.5 |
| Harness | `skyla/knowledge/eval/harness.py::run`, `K_VALUES=(1,3,5,10)` |
| Machine | 2 CPU, 3.9 GB, no GPU, Python 3.11.2 |

Latency is **not** pinned: it is wall-clock on a shared machine and varied
between 76 ms and 86 ms across runs. Content-derived metrics were stable.

---

## 3. Test counts: 1,614/86 versus 1,611/89

### 3.1 Verdict

**The earlier explanation was wrong.** Milestone 8 stated the difference was
"the documented checkpoint-weights gate, 3 tests". The real mechanism is
**four** tests, and three of them skip in the *clean* checkout for the opposite
reason to the one given.

### 3.2 The four tests

| Test | Condition | Working tree | Clean checkout |
|---|---|---|---|
| `test_v01_stays_contaminated_when_weights_are_absent` (`test_guardian.py:98`) | `if HAVE_WEIGHTS: skip(...)` | **SKIP** | **RUN** |
| `test_contaminated_checkpoint_can_still_be_inspected` (`test_guardian.py:103`) | `skipif(not HAVE_WEIGHTS)` | RUN | **SKIP** |
| `test_quarantine_does_not_modify_the_checkpoint` (`test_guardian.py:110`) | `skipif(not HAVE_WEIGHTS)` | RUN | **SKIP** |
| `test_a_modified_artifact_under_a_pinned_record_is_refused` (`test_guardian.py:122`) | `skipif(not HAVE_WEIGHTS)` | RUN | **SKIP** |

Plus one non-weight test that explains the fifth count:

| Test | Condition | Working tree | Clean checkout |
|---|---|---|---|
| `test_evaluation_loader_allows_inspection_of_the_contaminated_checkpoint` (`test_integration.py:277`) | `if file missing: skip` | RUN | **SKIP** |

That is **5 tests**, but the counts differ by only **3**. The arithmetic:

```
working tree : 1614 passed + 86 skipped = 1700 collected
clean        : 1611 passed + 89 skipped = 1700 collected
```

All 1,700 tests exist in both trees. Weight-related skips:

| Tree | Skips among the 5 weight tests | Net change in *skipped* |
|---|---|---|
| working tree | 1 (line 98) | — |
| clean | 4 (lines 103, 110, 122 + integration 277) | +3 |

The line-98 test *unskips* in the clean checkout, which is why five affected
tests move the skipped count by three.

### 3.3 Why the condition inverts

`skyla/prime/artifacts/checkpoint/params.json` (2.49 MB) exists in the working
tree but is **not version-controlled**, so `git archive` does not carry it and it
is absent in a clean checkout.

* With weights present, `HAVE_WEIGHTS` is true, so the three byte-level tests run
  and the audit-trail test skips (`weights present; covered by the byte-level
  tests`) — a deliberate "one of these two paths is redundant" skip.
* With weights absent, the three byte-level tests skip
  (`checkpoint weights not in this checkout`) and the audit-trail test runs,
  because the audit trail must not depend on possessing the artefact.

**The skip condition is not a coverage gap in either direction.** In each tree,
the property being tested is covered — by one path or the other. That is a
better design than three tests that simply vanish.

### 3.4 Not equated

The two figures are recorded as **different execution environments**, not as the
same suite:

| | Working tree | Clean checkout |
|---|---|---|
| Weights present | yes (2.49 MB, untracked) | **no** |
| Datasets present | yes (built M7) | no — rebuilt from pinned tarballs |
| Vendor tarballs | 4 present | 0 — re-fetched and hash-verified |
| Collected | 1,700 | 1,700 |

Milestone 8's phrase "the documented 3-test delta" was directionally right about
the magnitude and wrong about the mechanism. Corrected here.

---

## 4. Summary of corrections to Milestone 8's own claims

| Claim in M8 | Status | Correction |
|---|---|---|
| "the documented 3-test delta" | **wrong mechanism** | 5 tests affected, 4 skip / 1 unskips; net +3 skips |
| "three of four scorers verified" | **implicitly overstated** | clean checkout ran bm25 only |
| `best_scorer_by_ndcg@5: "phrase"` | **misleading** | bm25 is the default; phrase was only measured |
| ARCHITECTURE cites `c835a72` | **wrong commit** | deliverables landed at `7a3feff` |
| Document counts | **correct** | 454 dataset / 451 indexed, both intentional |

No frozen dataset identity was modified. No historical result was rewritten.

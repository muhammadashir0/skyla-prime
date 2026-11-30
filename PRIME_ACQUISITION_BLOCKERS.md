# PRIME Acquisition Blockers

**What could not be acquired, why, and what would unblock it.**
Milestone 7 acquired four sources and refused or was blocked from nine others.

This document exists because "we tried and it didn't work" is not evidence. Each
entry records the exact blocker and the exact condition under which it lifts.

---

## 1. Summary

| Source | Domain it would fill | Blocker type | Status |
|---|---|---|---|
| General-knowledge corpus | general_knowledge (all 6 leaves) | **no reachable licensed source** | **BLOCKED** |
| MATH (Hendrycks) | mathematics | **evaluation benchmark** | REFUSED |
| GSM8K | mathematics | **evaluation benchmark** | REFUSED |
| OpenBookQA, AI2-ARC | science | **evaluation benchmark** | REFUSED |
| DeepMind `mathematics_dataset` | mathematics | **dependency unavailable** | BLOCKED |
| Wikipedia dumps | general_knowledge | share-alike + size | REFUSED |
| `wikipedia-top-corpus` | general_knowledge | **licence mislabel** | REFUSED |
| OpenStax | mathematics, science | manual per-title only | DEFERRED |
| Project Gutenberg | general_knowledge, language | **no reachable mirror** | BLOCKED |

---

## 2. General knowledge — the unmet requirement

**This is the one area where the milestone did not meet its goal.**

### 2.1 What was tried

| Route | Outcome |
|---|---|
| Project Gutenberg (gutenberg.org) | host unreachable — HTTP 000 |
| Wikimedia dumps (dumps.wikimedia.org) | host unreachable |
| GitHub search: "public domain books corpus" | only small personal repos with no clear provenance |
| GitHub search: "wikipedia plain text corpus" | mirrors claiming CC0 or with no licence |
| `standardebooks/*` | no text corpus, tools only (NOASSERTION) |
| `EbookFoundation/free-programming-books` | CC BY 4.0 but it is a *link list*, not text |
| `docxology` sibling textbooks | `physics_textbook`, `chemistry_textbook`, `general_knowledge_textbook` do not exist |
| OpenStax `openstax-cms` | AGPL-3.0 code, not the textbook text |

### 2.2 Root cause

Two independent constraints intersect:

1. **Network.** Only `codeload.github.com`, `api.github.com`, `github.com` and
   `files.pythonhosted.org` are reachable. Every major public-domain text
   repository — Gutenberg, Wikisource, Internet Archive, Wikimedia dumps — is
   outside that set.
2. **GitHub is not a text archive.** Repositories that mirror public-domain books
   are small, personal, and rarely state provenance. The two large ones found
   either claim a licence they cannot grant (CC0 over Wikipedia text) or are link
   lists.

General knowledge needs *breadth* — history, geography, economics, institutions,
culture, everyday facts — and breadth comes from encyclopedic or reference
sources. Those are exactly the sources that are unreachable or share-alike.

### 2.3 What would unblock it

| Condition | Owner | Effect |
|---|---|---|
| Allowlist `gutenberg.org` or `dumps.wikimedia.org` | environment | Project Gutenberg alone would fill history, geography and parts of culture |
| A user-provided archive of public-domain text | operator | `ingest.read_archive()` already accepts it |
| A legal determination on CC BY-SA over weights | counsel | Wikipedia becomes usable and fills all six leaves |
| Identify a CC BY / PD reference work mirrored on GitHub | research | untried at scale |

**The `ingest.read_archive()` path is already built and tested.** If an operator
places a public-domain archive in `vendor/sources/`, acquisition needs only a new
`Acquired` entry and an extraction policy — no new machinery.

---

## 3. Refused: evaluation benchmarks

MATH, GSM8K, OpenBookQA and AI2-ARC are all MIT or Apache-2.0 licensed and would
have been easy acquisitions. All four are **standard evaluation benchmarks**.

Taking any of them would mean:

* every future mathematics or science evaluation on this model is contaminated;
* the contamination would be invisible in training metrics;
* the loss would be silent and permanent.

The licence permitted use; the *governance* refused it. These are the clearest
cases in the milestone of "legally usable" and "permissible here" being different
questions.

**This refusal is not a blocker.** It is a correct outcome, recorded so that
nobody later concludes the corpus lacks mathematics because nobody thought of
MATH.

---

## 4. Blocked: DeepMind `mathematics_dataset`

The most valuable mathematics source considered, and the most frustrating.

**What it is.** Google DeepMind's generator for school-level mathematics
question/answer pairs — arithmetic, algebra, polynomials, calculus, probability,
linear systems, measurement, comparison. Apache-2.0, 61 KB of code. Its purpose
is to generate arbitrarily large, perfectly labelled mathematical reasoning data.

**Why it is blocked.** It requires `numpy`, `sympy`, `absl-py` and `six`. None is
installed, and `pip install` cannot reach pypi.org:

```
$ curl -s -o /dev/null -w "%{http_code}" https://pypi.org/
000
$ pip3 install numpy
<timeout, no output>
```

The environment is stdlib-only by policy, and there is no wheel cache.

**Why it is not replaced by hand-written generators.** A hand-written generator
would produce arithmetic with a known answer key, which is a weaker thing: it
would carry my assumptions about what mathematical reasoning looks like rather
than a published, peer-reviewed task set. Manufacturing a substitute and calling
it "mathematics data" would be exactly the manufactured evidence the milestone
forbids.

**What would unblock it.**

| Condition | Effect |
|---|---|
| Allowlist `pypi.org` + `files.pythonhosted.org` for `numpy` and `sympy` | generator runs locally, unlimited clean mathematics |
| A pre-built wheel bundle in `vendor/` | same |
| Pre-generated samples committed as text | usable but large |

This is the single highest-value unblock in the list: it would fill all eight
mathematics leaves with verified question/answer pairs at essentially zero
licence risk.

---

## 5. Refused: Wikipedia and its mirrors

### 5.1 Direct dumps

CC BY-SA 4.0. Share-alike over trained weights is legally unsettled. Milestone 6
recorded this at `requires_review=True` and no legal determination has since been
obtained. The English dump is also >20 GB, which exceeds the 17 GB free disk.

### 5.2 `TheMcSebi/wikipedia-top-corpus` — a licence mislabel

A 454 MB repository of "most of the top 50,000 Wikipedia pages", declared
**CC0-1.0**.

Wikipedia text is CC BY-SA 4.0. A redistributor cannot relicense it by
declaration. The CC0 field is not a grant.

This is the most instructive refusal in the milestone: a registry lookup that
found "CC0" would have approved the source, and the resulting dataset would have
carried a licence claim that is simply false. Milestone 6's rule that a licence
must be established from the *content's* provenance, not only from a declared
field, is what caught it.

---

## 6. Deferred: OpenStax

CC BY 4.0, and the only identified source that addresses mathematics *and*
science at textbook quality.

**Blocker.** No bulk endpoint. Titles download individually through a web UI,
each with per-title bundled figures under separate licences. Acquiring 40 MB
would need forty manual downloads and forty licence checks.

**What would unblock it.** A user-provided archive, or a bulk endpoint. Given the
existing `read_archive()` path, an operator download is the cheapest route to
textbook-grade mathematics.

---

## 7. Blockers that are not about sourcing

| Blocker | Impact | Lift condition |
|---|---|---|
| Credential **NOT ROTATED** | affected material stays excluded | owning administrator rotates and confirms |
| No qualified reviewer | human review is NOT ASSESSED; 3 documents excluded | a named reviewer evaluates the material |
| 2 CPU / 3.9 GB / no GPU | no substantial training possible | see `PRIME_COMPUTE_REQUIREMENTS.md` |
| pypi unreachable | no numpy/sympy → no DeepMind generator | allowlist |

---

## 8. What this milestone did not attempt

* **No scraping.** Even where a site's terms might permit it, no scraper was
  written. Access controls were not tested.
* **No purchase.** Nothing was bought or priced with a vendor.
* **No access-control circumvention.** No paywall, no login, no rate-limit
  evasion.
* **No substitution.** Where a source was blocked, no hand-made equivalent was
  presented in its place. The domains stay empty.

---

## 9. Honest assessment

Three of four target domains were populated. The fourth — general knowledge —
was not, and the reason is a genuine environmental constraint rather than a
shortfall of effort.

The corpus is **454 documents and 4.93 MB**. That is a real acquisition and it
is far from a knowledge base. It is roughly 0.5% of what a modest instruction
tuning set contains. It is enough to prove the pipeline works on outside
material, to give the model its first real prose, and to make the next
milestone's acquisition a matter of unblocking rather than building.

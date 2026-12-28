# PRIME Data Source Manifest — Milestone 7

**Four acquired sources · 465 documents · 4.93 MB · every licence read from the artefact**
Machine-readable: `skyla.data.acquired_sources.manifest()`

---

## 1. The manifest

| Field | `src7-euclid-heath` | `src7-biology-textbook` | `src7-algorithms-python` | `src7-dialogue-corpus` |
|---|---|---|---|---|
| Repository | `dodecaplex-co/stoicheia` | `docxology/biology_textbook` | `TheAlgorithms/Python` | `gunthercox/chatterbot-corpus` |
| Commit | `9bfc72d8386a77a…` | `9e3e4678de0f7d…` | `30507bbe413970…` | `eec45b284424c9…` |
| Tarball sha256 | `307becf5327ffe…` | `38322da39cc98c…` | `034f7f7cbcef84…` | `9f7f167d3569e8…` |
| Licence | **PD-US** | **CC BY 4.0** | **MIT** | **BSD-3-Clause** |
| Licence file | `LICENSE-PROSE.md` | `LICENSE-CONTENT` | `LICENSE.md` | `license.md` |
| Licence sha256 | `b95674db15c0…` | `9e5f1b3c610b…` | `4395a1dc4bda…` | `a3ef744f9a7d…` |
| Collected | 2026-11-21 | 2026-11-21 | 2026-11-21 | 2026-11-21 |
| Method | pinned tarball via codeload | same | same | same |
| Documents | 102 | 55 | 71 | 237 |
| Bytes | 151,109 | 3,587,132 | 170,711 | 1,021,946 |
| Primary domain | mathematics | science | mathematics / science | language |
| Attribution | required: none (PD) | **required** | required (notice) | required (notice) |

Full hashes are in `skyla/data/acquired_sources.py`; the tarball hashes are also
in `vendor/sources/SHA256SUMS.txt`.

---

## 2. Source 1 — Euclid's Elements, Heath translation (1908)

**What it is.** T. L. Heath's English translation of Euclid's *Elements*, 102
propositions across Books I–III. Each document contains the enunciation, the
construction, the proof and the conclusion, with bracketed references to
postulates, definitions and common notions.

**Licence — PD-US.** The repository's `LICENSE-PROSE.md` states:

> Euclid's text in `heath/` is T. L. Heath's 1908 translation, which is in the
> public domain; it carries no license from us at all.

The licence file is present in the archive and contains the phrase
"public domain"; `verify_licence_file()` confirms this on every run.

**Extraction policy.** Include `^heath/.*\.md$` only. Strip the leading HTML
citation comment. Excluded: 1,378 files — the repository's CC BY 4.0 commentary,
Apache-2.0 Lean proofs, figures and tooling.

**Why the scope is narrow.** The repository offers three licences over three
kinds of content. Taking only `heath/` makes the licence claim exact. Widening
it would require per-subtree attribution accounting for no gain in mathematics.

**Restrictions recorded.** Public-domain status is asserted for the 1908 Heath
translation; it is a US determination and is recorded at 0.90 confidence, not
1.0. Milestone 6's rule that "public domain is a jurisdictional fact" applies.

**Quality note.** 102 propositions, mean 1,481 bytes. A 1908 scholarly
translation with Heath's editorial apparatus intact. It is genuine mathematical
reasoning — a proof chain, not an answer — which is the scarcest thing the
corpus lacked.

---

## 3. Source 2 — Introduction to Biology: A Generative Approach

**What it is.** An open introductory biology manuscript, 44 chapters across units
0–X: chemistry of life, cell biology, genetics, evolution, physiology, ecology.
Each chapter carries learning objectives, a study blueprint, an opening vignette
and worked quantitative examples.

**Licence — CC BY 4.0.** `LICENSE-CONTENT` is the full Creative Commons
Attribution 4.0 text. The README states the split explicitly: code Apache-2.0,
text CC BY 4.0.

**Extraction policy.** Include `^docs/manuscript/unit_[^/]+/[a-z_]+\.md$`.
Excluded: `AGENTS.md` (authoring instructions) and `README.md` (navigation
indexes) by path; 586 files outside the manuscript by include set. The lab
packets, question banks and appendices are excluded because they are outline
material — exercise prompts, not the knowledge the corpus is acquiring.

**Restrictions recorded.** Attribution to the textbook is required on
redistribution. The source itself states that "synthetic output is not empirical
validation" and that citation metadata is not full-text source verification;
that caveat is inherited and recorded.

**Quality note.** 55 documents, 3.59 MB — 73% of the combined corpus by bytes.
This is the only prose source in the acquisition and the reason science coverage
is real rather than nominal. It is also the source with the clearest editorial
quality: 44 chapters of structured pedagogy with stated learning objectives.

---

## 4. Source 3 — TheAlgorithms/Python (mathematics and physics)

**What it is.** Educational implementations of mathematical and physical
algorithms with explanatory docstrings and doctests. 1608 Python files in the
repository; 258 in the two trees used.

**Licence — MIT.** `LICENSE.md`, copyright 2016-2022 TheAlgorithms and
contributors.

**The finding.** 135 of 211 `maths/` files and 33 of 47 `physics/` files cite
Wikipedia in their docstring. Wikipedia prose is CC BY-SA; MIT over the
repository root does not relicense it. **130 files were excluded by a content
rule** and the exclusion is counted in the acquisition result:

```
excluded: {derived_from_wikipedia_cc_by_sa: 130,
           is_a_test_file: 3, no_content: 2, not_in_include_set: 1531}
```

This is Milestone 6's "an MIT repository licence does not cover bundled
unrelated files" check, applied to a real source and finding 130 violations.

**Restrictions recorded.** Doctests are executable examples, not independently
verified mathematical claims. The files are educational code, not a textbook:
they give a formula and an example, not a derivation.

**Quality note.** 71 documents, 170,711 bytes. Deliberately the smallest
component: these are short modules averaging 2,404 bytes. They are useful as
worked examples with doctests and weak as mathematical exposition.

---

## 5. Source 4 — ChatterBot multilingual dialogue corpus

**What it is.** Short conversational exchanges in 28 languages, grouped by
category (greetings, food, health, history, ai, computers, …). 7,644
conversation pairs in total.

**Licence — BSD-3-Clause.** `license.md`, copyright 2017 Gunther Cox. Requires
notice retention and forbids using the author's name to endorse derived
products.

**Extraction policy.** One document per (language, category) `.yml` file. Pairs
are rendered as `A: …` / `B: …` blocks so the model sees turn structure rather
than undifferentiated text. Language is taken from the source's own directory
layout, **not detected** — a per-language claim has to rest on the source, not on
a guess.

**Restrictions recorded.** These are conversational fragments of one to four
turns, not prose. They demonstrate that dialogue structure exists in a language;
they do not demonstrate fluency, and no such claim is made. Several languages
have exactly one document.

**Quality note.** 237 documents, 1,021,946 bytes across 28 languages. This is
the entire basis of the multilingual area. Per-language counts range from 18
(Italian, Korean, Ukrainian) to 1 (Thai, Urdu, Yoruba, Hinglish) and are
reported separately.

---

## 6. Reproduction

```bash
# 1. re-fetch each pinned commit (only codeload.github.com is reachable here)
curl -sL "https://codeload.github.com/dodecaplex-co/stoicheia/tar.gz/9bfc72d8386a77a01039ef254ece0b51136ec24d" \
  -o vendor/sources/stoicheia.tar.gz
# ... one per source, commits in skyla/data/acquired_sources.py

# 2. verify against the recorded hashes
cd vendor/sources && sha256sum -c SHA256SUMS.txt

# 3. rebuild every corpus from the pins
python -c "from skyla.data import knowledge as K; \
           r=K.acquire_all(); c=K.domain_corpora(r); \
           s=K.build_domain_versions(c); print(K.combine_all(s)['version'])"
# skyla-knowledge-v7-497fabc5fd92
```

`acquire_all()` refuses to proceed if an archive is missing, if its hash differs
from the recorded one, or if its licence file no longer contains the terms that
were adjudicated. There is no path that re-downloads implicitly.

---

## 7. What this manifest does not claim

* **Not a survey.** Four sources out of a large space. They were chosen because
  their licence position could be established from a primary document, not
  because they are the best available in the world.
* **Not verified content.** No reviewer has read this material. Licences were
  verified; facts were not.
* **Not exhaustive per source.** Each extraction policy takes a subtree. The
  parts left behind may be excellent; they were outside the scope that was
  adjudicated.
* **Attribution obligations are recorded, not yet satisfied in a distribution.**
  CC BY 4.0 and BSD-3-Clause both require notices wherever this corpus is
  redistributed. That obligation travels with any model trained on it and has
  not been discharged by this milestone.

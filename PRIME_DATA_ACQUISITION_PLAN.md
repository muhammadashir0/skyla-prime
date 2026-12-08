# Acquisition research plan

Requirement 5. Seven categories, eight candidates, **zero collected**.

This plan is data, not prose: `skyla/data/acquisition.py` holds it, and
`acquisition.audit_plan()` checks every candidate against the licence registry.
A candidate that claims rights its licence does not grant fails the audit, so the
plan cannot be quietly promoted by editing a document.

Regenerate with:

```bash
python - <<'PY'
import json
from skyla.data import acquisition
print(json.dumps({"audit": acquisition.audit_plan(),
                  "candidates": acquisition.to_dicts()}, indent=2))
PY
```

Current audit: `ok: true`, `categories_missing: []`, `n_collected: 0`.

---

## 1. Ground rules

These come from the milestone and are enforced where possible:

| Rule | Enforcement |
|---|---|
| downloadable ≠ trainable | a candidate without a registered licence fails `problems()` |
| no private user data | `private_user_data` is a prohibited category; registration raises |
| no paid acquisition without authorisation | nothing in the plan has a purchase path; a restriction mentioning paid access is asserted present for ISO |
| no huge downloads | every candidate carries a `volume_estimate`; the environment is 2 CPUs / 3 GB |
| no unverified workarounds | nothing was installed; the subsystem is stdlib only |

---

## 2. The seven categories

### 2.1 Documentation

**`cand-docs-python`** — Python standard library documentation
Origin `https://docs.python.org/3/` (PSF). Licence **CC-BY-4.0**: training,
commercial, redistribution and modification permitted with attribution.
Attribution required per page. Restriction: "Python" and the logo are PSF
trademarks; some pages embed third-party examples that need per-page checks.
Estimated ~15 MB of prose — the only candidate that fits the environment without
selective extraction. **Status: proposed, not collected.**

**`cand-docs-mdn`** — MDN Web Docs (selected areas)
Origin `https://github.com/mdn/content`. Licence **CC-BY-SA-4.0**: research
training only, flagged for review. Share-alike propagates to derived text, and
its reach over trained weights is unsettled. Over 100 MB, so it would need
selective extraction. **Status: proposed.**

### 2.2 Source code

**`cand-code-python-stdlib`** — CPython `Lib/`
Origin `https://github.com/python/cpython`. Licence **PSF-2.0**, now registered
(`lic-7bc2c7f46e6d`). Training, commercial, redistribution and modification
permitted with the PSF notice retained. Confidence 0.95, not 1.0: a few bundled
files carry third-party notices that must be checked per file. ~10 MB.
**Status: proposed.**

This candidate is the clearest illustration of why the plan is audited. Before
this milestone `PSF-2.0` was not in the registry, so the candidate failed
`problems()` with *"licence PSF-2.0 is not in the registry"*. The correct
response was to register the licence with its rights audited — not to add an
exception. The audit forced that.

### 2.3 Synthetic

**`cand-synth-generated`** — documents generated from the licence registry
Origin: in-repository, no external origin. Licence **SKYLA-SYNTHETIC**.
Restrictions: reproducible from a committed seed; must not be presented as
natural text. The only category scalable without acquisition risk — and of low
value for measuring language ability. **Status: proposed.**

### 2.4 Public-domain text

**`cand-pd-gutenberg`** — Project Gutenberg, US public-domain subset
Origin `https://www.gutenberg.org/`. Licence **PD-US**, confidence 0.90 — not
1.0, because a US determination does not travel and the Gutenberg trademark
header must be stripped (the header itself is licensed, the text is not).
Acceptable at the default 0.8 threshold; refused above 0.9. **Status: proposed.**

### 2.5 Standards and specifications

**`cand-spec-ietf`** — IETF RFCs
Origin `https://www.rfc-editor.org/`. Licence **CC-BY-4.0** with the IETF Trust
notice retained. Restriction: some older RFCs predate the current trust licence
and carry different terms; the per-document boilerplate must be checked. ~100 MB
of text, small by corpus standards and unusually high in information density.
**Status: proposed.**

### 2.6 Reference data

**`cand-ref-iso-codes`** — ISO 3166 / 639 code lists as openly republished
Origin `https://github.com/datasets/country-codes`. Licence **PD-US** for the
compilation. Restriction, and the reason this entry exists: **the ISO standards
themselves are paid documents**. Only the openly republished lists are usable.
No purchase is authorised, so the underlying standard is excluded by
construction. Under 1 MB. **Status: proposed.**

### 2.7 Evaluation only

**`cand-eval-heldout-synth`** — a synthetic held-out evaluation set
Origin: generated in-repository from a committed seed. Licence
**SKYLA-ORIGINAL**. Restrictions: registered in the holdout registry; may never
enter training, enforced by document id *and* content hash.

The weakness is stated where it belongs, in the plan: a synthetic benchmark
measures whether the pipeline works, not whether the model understands language.
Its value is that it proves the holdout mechanism operates end to end, which the
`skyla-corpus-test-partition` holdout already does with real text.
**Status: proposed.**

---

## 3. Coverage

| Category | Candidate | Licence | Commercial | Status |
|---|---|---|---|---|
| documentation | Python docs | CC-BY-4.0 | yes | proposed |
| documentation | MDN | CC-BY-SA-4.0 | no | proposed |
| source_code | CPython Lib | PSF-2.0 | yes | proposed |
| synthetic | generated | SKYLA-SYNTHETIC | yes | proposed |
| public_domain_text | Gutenberg | PD-US | yes | proposed |
| standards_and_specs | IETF RFCs | CC-BY-4.0 | yes | proposed |
| reference_data | open code lists | PD-US | yes | proposed |
| evaluation_only | synthetic holdout | SKYLA-ORIGINAL | yes | proposed |

All seven categories covered. Eight candidates, because documentation has two
with materially different licence positions — one permissive, one share-alike —
and collapsing them would hide the only interesting distinction in the set.

---

## 4. Why nothing was collected

The milestone forbids paid acquisition and large downloads, and the environment
has restricted network access. Beyond that, collecting before the governance
layer exists is the wrong order: the layer is what decides whether a source may
be used. Building it first means every future source is attributed, licensed and
gated on arrival rather than retrofitted.

The single most likely next step, when authorised, is `cand-docs-python`: ~15 MB,
unambiguous licence, one origin, and enough text to take the corpus from 1.2 MB
to a size where a training run is not trivially overfit. It is proposed, not
collected, and no code path can collect it without a `Source` entry that passes
`problems()`.

---

## 5. What the plan deliberately excludes

- **Private user data** of any kind. Prohibited category.
- **Scraped social media, forums, chat logs.** No reliable licence, and the
  privacy question is not separable from the text.
- **Code with no licence file.** Absence of a licence is absence of permission;
  the registry's `UNKNOWN` entry has zero confidence and grants nothing.
- **GPL-family code.** Not registered, therefore refused. Share-alike over
  weights is a legal question this project cannot answer, and "probably fine" is
  not a licence.
- **Anything requiring a purchase.** No authorisation exists.

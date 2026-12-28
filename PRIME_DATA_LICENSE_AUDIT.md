# PRIME Data Licence Audit

**Milestone:** 6 · **Audit scope:** the 132-document corpus, the 12-candidate catalog, and the credential-bearing material
**Verdict: 132/132 documents carry a registered licence. 0 documents carry a licence that authorises nothing. 0 external sources admitted.**

---

## 1. Corpus licence position

| Licence | Documents | Registered | Training | Commercial | Redistribution |
|---|---|---|---|---|---|
| MIT | 132 | yes (`lic-7bc2c7f46e6d`) | yes | yes | yes with notice |
| **Unverified (UNKNOWN)** | **0** | — | — | — | — |

Every document traces to a source in the manifest with a licence id resolved
against the registry, not against a string in a file. `reporting.py` recomputes
this on every report: `by_licence.n_unverified = 0`, `unverified_fraction = 0.0`.

One nuance that the audit records rather than smooths: the corpus is 132 documents
from a **single** source group. A licence audit over one first-party source is a
short audit. Its value is that it establishes the mechanism, which will matter when
the corpus has seven sources and a hundred licence files.

---

## 2. The four forbidden assumptions, as checks

Requirement 4 names four assumptions. Each is implemented as a failing check in
`skyla/data/catalog.py` and covered by a test that constructs the violation:

| Forbidden assumption | Check | Test |
|---|---|---|
| downloadable ⇒ usable | licence id must be in the registry | `test_publicly_downloadable_is_not_legally_usable` |
| site ToS ⇒ training permitted | `licence_evidence` of `terms_page` fails | `test_terms_page_does_not_permit_training` |
| repository MIT ⇒ covers bundled files | `bundled_third_party` without a `bundled_check` fails | `test_repository_licence_does_not_cover_bundled_files` |
| marketing copy ⇒ proof of licence | `marketing_copy` fails; also blocks commercial | `test_marketing_copy_does_not_prove_a_licence` |

A fifth check was added after the first four: **commercial use requires
`licence_file`, `explicit_statement` or `specification` evidence.** Commercial
clearance on a terms page is not clearance.

---

## 3. Jurisdiction

Public domain is not a global property. The registry records `PD-US` at **0.90**
confidence and the catalog stores a jurisdiction string for every candidate,
because a determination that a work is public domain in the United States says
nothing about Germany, where this project's operator is located, or about any other
jurisdiction a redistributed model might reach.

Practical consequences recorded in the catalog:

* Project Gutenberg: usable for US public domain works; translations may carry a
  live copyright held by the translator.
* Wikipedia: CC BY-SA 4.0, share-alike over weights legally unsettled.
* arXiv: per-paper licences; the default is not CC BY; bulk API use restricted.

This audit does **not** provide a legal opinion, and no field in it should be read
as one.

---

## 4. Bundled third-party material

The milestone's third assumption deserves its own section because it is the one
that fails silently. An `LICENSE` at a repository root is a statement about the
repository's own work. It does not reach a `vendor/` directory, a vendored
JavaScript bundle, a fixture copied from a GPL project, or a photograph in a
textbook chapter.

The catalog handles this with two fields and one rule:

* `bundled_third_party: bool` — does the source contain material it did not author?
* `bundled_check: str` — what was found when each such file was checked.
* **Rule:** bundled material without a recorded check is a failure. Not a warning.

CPython is the instructive case: it passes *with* a caveat recording that `Lib/`
contains MIT, Apache-2.0 and BSD modules requiring per-file review. The rejected
candidate in §2.4 of the catalog fails on the same axis with an empty check. The
difference between them is not the presence of vendored code; it is whether anyone
looked.

---

## 5. Quarantine and the review gate

34 REVIEW findings across 14 documents. These are not licence problems; they are
secret-scan findings, and the licence audit records them because a document under
quarantine review is a document whose admission status is unresolved.

| Disposition | Documents | Trainable |
|---|---|---|
| accepted by a named reviewer | **0** | — |
| rejected | 0 | no |
| redacted pending | 0 | no |
| **unresolved** | **14** | **no** |

All 14 are excluded from training. The determination is not made by this document;
it is made at selection time and reported in `m6_quality_v2.json → quarantine`.

**No qualified human reviewer exists in this environment**, so the disposition
cannot be recorded and the 14 remain excluded indefinitely until one is available.
This is a correct outcome, not an incomplete one: the alternative is a machine
asserting that a credential-shaped string is harmless.

---

## 6. Credential status — NOT ROTATED

The affected credential appeared in committed material and at 29.83% of the v0.1
corpus. Its value is not reproduced anywhere in this milestone's output, and every
report is scanned for it before being written.

| Item | Status |
|---|---|
| Credential rotated | **NO — not rotated** |
| Rotation requested from owning administrator | **NO — no administrator is reachable from this environment** |
| Rotation independently confirmed | **NO** |
| Affected model provenance recorded | yes — v0.1 `1ab02ffb…` marked CONTAMINATED, not deployable |
| Affected corpus provenance recorded | yes — see `CREDENTIAL_REMEDIATION_STATUS.md` |
| Material excluded from new datasets | yes — BLOCK findings gate admission; 0 BLOCK findings in the shipped corpus |
| Copies verified absent from new corpora | yes — every new dataset in this milestone derives from the same 132 documents |

Two statements that must not be conflated:

1. **Corpus exclusion does not revoke a credential.** Removing a string from a
   dataset removes the string from the dataset. It does not invalidate the secret,
   which may already be known to anyone who read the history.
2. **No claim of resolution is made.** The status is unrotated until an
   administrator says otherwise and that statement is independently confirmed. The
   milestone records the gap and leaves it open.

---

## 7. Residual risk register

| Risk | Severity | Status |
|---|---|---|
| Credential unrotated and history is public | **high** | open, blocked on an administrator |
| 14 documents unreviewed, excluded from training | medium | open, blocked on a reviewer |
| Corpus is one source group; licence audit is short | medium | open, addressed by the expansion plan |
| PD-US judged for one jurisdiction only | medium | accepted, recorded at 0.90 confidence |
| Share-alike propagation over weights is unsettled | medium | not applicable yet — no share-alike source acquired |
| No legal opinion obtained for any source | medium | accepted, stated in every document |

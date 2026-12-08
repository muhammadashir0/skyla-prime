# SKYLA MODEL v0.2 — Data Policy

**Status:** implemented in `skyla/prime/corpus_policy.py`, tested in
`tests/prime/test_corpus_policy.py` (43 tests).
**Supersedes:** the unrestricted repository scan used for v0.1.

---

## 1. The defect this policy fixes

v0.1 built its corpus by walking the repository and including any file with a
text suffix. That had two consequences, one of which invalidated part of
Milestone 2's evidence.

### 1.1 Evaluation material entered the training corpus

`skyla/evaluation/` — the PRIME EVAL source — and `PRIME_MODEL_EVALUATION.md`,
the report describing the evaluation methodology, were both included. A model
trained on that corpus has read the rubric it is graded against. Even where this
cannot be exploited by a 112k-parameter model, it is disqualifying as a *clean*
experiment: the training set is not independent of the test apparatus.

The brief named this explicitly: *PRIME EVAL source and artifacts must be
excluded unless deliberately included in a separate experiment.*

### 1.2 Adding a document silently changed the corpus

Writing one markdown file changed the dataset fingerprint. Nothing recorded
which sources were approved, so a deliberate inclusion and an accident were
indistinguishable. The brief's requirement — *adding an evaluation report must
not silently change the training corpus; new dataset ⇒ new version +
fingerprint* — was unmet.

---

## 2. Policy

A file enters the corpus only if **all** of the following hold:

1. It lies under an **approved source root** with a declared licence.
2. It matches **no** deny rule. Deny rules override allow rules.
3. It is a regular file with an allowed suffix.
4. It parses as UTF-8.
5. It is not empty.
6. It contains no credential pattern.

Anything else is excluded, and the reason is recorded in the manifest. The
default is exclusion.

### 2.1 Approved sources

| Source | Globs | Licence | Holder |
|---|---|---|---|
| `docs_root` | `*.md`, `docs/*.md`, `docs/**/*.md` | MIT | Muhammad Ashir |
| `source_code` | `skyla/**/*.py` | MIT | Muhammad Ashir |
| `tests` | `tests/**/*.py` | MIT | Muhammad Ashir |
| `scripts` | `scripts/*.sh`, `deploy/**/*.py` | MIT | Muhammad Ashir |

Each entry carries its licence statement (`LICENSE`, MIT License, Copyright (c)
2026 Muhammad Ashir). Every included document is recorded with the source name
that admitted it, so provenance is per-document and auditable.

A source not listed here is excluded. Adding a root is a deliberate, reviewable
act rather than a side effect.

### 2.2 Deny rules

Grouped by category, all as regular expressions against the repository-relative
POSIX path:

| Category | Examples | Reason recorded |
|---|---|---|
| Version control | `.git/`, `__pycache__/`, `.pytest_cache/` | internals and caches |
| Environments | `.venv/`, `venv/`, `node_modules/` | not first-party |
| Build output | `build/`, `dist/`, `.egg-info/` | generated |
| Model artefacts | `skyla/prime/artifacts/`, `*.params.json` | checkpoints, not source |
| Generated benchmarks | `qualification-results/` | generated output |
| **PRIME EVAL source** | `skyla/evaluation/`, `tests/evaluation/` | **self-inclusion** |
| **Evaluation reports** | any top-level `*evaluation*.md`, `*milestone*.md`, `*RESULTS*.md` | **self-inclusion** |
| Logs and temporaries | `logs/`, `*.log`, `*.tmp`, `*.bak` | not training material |
| Generated data | `data/` | output, not source |
| Credentials | `*.pem`, `*.key`, `*.env`, `.netrc`, `id_rsa*` | secret material |

#### Why evaluation reports are matched by pattern, not by name

The first implementation denied the exact filename `PRIME_MODEL_EVALUATION.md`.
A probe file named `PRIME_MODEL_EVALUATION_v0.2.md` then **entered the corpus**,
because the anchored pattern did not match. Denying a list of names is a losing
game: the next report has a new name.

The rule is now `^[^/]*(?i:evaluation|milestone)[^/]*\.md$` — any top-level
markdown filename containing "evaluation" or "milestone", regardless of prefix
or suffix. Verified against `PRIME_MODEL_EVALUATION.md`,
`PRIME_MODEL_EVALUATION_v0.2.md`, `NEW_EVALUATION_REPORT.md`,
`CORRECTED_EVALUATION.md`, `SKYLA_MODEL_V02_RESEARCH.md`,
`SKYLA_MODEL_V02_DATA_POLICY.md` — all denied. `README.md`,
`docs/API_REFERENCE.md` and `AGGREGATE_RESOURCE_TESTS.md` are unaffected.

#### Why the docs glob is not `*.md`

The first implementation used `*.md` for `docs_root`, which matches only
top-level markdown. The whole `docs/` tree was therefore silently excluded:
the corpus came out at 180 documents instead of 199, and — worse — a legitimate
document added under `docs/` **did not change the fingerprint**, so the
content-addressed version was not actually content-addressed.

Both defects were caught by `test_adding_an_evaluation_report_does_not_change_the_corpus`
and `test_adding_approved_content_changes_the_version`. These two tests are the
policy's real guarantee; the prose above is commentary on them.

### 2.2a Three more self-inclusion failures, found by running it

Running the screening experiment surfaced three further ways evaluation-adjacent
material was entering the corpus. All three are now covered by tests.

**One: top-level reports whose names contain none of the flagged words.** The
deny rule looked for "evaluation" or "milestone". It therefore admitted
`PRIME_ASSURANCE_REPORT.md`, `SECURITY_EVIDENCE_REGISTRY.md`,
`PRODUCTION_READINESS_ASSESSMENT.md`, `EXTERNAL_REVIEW_PACKAGE.md`,
`INDEPENDENT_REVIEW_PACKAGE.md` and `V027_PHASE2_EVIDENCE_CLOSURE.md` — every one
of which describes how the model is graded or audited. About 80 top-level
markdown files were entering on this path, which is why the corpus was 204
documents before the fix and 129 after.

The allow root for top-level markdown is now `README.md` and `SECURITY.md`
specifically, plus the `docs/` tree, and report-like names are denied by
character-class patterns (`REPORT`, `EVIDENCE`, `ASSESSMENT`, `PACKAGE`).
Character classes rather than scoped `(?i:...)` groups, because a scoped group
only applies case-insensitivity to its own body — the first attempt at this fix
silently failed on every upper-case filename.

**Two: the credential investigation report itself.** `CREDENTIAL_INVESTIGATION.md`
quotes the *form* of the credential's environment line. It is now denied by name.

**Three: the scanner flagged a command that generates a secret.** Phase 1
excluded `EGRESS_GATEWAY_DEPLOYMENT.md` because it contains
`SKYLA_EGRESS_SECRET="$(openssl rand -hex 16)"`. That is a shell substitution
that *creates* a secret at runtime; no secret is stored. Flagging it made the
scanner unusable on legitimate deployment documentation, which is its own kind of
failure — an over-broad filter gets switched off. The pattern now carries a
negative lookahead for `$(`, so literal assignments are still caught while
generating commands are not.

### 2.3 Quarantined files

Beyond the pattern scanner, an explicit list names files known to contain a
credential and keeps them out until the owner confirms rotation:

| File | Reason |
|---|---|
| `STAGING_ACCEPTANCE_REPORT.md` | literal staging credential; see `CREDENTIAL_INVESTIGATION.md` |
| `EGRESS_GATEWAY_DEPLOYMENT.md` | credential assignment in a deployment example |

Two independent rules must both fail before either can enter a corpus: the path
deny rule and the credential scanner.

### 2.4 Credential scanning

| Pattern | Catches |
|---|---|
| `private_key_block` | PEM private key headers |
| `aws_access_key` | `AKIA…` |
| `github_token` | `ghp_…`, `gho_…`, `ghs_…` |
| `openai_key` | `sk-…` |
| `slack_token` | `xox[baprs]-…` |
| `literal_password` | `password = "<8+ chars containing a digit>"` |
| `bearer_value` | `Bearer <20+ chars>` |

The scanner returns **line numbers only, never values**. A false positive costs
one document; a false negative puts a live secret into a training set. The
asymmetry justifies the conservatism.

It deliberately does **not** fire on `export PASSWORD='choose-a-strong-password'`
— an instruction is not a credential — because the placeholder contains no
digit. That edge is pinned by a test.

---

## 3. Corpus versioning

The version and fingerprint are **derived from content**, never assigned:

```
fingerprint = sha256(concat over sorted docs of "path\0sha256(content)\n")
version     = "v2-" + fingerprint[:12]
```

Two corpora with the same version cannot have different content, because the
readable label is a prefix of the content hash.

### 3.1 Immutability guard

`verify_immutability(manifest, current)` raises if a manifest's version no
longer matches the tree, or if the version matches but the fingerprint does not.
The failure it prevents: a report is added, the corpus shifts, an experiment is
re-run against different data while still quoting the old version.

Any content change — including a one-character edit to an included file —
produces a new version. There is no in-place update path.

### 3.2 Manifest schema

```json
{
  "schema": "skyla-corpus/2",
  "version": "v2-…",
  "fingerprint": "…",
  "rule": "content-addressed …",
  "n_docs": 199,
  "n_chars": 1858355,
  "sources": { … approved roots with licences … },
  "included": [{"path": "…", "sha256": "…", "chars": 0, "source": "…"}],
  "excluded": [{"path": "…", "reason": "…"}]
}
```

Per-document hashes make tampering detectable document by document rather than
only in aggregate.

---

## 4. Deduplication and splitting

Inherited from `skyla/evaluation/datasets.py` and not changed in this milestone:

- **Exact dedup** by content hash.
- **Near-duplicate clustering** by shingle overlap, with cluster-level leakage
  checks.
- **Document-level splits** — no split boundary falls inside a document, so a
  file cannot appear partly in train and partly in test.
- **Leakage assertion** — the splitter refuses rather than warns.

The v0.1 corpus had 219 documents at 155 train / 32 val / 32 test with 18
exclusions (4 credential-bearing, 14 empty) and a passing leakage check.

The v0.2 corpus under this policy differs substantially:
**129 documents, 1,175,401 characters**, split across sources as:

| Source | Documents |
|---|---|
| `source_code` | 54 |
| `tests` | 42 |
| `docs_root` (README, SECURITY, `docs/`) | 21 |
| `scripts` | 12 |

That is roughly a third smaller than v0.1's corpus. The difference is the point:
what was removed was not training material, it was reporting about the training
and evaluation apparatus.

---

## 5. Correction to a previously recorded figure

A note added in commit `1ce6090` records the corpus as **220 documents with
fingerprint `9a302173`**. That figure is **wrong**. It was captured from an
intermediate working-tree state and cannot be reproduced.

The authoritative figure for the tree at `1ce6090`, verified across three
separate processes and a detached worktree, is:

```
219 documents
fingerprint 60b3eb0af3da9f1c9174006261e685d00f265e3da5cefd7b750f633b0146aa8a
```

Following the standing instruction, the erroneous note is not silently edited
away; it is superseded here and the discrepancy recorded. Milestone 2's
`f541aa28…` figure is likewise superseded and must not be quoted as current.

**Rule going forward:** a corpus fingerprint is only valid for the tree it was
computed on. Mixing figures across snapshots is how `9a302173` came to be
recorded at all.

---

## 6. Residual risks

| Risk | Severity | Mitigation |
|---|---|---|
| A new secret format the patterns miss | Medium | Conservative patterns; manifest review before each release |
| An approved root containing third-party content | Medium | Roots are narrow; per-document provenance recorded |
| Licence drift in `docs/` | Low | MIT is the repository-wide licence; new roots need review |
| Silent corpus change between runs | **Low** | Content-addressed version + immutability guard + tests |
| Training on data whose provenance is unclear | Low | A source not in the allow-list is excluded by default |

The last row is the requirement that matters most: *exclude any source whose
licensing or provenance cannot be verified*. Exclusion is the default, so an
unverified source fails closed rather than open.

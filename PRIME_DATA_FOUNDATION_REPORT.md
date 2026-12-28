# PRIME DATA FOUNDATION — Evidence Report

**Milestone 5.** Scope: `skyla/data/`. This document reports what was built,
what was proven, what was refused, and what remains open.

Every figure traces to a committed producer. Commands to regenerate each are in
`PRIME_DATA_VERIFICATION.md`.

---

## 1. Summary

| | |
|---|---|
| New modules | 16 (`skyla/data/`) + CLI |
| New tests | 247 in `tests/data/` |
| Full suite (working tree) | **1286 passed, 85 skipped** (Milestone 4 closed at 1039/85) |
| Full suite (clean tree, `git archive`, no `.git`) | **1286 passed, 89 skipped** |
| Rebuild from a clean tree | identical version `skyla-corpus-dfa32f8b7cb6`, identical quality |
| Dataset version produced | `skyla-corpus-dfa32f8b7cb6`, 132 documents, 1,208,619 bytes |
| Dataset quality composite | **0.9611** (9 of 11 dimensions assessed, 2 declined) |
| Blocking secret findings | **0** (34 review findings recorded for quarantine) |
| Duplication | **0.0** redundant fraction across 132 clusters |
| Split | `split-b67f04816489`, **source-group disjoint** |
| Training admission | **admitted** for `train`; **refused** for `test` and whole-dataset |
| Rehearsed training run | 40 steps, **40/40 updates**, manifest embedded in checkpoint |
| Rehearsed evaluation | **certified**, `disjoint_from_training: true` |
| Checkpoints under governance | 4 — 0 deployable |
| Acquisition candidates | 8 across 7 categories, **0 collected** |
| Credential remediated | **NO** |

---

## 2. Requirements, one by one

### (1) Preserve existing work — met

No historical artifact was modified. Verified at the start of the milestone:
HEAD `22813a6`, clean tree, 12 prior commits intact, no tags. The v0.1
checkpoint still hashes to `1ab02ffbf1b1dbfb…`, the value pinned by every
recorded v0.1 evaluation. The firewall remediation commits `8f1d3bc` and
`3eb90b4` are untouched. Withdrawn checkpoints remain on disk.

Two files were modified rather than preserved, both deliberately and both listed
in §7: `experiments/baseline_comparison.py` and `experiments/retrain_sanitized.py`
gained explicit `require_manifest=False` / comment lines because `train()` now
requires a manifest. No historical result was altered.

### (2) Model quarantine — met

Five states (`APPROVED_DEPLOYMENT`, `APPROVED_RESEARCH`, `EXPERIMENTAL`,
`WITHDRAWN`, `CONTAMINATED`). Four checkpoints registered by SHA-256:
v0.1 `CONTAMINATED`, v0.2-sanitized `APPROVED_RESEARCH`, two
`WITHDRAWN-leaked-split-*`. **Zero deployable.**

Blocked at load: `load_skyla` consults the registry before reading weights.
`v0.1` is refused for `deployment` and `research`, allowed only for
`inspection` — an auditor must be able to hash a contaminated artifact.

Original bytes untouched; immutability asserted by test. Contaminated is
terminal: promotion to any approved state raises regardless of evidence.
Details: `PRIME_MODEL_QUARANTINE.md`.

### (3) Credential remediation — **NOT met, and not claimed**

The credential is **not rotated**, **not independently confirmed**, and no
administrator has been contacted. This environment has no route to the owning
host, so validity cannot be determined and rotation cannot be performed.

What was established: owning service (staging acceptance host, local SQLite in
`/tmp/staging`), that the other credential-shaped matches are a runtime
`openssl rand` invocation and the published RFC 4226 TOTP test vector, and that
the only affected checkpoint is v0.1.

Four independent layers now prevent it entering a corpus: the corpus policy
denies the file by path and by pattern; the source registry has no entry for it
so `registry.build()` refuses it; the secret scanner fails the build on BLOCK;
and v0.1 is quarantined.

**Status: NOT REMEDIATED.** Details: `CREDENTIAL_REMEDIATION_STATUS.md`.

### (4) `skyla/data/` subsystem — met

Registries (`licenses`, `sources`), provenance, manifests, cleaning, exact and
near dedupe, document- and source-group partitioning, secret scanning, quality
scoring, immutable versions, fingerprints, and train/val/test isolation.

The load-bearing property — *a commit, report or benchmark must never silently
change a dataset version* — is enforced three ways: content addressing (the
version id is derived from the content), write-once storage (`store()` refuses
an existing directory), and verified load (checksums **and** fingerprint
recomputed; a dataset edited with matching checksums still fails).

Milestone 4's exact defect is now unpatchable: the version cannot be relabelled,
so a re-run after an unrelated edit cannot score different data while quoting
the old version.

### (5) Acquisition plan — met, nothing acquired

Seven categories, eight candidates, each carrying origin, licence, attribution,
redistribution, modification, commercial position, restrictions, collection date
and provenance hash. All status `proposed`; `n_collected: 0`.

The plan is audited, not asserted: `acquisition.audit_plan()` checks every
candidate against the licence registry, and a claim exceeding its licence fails.
This caught a real gap — `PSF-2.0` was not registered, so the CPython candidate
failed its own audit. The licence was registered with its rights audited rather
than an exception being added.

Details: `PRIME_DATA_ACQUISITION_PLAN.md`.

### (6) Leak-resistant partitioning — met

Two strategies, and the weaker one declares itself: `source_group` (whole
origins to one partition) and `cluster_cell` (duplicates cannot cross, origins
can — recorded as `source_disjoint: False`, and an evaluation built on it cannot
be certified).

The corpus splits to 99 train / 12 val / 21 test with `source_disjoint: true`.

Training rejects: holdout-as-training-data (by id **and** content hash),
incompatible split manifests (audit failure), unresolved licence, unresolved
provenance. Omitting the approved-fingerprint set is a **failure, not a pass**.

One defect found and fixed: protection was applied per cell, so an identical twin
under a second origin escaped while its original was reserved. Protection now
works on whole clusters.

### (7) Secret detection — met

~40 rules across private keys, provider token shapes (AWS, GitHub, Slack,
Stripe, OpenAI, Anthropic, Google, npm, PyPI), JWTs, connection strings with
inline credentials, quoted/unquoted/YAML/INI/JSON assignments, prose and comment
forms, `.env` examples, card and national-id patterns, and
high-entropy-in-secret-context.

Severity policy: private keys, provider tokens and credential-bearing connection
strings are **BLOCK** and fail a build; everything uncertain is **REVIEW** and
quarantined; emails and certificates are **INFO**.

Fixtures are synthetic only. No real value appears in any test, document, log or
report, and the scanner **structurally cannot** return one: `Finding` has no
value field, asserted by `test_finding_has_no_value_attribute`. Findings carry
path, line and rule id.

Corpus result: **0 blocking, 34 review across 14 of 132 documents**, recorded for
review.

### (8) Quality framework — met

Eleven dimensions. Nine scored, two declined with a reason:

| Scored | Declined |
|---|---|
| language, diversity, document, duplication, formatting, completeness, source, licence, contamination | technical_accuracy, domain_expertise — `NOT_ASSESSED`, "requires an executable oracle or human review" |

**Token count is not a dimension, not a weight, and not reported.** A test
asserts no token metric exists. A 20,000-line repetitive blob scores below 0.6,
and doubling every count leaves diversity unchanged — volume is punished, shape
is scored.

The composite is a weighted **geometric** mean, so a zero on a gating dimension
(duplication, contamination, licence) zeroes the score rather than being
averaged away.

Details: `PRIME_DATASET_CARDS.md`.

### (9) PRIME EVAL integration — met

`evaluation_record.Result` carries dataset version and fingerprint, split id,
source-group manifest hash, tokenizer/model/scoring fingerprints, eval config
and commit. Status is `certified`, `uncertified` or `refused`.

A result is certified only if disjointness was **demonstrated** — the flag comes
from the gate's decision, not from the caller, so a caller cannot certify their
own benchmark. Comparisons refuse unless both sides are certified: Milestone 4
compared a contaminated model against a clean one and the difference was
arithmetically correct and analytically meaningless.

The rehearsed run produced a `certified` result with
`disjoint_from_training: true`.

### (10) Training requirements — met

`train()` now **requires a manifest**. Config disagreement with the manifest
raises before any weight moves. The optimizer-update count is compared to
`expected_updates` and raises on mismatch — the defect that made a 60-step run
perform 59 updates.

Checkpoints embed `dataset_version`, `manifest_id`, `split_id`,
`tokenizer_fingerprint`, `holdout_fingerprint`, and write
`training_manifest.json` beside them.

Document-aware batching: no window crosses a document boundary; order is a
seeded BLAKE2b sort, stable across processes; coverage is measured and reported
(0.9984 on the rehearsal). Resume verification refuses a different dataset or
tokenizer.

**No architecture change was made.** `PrimeConfig`, the forward/backward pass
and AdamW are untouched.

### (11) Environment constraints — met

2 CPUs, 3.9 GB, no GPU, stdlib only. numpy, nltk, datasketch, mmh3 and xxhash
are all absent; MinHash and LSH are implemented in pure stdlib BLAKE2b. Nothing
was installed, nothing downloaded, nothing purchased, no cloud.

Whole pipeline: 21.5 s. Rehearsal training: 16.2 s for 40 steps.

Separate proposal: `PRIME_MODEL_FEASIBILITY.md`. Its conclusion is that the
binding constraint is the **corpus**, not the compute, and it declines to
recommend a larger model.

### (12) Eight deliverables — met

| # | Deliverable | File |
|---|---|---|
| 1 | Architecture | `PRIME_DATA_ARCHITECTURE.md` |
| 2 | Dataset cards | `PRIME_DATASET_CARDS.md` |
| 3 | Provenance model | `PRIME_DATA_PROVENANCE.md` |
| 4 | Acquisition plan | `PRIME_DATA_ACQUISITION_PLAN.md` |
| 5 | Quarantine report | `PRIME_MODEL_QUARANTINE.md` |
| 6 | Credential status | `CREDENTIAL_REMEDIATION_STATUS.md` |
| 7 | Verification guide | `PRIME_DATA_VERIFICATION.md` |
| 8 | Feasibility proposal | `PRIME_MODEL_FEASIBILITY.md` |

Plus this report and the machine-readable evidence under
`reports/data_governance/`.

### (13) Acceptance criteria — see §3.

---

## 3. The twelve acceptance criteria

| # | Criterion | Verdict | Evidence |
|---|---|---|---|
| 1 | Historical evidence preserved | **MET** | §2(1); HEAD `22813a6` intact; v0.1 hash `1ab02ffb…`; firewall commits present |
| 2 | Contaminated checkpoints blocked from production | **MET** | 0 deployable; `load_skyla` refuses v0.1 |
| 3 | Original checkpoint bytes unmodified | **MET** | registry looks up *by* hash; re-hash after admission asserted |
| 4 | Credential value never reproduced | **MET** | `Finding` has no value field; dossier records a SHA-256 prefix only |
| 5 | Dataset version cannot silently change | **MET** | content-addressed, write-once, verified load; tampering detected even with recomputed checksums |
| 6 | Training rejects holdout data | **MET** | by id and content hash; `partition="test"` refused |
| 7 | Training rejects unresolved licence/provenance | **MET** | two independent checks (build and gate) |
| 8 | Source-group disjoint evaluation | **MET** | `source_disjoint: true`; shared sources refused |
| 9 | Quality report per frozen corpus | **MET** | 11 dimensions, 9 scored, 2 declined with reasons |
| 10 | Raw token count not the primary measure | **MET** | not a dimension, weight or reported figure; volume punished |
| 11 | Reproducible from a clean clone | **MET, and verified** | `git archive HEAD` → `/tmp`, no `.git`; 1286 passed; `build` reproduced `skyla-corpus-dfa32f8b7cb6` exactly. Two gaps were found this way and fixed — see §4 defects 11 and 12 |
| 12 | No unverified workarounds | **MET** | stdlib only; nothing installed; no network used for data |

One criterion is **NOT met** and is reported as such rather than argued around:
**credential rotation cannot be performed from this environment** (§2(3)). It is
not one of the twelve above, but it is a Milestone 5 requirement and it is open.

---

## 4. Defects found and fixed during this milestone

Recorded because the fixes are the evidence that the machinery works.

| # | Defect | Found by | Fix |
|---|---|---|---|
| 1 | `batching` sorted by builtin `hash()`, salted per process — training order differed between runs | cross-process fingerprint test | BLAKE2b keys |
| 2 | Corpus stage fingerprint included elapsed time, so two identical builds disagreed | determinism test | fingerprint covers decisions, not the clock |
| 3 | Split audit *reported* source-group spanning but did not prevent it — the first run produced a split where every group spanned all partitions | reading the evidence | two strategies, the weaker one declaring itself |
| 4 | Protection applied per cell, so an identical twin under a second origin escaped | protected-duplicate test | protection on whole clusters |
| 5 | `HoldoutRegistry(path)` did not load the file — a gate that silently reports "nothing protected" | end-to-end holdout check | constructor loads and verifies |
| 6 | `verify_against` compared document ids, not content — a re-freeze with unchanged ids was invisible | test with mutated text | assignments carry `text_sha256` |
| 7 | Holdout check was not partition-aware, so registering a benchmark on `test` made the whole dataset untrainable | end-to-end admission | `partition` parameter |
| 8 | `PSF-2.0` unregistered, so a legitimate acquisition candidate failed its own audit | plan audit | licence registered with rights audited |
| 9 | Unanchored `data/` in `.gitignore` matched `skyla/data/` and `tests/data/` — the entire subsystem would have been excluded from the commit | `git add` dry run | anchored to `/data/` |
| 10 | A stray `.gitignore` overwrite dropped the `bootstrap_admin_credential.txt` and `skyla-sup` exclusions | diff review | restored, then appended |
| 11 | The frozen snapshot was gitignored, so `cli build` failed on a clean clone — the pipeline's *input* was not in the repository | clean-tree verification | snapshot committed; policy still carries the per-document hashes |
| 12 | The model registry was rebuilt from whatever weights were on disk, so a clean clone had an empty registry that refused everything | clean-tree verification | governance record committed; pinned hashes verified when artifacts exist |
| 13 | Credential-shaped literals in `tests/data/test_secrets.py` — `tests/` is a corpus source, so the suite would have failed the next freeze | self-scan of the staged diff | shapes assembled at import time; a test now enforces it |

Defects 1, 3, 4 and 7 are the substantive ones: each is a leak or a
non-determinism that would have passed a casual review.

Defects 11–13 were all found by the same act — verifying from a tree that had no
`.git` and no untracked files. That is worth stating as a method rather than a
detail: a repository that only runs where it was developed is not reproducible,
and the three defects are invisible from inside the working tree.

---

## 5. Refusals actually observed

The gate's value is what it stops. All observed, all reproducible:

- training without a manifest → `ValueError`
- config disagreeing with the manifest → `ValueError` before any update
- 40 steps applied but 99 declared → `RuntimeError` after the run
- holding out the whole dataset as a benchmark → refused, `not_a_benchmark`
- training on the protected `test` partition → refused, `holdout`
- training on the whole dataset containing it → refused, `holdout`
- re-pathed copy of a protected document → refused by content hash
- unregistered source → refused at build
- `UNKNOWN` or unregistered licence → refused at build and at admission
- duplicate `doc_id` → refused at build
- storing an existing version → `ImmutableVersionError`
- loading a dataset edited with matching checksums → refused, fingerprint
- loading a dataset with a corrupted `documents.jsonl` → refused, checksum
- deploying `v0.1` → `ModelAccessError`, CONTAMINATED
- loading `v0.1` for research → `ModelAccessError`
- promoting a CONTAMINATED checkpoint → `ModelAccessError`
- admitting an unregistered checkpoint for deployment → refused
- renaming an unregistered checkpoint → still refused
- evaluation without training source groups → refused, `source_disjoint`
- comparing a certified against an uncertified result → refused
- resume onto a different dataset or tokenizer → refused

---

## 6. What is not done

Stated plainly, because a report that omits this is a sales document.

1. **The credential is not rotated.** Four layers stop it entering a corpus.
   None of them revokes access.
2. **No external data was acquired.** The corpus is 1.2 MB of one repository.
   Even with a disjoint split, evaluation measures generalisation to unseen parts
   of this project, not to unseen language.
3. **The 34 review-severity secret findings have not been triaged by a human.**
   They are quarantined, which is the required behaviour, but quarantine is a
   holding state, not a decision.
4. **Technical accuracy and domain expertise are not assessed.** No oracle, no
   labelled data. Reporting `NOT_ASSESSED` is the honest choice; a heuristic
   would have produced a number indistinguishable from a measurement.
5. **No checkpoint is deployable.** The disjoint-evaluation evidence does not
   exist for any of them.
6. **The rehearsal is not a model.** One layer, 16 embedding dimensions, 40
   steps. It demonstrates the data path.
7. **`completeness` at 0.7955 rests on a conservative rule.** 27 of 132
   documents are flagged as possibly truncated; some are, some are code files
   that are complete. The rule is stated so it can be argued with.
8. **SKYLA is not a competitive foundation model.** At ~4.0 bits per byte on
   1.2 MB it is a small byte-level model with an unusually well-governed data
   pipeline. The pipeline is the asset.

---

## 7. Files changed in tracked code

| File | Change | Reason |
|---|---|---|
| `skyla/prime/train.py` | `manifest=` and `require_manifest=` parameters; update counting; provenance in checkpoint meta | requirement 10 |
| `skyla/evaluation/runner.py` | `load_skyla` consults the model registry | requirement 2 |
| `skyla/evaluation/demo.py` | `purpose="inspection"` | the demo uses v0.1 as a fixture |
| `skyla/prime/experiments.py` | `require_manifest=False` | ablation harness on synthetic data |
| `experiments/retrain_sanitized.py` | `require_manifest=False` | predates the foundation; recorded as such |
| `experiments/baseline_comparison.py` | comment only | records that the checkpoint is research-usable |
| `tests/evaluation/test_runner.py` | `admit=False` | synthetic checkpoints are not registered |
| `tests/prime/test_train.py` | `require_manifest=False` ×4 | unit tests with synthetic token ids |
| `.gitignore` | anchored `/data/`; dataset versions ignored; holdout registry tracked | see §4 defects 9 and 10 |

No model architecture changed. No optimizer changed. No historical artifact
changed.

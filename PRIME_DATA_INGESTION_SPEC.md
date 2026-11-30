# PRIME Data Ingestion Specification

**Milestone:** 6 · **Module:** `skyla/data/ingest.py`, `skyla/data/catalog.py` · **Tests:** `tests/data/test_ingest.py` (25), `tests/data/test_catalog.py` (18)

---

## 1. Contract

An ingestion run takes an authorised source and produces either a **promotable
proposal** or a **refusal with reasons**. There is no third outcome. In particular
there is no "accepted with warnings" path: a warning that does not stop admission is
a comment.

```
SourceCandidate (audited, authorised)
      │
      ▼
IngestRun  ── documents · skipped · notes · authorization · fingerprint
      │
      ▼
assess()  ── Proposal.promotable ∈ {True, False}
      │                    │
      │ True               │ False → problems[] is the refusal reason
      ▼
dedupe_against() → registry.build() → store() → frozen version
```

---

## 2. Four intake modes

| Mode | Function | Authorisation | Network |
|---|---|---|---|
| local files | `read_local(path, source_label=…)` | source must be in the catalog registry | none |
| archive | `read_archive(path, source_label=…)` | as above | none |
| manifest | `read_manifest(path)` | `authorization` field; absence recorded as a note | none |
| remote | `read_remote(url, authorization=…, fetch=…)` | **both** an authorization string **and** an injected `fetch` callable | only through the injected callable |

### 2.1 Why `fetch` is injected

`read_remote` cannot open a socket. It has no HTTP client, no import of `urllib`,
`requests` or `socket`, and no default value for `fetch`. A caller that has not been
given a transport is not authorised to fetch, and the failure is an `IngestError`
about a missing capability rather than a policy check that could be edited away.

This is deliberately inconvenient. The alternative — a module that can reach the
network and a comment saying it should not — is a module that will eventually reach
the network.

### 2.2 Document selection

* text suffixes only (`TEXT_SUFFIXES`); everything else is recorded in `skipped`
  with its path, so an archive of binaries produces a report rather than an
  exception or a silent omission;
* sorted traversal, so two runs over the same tree produce the same document order
  and the same `run_id`;
* an empty intake raises: "no text documents" is a failed acquisition, not a
  successful acquisition of zero documents.

---

## 3. Safety rules

### 3.1 Encoding

Strict UTF-8. A document that is not valid UTF-8 is **refused**, never re-decoded as
latin-1 or with `errors="replace"`.

```
IngestError: bad.md is not valid UTF-8; refusing to guess an encoding
```

A latin-1 fallback is the standard way mojibake enters a corpus, and mojibake
survives every downstream check: it has a valid hash, valid UTF-8 length, no
duplicate neighbours and no secret findings. Refusing is the only cheap defence.

CRLF is normalised to LF before hashing, so the same document from a Windows and a
Unix archive has the same content hash and deduplicates.

### 3.2 Archive path safety

Rejected, with the **whole archive** refused rather than the offending member:

* any member whose normalised path escapes the extraction root (`../`);
* any absolute member path (`/etc/shadow`);
* symbolic links;
* a file that is neither zip nor tar (checked by content, not extension).

Members are never extracted to disk by this module. Names are validated and contents
read in memory under the size cap, so there is no extraction directory to traverse
out of.

### 3.3 Size and count

`MAX_DOCUMENT_BYTES = 2,000,000` per document, enforced after decompression so a
zip bomb cannot exceed it. `read_remote` takes `max_bytes` explicitly and defaults
to the same cap.

### 3.4 Secrets

Every document is scanned before admission, using the same scanner as the rest of
the pipeline. A document with a **BLOCK** finding makes the whole proposal
non-promotable. REVIEW findings are carried forward to the quarantine registry and
excluded from training by `selection.py` until reviewed.

No finding value is ever written to a report or a proposal: the summary carries rule
ids, severities, paths and line numbers only. Verified by a test that asserts a
recognisable dummy password does not appear in the serialised proposal.

---

## 4. The "never silently admit an unknown source" rule

`assess(run)` returns a `Proposal` and refuses promotion when:

| Condition | Problem message |
|---|---|
| source label not in the source registry | "not a registered source" |
| any document has a BLOCK secret finding | "BLOCK finding in …" |
| a remote intake carries no cost assessment | "no cost assessment for a remote intake" |
| the run requested authorisation it did not receive | included in `authorization` check |

Three tests pin the behaviour from both sides: an unknown label is refused, a
blocking secret is refused, and a clean known source is promotable. A gate that only
ever refuses is untested for the positive case and will eventually refuse everything.

---

## 5. Deduplication

* **Exact** — SHA-256 of the normalised text. `dedupe_against(run, existing_hashes)`
  reports counts before anything is stored.
* **Near** — 5-word shingles with 128-permutation MinHash, Jaccard 0.8, in
  `dedupe.py`. Known limit: short repetitive text does not register as a
  near-duplicate under this method.
* **Across constituents** — `corpus_sets.combine()` deduplicates by **content hash**,
  not document id. Area corpora prefix ids by area precisely so that ids differ
  while text does not; an id-based check would admit one document twice and count it
  as two, inflating both the corpus and its mix shares. This was a real defect
  caught by a test.

---

## 6. Provenance

Every admitted document carries: `doc_id` (content-derived), `source_id`,
`licence_id`, `path`, `text_sha256`, `byte_length`. Every run carries a
`run_id` derived from mode, source label, document hashes and the authorisation
string — never from a timestamp, so the same intake twice yields the same id.

A stored version adds: a content fingerprint, a split fingerprint, a combined
fingerprint, per-file SHA-256s in `checksums.txt`, and a source manifest with
origin, collection method, collection date and provenance hash per source.

---

## 7. Versioning and immutability

```
datasets/<dataset>/<dataset>-<fingerprint12>/
    manifest.json     identity, counts, split summary, licences, sources, notes
    documents.jsonl   one JSON object per document, text included
    split.json        assignments with partition and source group
    quality.json      composite and per-dimension scores, mix manifest if combined
    checksums.txt     sha256 of the other files
```

* `store()` refuses to write to an existing version directory. Updating a frozen
  dataset means creating a new version, not editing one.
* `load()` verifies `checksums.txt` before returning anything.
* `verify_frozen()` re-reads and separates `changed` / `missing` / `unreadable`.

> **Milestone 5 bug fixed here.** `_split_from_dict` reconstructed `Assignment`
> objects with `Assignment(**a)`, which dropped `cell_id`. Any dataset whose split
> carried cell ids therefore failed to reload — `load()` reported it as corruption,
> which was correct behaviour applied to a broken round-trip. No stored dataset had
> ever been reloaded, so no test caught it. The reconstruction is now explicit and a
> cell-bearing split round-trips. `cell_id` is deliberately **not** added to the
> split fingerprint: it is derived from `source_group` and `cluster_id`, both of
> which are covered, and adding it would change the identity of every stored
> version.

---

## 8. Reproducing this milestone's rehearsal

```bash
/tmp/env4/bin/python - <<'PY'
from skyla.data import m6_rehearsal
r = m6_rehearsal.run(steps=30)
print(r["selection"]["excluded_counts"])
print(r["batching"]["spans_verified"])
PY
```

Writes `reports/data_governance/m6_rehearsal.json`, `m6_quality_v2.json`,
`m6_domain_coverage.json`, `m6_source_catalog.json` and `m6_result.json`. The smoke
checkpoint directory must not already exist; the run refuses rather than overwriting
a recorded result.

Expected values on this machine (2 CPU, 3.9 GB), identical from a clean checkout:

```
combined skyla-combined-m6-9f4cf01a43e0, 132 documents
frozen check True over 4 versions
ingest run ing-860279cf2379, promotable True
selection 86 / 99, excluded {not_in_partition: 33, unreviewed_quarantine: 13}
batching 59390 windows, coverage 0.9992, spans verified True
smoke 30 steps, 30/30 updates, val_bpb 6.3832 -> 5.9765
evaluation certified
```

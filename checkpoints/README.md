# Checkpoint provenance records

The weights themselves live under `skyla/prime/artifacts/` and are gitignored —
they are large binaries, not source. What is tracked here is the part that must
survive: which checkpoint exists, what it was trained on, what it is pinned to,
and whether it is safe to distribute.

| Record | Checkpoint | Status |
|---|---|---|
| `v0.1/DO_NOT_DISTRIBUTE.json` | `14ee6821…` (500 steps) | **contaminated training source — do not distribute** |

## Why a marker file and not an edit

The canonical evaluation pins `params.json` by SHA-256
(`1ab02ffb…`). Editing the file to embed a warning would change that hash and
invalidate every recorded result, so the bytes stay frozen and the warning lives
beside them. This is also why the notice is stored here rather than inside
`skyla/prime/artifacts/`: that directory is gitignored, so a notice placed there
would not survive a fresh clone.

## Standing rule

A checkpoint inherits the provenance of its corpus. v0.1's corpus contained a
staging credential value, so v0.1's weights are treated as having seen it.
Any replacement checkpoint must be trained on the sanitized corpus, and
`experiments/verify_fingerprints.py` is the check that the pinned hashes still
describe the file on disk.

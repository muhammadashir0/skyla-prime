# Credential remediation status

Milestone 5 does not re-investigate the credential. `CREDENTIAL_INVESTIGATION.md`
established what is known and is the authoritative record. This document states
**what the remediation status is now**, what this milestone added, and what
remains blocked on an owner action.

The governing instruction for this milestone: *do not claim remediation until it
is independently confirmed.* Nothing below claims remediation.

---

## 1. Status: NOT REMEDIATED

| Question | Answer | Confidence |
|---|---|---|
| Owning service identified | Staging acceptance host; local SQLite at `/tmp/staging/data/staging.db` | Determined from repository evidence |
| Credential validity | **UNKNOWN** — no route to the host, no owner confirmation | Unknown by construction |
| Rotated | **NO** | No evidence of rotation exists |
| Independently confirmed | **NO** | No administrator has confirmed anything |
| Additional credentials in the repo | Investigated; the other matches are a runtime `openssl rand` invocation and the published RFC 4226 TOTP test vector — not live secrets | Determined from repository evidence |
| Affected checkpoints | `v0.1` only (`CONTAMINATED`) | The credential appeared at 29.83% of the v0.1 corpus; the v0.2-sanitized corpus excludes it |
| Affected datasets | None that this subsystem can produce — the source file is quarantined by path and by pattern, and `registry.build()` would refuse any dataset that somehow included it | Enforced by code |

**Nothing in this milestone rotates, revokes, redacts or deletes the credential.**
The bytes are as they were. The commit that introduced the value is untouched.
History is not rewritten.

---

## 2. What the foundation changed

The credential problem cannot be fixed at the level of data cleaning. It is now
addressed at three layers, each of which fails independently.

### Layer 1 — the corpus policy (pre-existing)

`skyla/prime/corpus_policy.py` denies `STAGING_ACCEPTANCE_REPORT.md` by path via
`QUARANTINED_FILES`, and separately by credential pattern. Two rules must both
fail before the file enters a corpus. Unchanged by this milestone, and verified
untouched: the commits that introduced it (`8f1d3bc`, `3eb90b4`) are in history
and the file's content is not modified.

### Layer 2 — the source registry (new)

The file has no `Source` entry. There is no code path that can attribute it to a
registered origin, so `registry.build()` refuses it with
`source ... not registered`. This is stronger than a deny-list: a deny-list is a
list of things someone thought of, whereas an unregistered origin is refused by
default.

Asserted by `test_unregistered_source_is_refused`.

### Layer 3 — the secret scanner (extended)

`skyla/data/secrets.py` scans on the way into a dataset version. Any BLOCK
finding fails the build (`pipeline.py` stage 3). The scanner reports rule id,
path and line and **cannot report a value**: `Finding` has no field for one, and
the test suite asserts the attribute does not exist rather than merely asserting
it is unused.

`known_value_scan(text, [values])` returns line numbers only — `list[int]`. It
exists because a real credential quoted in prose has no surrounding signal, and
it is the only method that catches that case. It never stores or returns the
value.

### Layer 4 — model quarantine (new)

`v0.1` is registered `CONTAMINATED` and cannot be loaded for deployment or
research. `load_skyla(v0.1_params)` raises. The only permitted access is
`purpose="inspection"`, which is an audit read.

See `PRIME_MODEL_QUARANTINE.md`.

---

## 3. What the owner must do

Carried forward from `CREDENTIAL_INVESTIGATION.md` §4, and still open:

- [ ] Rotate `SKYLA_ADMIN_PASSWORD` on the staging host, or confirm the host was
      destroyed with `/tmp/staging`.
- [ ] Search deployed environments for any service using this value.
- [ ] Confirm rotation to the repository owner.

After confirmation, and only after, the line may be replaced with
`<REDACTED — rotated YYYY-MM-DD>` and the quarantine entry removed. The order
matters: rotation revokes access, redaction is housekeeping.

---

## 4. Why this milestone does not do more

Three reasons, each of which is a constraint rather than a preference:

1. **No route to the owning service.** The environment has outbound access to a
   small set of package hosts. It cannot contact the staging host, so it cannot
   determine validity or perform rotation.
2. **Rotation is an administrator action.** A credential in a deployment's
   configuration is owned by whoever operates that deployment. A repository
   cannot rotate it, and a claim that it has been rotated by someone without
   access would be false.
3. **The instruction is explicit.** Do not claim remediation until it is
   independently confirmed. The honest status is the one in §1.

---

## 5. Residual risk, stated plainly

- The credential remains in git history. Anyone with a clone has it. This
  milestone does not change that and does not claim to.
- `v0.1`'s weights encode a memorised prefix of it. Quarantine prevents use; it
  does not unlearn anything. The artifact is preserved *because* its hash is
  pinned by every recorded evaluation, and destroying it would destroy the
  evidence that the contamination happened.
- Until rotation is confirmed, the correct assumption is that the credential is
  live.

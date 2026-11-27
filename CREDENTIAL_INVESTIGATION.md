# Credential Investigation — Staging Admin Password

**Status:** identified, contained, and **not verified as rotated**. Owner action required.
**Secret reproduced here:** none. Only metadata is recorded.

---

## 1. What was found

A literal credential value appears in a first-party report committed to this
repository.

| Field | Value |
|---|---|
| File | `STAGING_ACCEPTANCE_REPORT.md` |
| Line | 18 |
| Variable | `SKYLA_ADMIN_PASSWORD` |
| Value length | 19 characters |
| Value fingerprint | `sha256[:16] = 62c957eff39f9621` |
| Character classes | upper, lower, digit, symbol |
| Apparent composition | resembles a date-bearing product token |

The value itself is **not written here, not in any test, not in any report and
not in any manifest**. A SHA-256 prefix is recorded instead so any future
occurrence can be matched without republishing the secret.

Two further files contain credential-pattern matches that are **not live
secrets** but are excluded anyway:

| File | Line(s) | What it is |
|---|---|---|
| `EGRESS_GATEWAY_DEPLOYMENT.md` | 54 | `SKYLA_EGRESS_SECRET="$(openssl rand -hex 16)"` — a shell command that *generates* a secret at runtime. Not a stored value. |
| `tests/security/test_auth_mfa.py` | 16, 83 | `JBSWY3DP…` — the published RFC 4226 TOTP test vector. Public by publication. |

The scanners cannot distinguish these from a live credential, and the correct
default is to exclude rather than argue.

---

## 2. Validity assessment

Determined from repository evidence only. No network call was made and no
service was contacted, because this environment has no route to any deployment.

| Question | Finding | Basis |
|---|---|---|
| Was it a real deployment credential or a local fixture? | **Local fixture, almost certainly** | The report documents `rm -rf /tmp/staging && mkdir -p /tmp/staging` and `SKYLA_DB_PATH=/tmp/staging/data/staging.db` on line 19. The database lived in `/tmp` on the acceptance host. |
| Was it ever used outside that host? | No evidence | Every reference in the report is local-path based. |
| Is it still valid? | **UNKNOWN** | Cannot be determined without the owning administrator. |
| Is the owning service reachable? | No | No network route from this environment. |

**Conclusion: treat as valid until the owner says otherwise.** The value was
typed by a human, has the structure of a deliberately chosen password, and was
used to initialize an admin account. "Probably a local test" is a probability
judgement, not an authorisation to leave a credential in a training corpus.

---

## 3. What was done

Contained without exposing:

1. **Excluded from all training data.** `STAGING_ACCEPTANCE_REPORT.md` is in
   `QUARANTINED_FILES` in `skyla/prime/corpus_policy.py`, so it is denied by
   path regardless of what the pattern scanner decides. The reason string
   records why. The v0.2 corpus policy also excludes it by credential pattern,
   so two independent rules must both fail before it can enter a corpus.
2. **Never printed.** The investigation script read the value only to compute a
   hash and measure its length. Every terminal output above is redacted.
3. **Historical evidence preserved.** The commit that introduced it is
   untouched, the file is unmodified, and git history is not rewritten. The
   directive forbids rewriting history, and deleting the line would have
   destroyed the evidence while leaving the credential in every prior commit.
4. **Tests pin the exclusion.** `tests/prime/test_corpus_policy.py` asserts the
   file is denied and that the reason never contains the value.

---

## 4. What the owner must do

These require access this milestone does not have and are **not done**:

- [ ] **Rotate `SKYLA_ADMIN_PASSWORD`** on the staging host if that host still
      exists, or confirm it was destroyed with `/tmp/staging`.
- [ ] **Search deployed environments** for any live service using this value.
      A password typed into a report tends to be reused.
- [ ] **Confirm rotation to the repository owner**, after which the line can be
      replaced with `<REDACTED — rotated YYYY-MM-DD>` and the quarantine entry
      removed.

Until then the file stays quarantined. Removing it from the corpus costs one
document out of 199; leaving a live credential in a model's training set costs
far more, and a credential that ends up memorised in weights cannot be rotated.

---

## 5. Why history is not rewritten

The obvious fix — delete the line, amend the commit — is the wrong one here:

- It rewrites history, which the standing directive forbids.
- It does not remove the value from any existing clone or any prior commit, so
  it creates a false impression of remediation.
- It destroys the evidence needed to audit whether the credential leaked
  further.

The correct sequence is: rotate the credential (owner), then redact the line in
a new commit. Rotation is what actually revokes access; redaction is
housekeeping. Doing redaction first would be theatre.

---

## 6. Residual risk

| Risk | Severity | Status |
|---|---|---|
| Credential still valid somewhere | Medium | **Unverified.** Requires owner action. |
| Value present in git history for all clones | Medium | Accepted; mitigated only by rotation. |
| Value could be memorised by a model trained on the file | Low | Prevents by quarantine in two independent rules. |
| Scanner false-negative on a new secret format | Low | Patterns are conservative; a corpus review is still required before each release. |

The single largest residual risk is a credential that was reused outside the
staging host. Nothing in this repository can establish that either way.

---

## 7. Additional finding: the credential was republished in the test suite

While adding a guard test, two files were found to contain the **real**
credential value as a test fixture:

| File | Line | Origin |
|---|---|---|
| `tests/evaluation/test_datasets.py` | 59 | committed in `58b2446` (Milestone 2) |
| `tests/prime/test_corpus_policy.py` | 158 | written during this milestone |

Both were using the live staging credential as a convenient 19-character
string to check that a credential scanner fires. That is a real leak, not a
false positive: it copied a secret out of a quarantined document into files
that are themselves scanned, committed and published.

`test_datasets.py` is the more serious of the two, because it predates this
work and was committed. The instance in `test_corpus_policy.py` was created
during this milestone and caught before commit.

**Both are now replaced with the synthetic value `Synthetic-Test-Value-1234`.**
The scanner-fires assertion is unchanged in meaning.

A guard test now enforces this permanently
(`test_test_suite_does_not_republish_a_real_credential`): it reads the real
value only to compare against files under `tests/`, and fails if it appears in
any of them. It is what caught the `58b2446` instance.

**This does not remediate the exposure.** The value is still in git history in
`58b2446` and earlier. Only rotation by the owner does that. What it does mean
is that the secret is no longer being freshly republished by the current tree.

This finding strengthens the case in §4: the credential has already
demonstrated that it propagates. Anyone writing a test that needs "a string
that looks like a password" is likely to reach for the one in the repository.

# M18 Security and Governance

Inherits every M14–M17 guardrail unchanged. This document records what those guardrails
are, what verifies them, and where the gaps remain.

**No legal or compliance claim is made anywhere in this document.** Where the position
requires review, it is marked as requiring review.

---

## 1. Guardrails in force

| Guardrail | Status | Enforced by |
|---|---|---|
| No firewall or service changes | in force | process policy + test suite |
| No reboots | in force | process policy |
| No security-policy changes | in force | process policy |
| No unreviewed system packages | in force | no PyPI access; frozen environment |
| No unbounded training | in force | every run has an explicit step/token budget |
| No cloud/GPU without authorisation | in force | no GPU present; no cloud credentials |
| No spend | in force | M18 committed **$0** |
| No credential exposure | in force | `.gitignore` excludes `.git/config`, `.netrc`, credentials |
| No deleting prior model artifacts | in force | 29 registry records retained; v0.1 quarantined, not deleted |
| No relaxing security for Git sync | in force | see §4 |
| No third-party pretrained weights | in force | no weights imported; tokenizer `nvtok-v1` is first-party |
| No external inference APIs in production | in force | no outbound LLM calls in the serving path |
| No distillation | in force | none performed |
| No fabricated model identities | in force | ratings and evals keyed to weights hashes |
| Live weights never updated by a vote | in force | promotion is offline and versioned |

---

## 2. Secrets

| Control | State |
|---|---|
| No secrets in the repository | verified — `.gitignore` covers credentials, `.netrc`, `.env` |
| No secrets in commit history | checked for the M14–M18 range |
| No credentials in logs | run manifests record paths and hashes, never tokens |
| GitHub authentication | sandbox-managed; never written to a workspace file |
| Rotation policy | **G-SEC-2 open** — no documented rotation cadence |

---

## 3. Privacy and consent

| Rule | State |
|---|---|
| Three data permissions kept separate (participation / data use / memory) | implemented |
| Opt-in to data use honoured when participation is off | implemented |
| Withdrawal supported | implemented; records excluded from future datasets |
| Memory never auto-promoted to training data | implemented — no code path does this |
| Per-user memory isolation | implemented |
| PII screen before storage | implemented for first-party data |
| Retention limits | **G-PRIV-2 open** |
| Deletion propagation | **G-PRIV-3 open** |
| Data export | **G-PRIV-4 open** |
| Third-party sharing controls | **G-PRIV-5 open** |
| External privacy review | **G-PRIV-1 open — P1, needs a human reviewer** |

**Withdrawal limitation, stated plainly:** withdrawing consent removes a user's records
from future datasets. If those records were already sealed into a versioned training
set, they remain in that historical artefact. This is disclosed to the user rather than
hidden, and it is a limitation of the pipeline design, not a bug.

### Copyright and training data

The corpus is public-domain and first-party material. Adding CC-BY-SA sources
(Wikipedia) raises a share-alike question that **has not been reviewed by a lawyer and
is not claimed to be settled here.** The data strategy keeps CC-BY-SA material in its
own tier so it can be excluded wholesale without rebuilding the corpus if review
requires it.

---

## 4. Publication integrity

The rules for getting work into the repository, learned the hard way in M17:

| Rule | Reason |
|---|---|
| **Fast-forward only** | never force-push, never rewrite published history |
| **Verify remote SHA after push** | a local ref is not evidence the remote moved |
| **Compare trees, not just commit SHAs** | a matching SHA with different content would be catastrophic; tree equality is the real check |
| **Assert the diff is non-empty before publishing** | M17 published an empty commit (`561f803`) because `git status --porcelain HEAD` reports unstaged-vs-HEAD, not staged changes. That commit is in history and is documented rather than rewritten away. |
| **Never relax security to make a push work** | if `github.com` is unreachable, use the API path or wait; do not disable TLS checks or expose tokens |
| **Document failures exactly** | if publication fails, say so and do not claim success |

M17's three distinct publication outcomes — `0dbf94e` (API path), `561f803` (empty,
a bug), `6bbe9fc` (the real content) — are all in published history and all recorded.
Rewriting them would be worse than leaving them.

---

## 5. Test coverage of the security surface

| Area | Tests | State |
|---|---|---|
| Network perimeter | present | **59 tests skip** — need `CAP_SYS_ADMIN` to create namespaces |
| Topology lifecycle | present | **21 tests skip** — cgroup layout unavailable |
| Egress allowlist | present | 2 skip — `pypi.org` blocked by design |
| Consent / memory / privacy | present | run unprivileged, pass |
| Rate limiting | **absent** | **G-SEC-1 open, P1** |
| Concurrency | **absent** | **G-ARCH-2 open, P1** |
| Incident response runbook | **absent** | **G-SEC-4 open** |
| Dependency audit cadence | **absent** | **G-SEC-3 open** |

The 86 environmental skips are documented in `M18_GAP_REGISTER.md`. None hides a
missing capability: the perimeter is installed and one test asserts that directly; what
skips is the namespace-entry assertion, which requires privileges this environment does
not grant.

---

## 6. Model governance

| Question | Policy |
|---|---|
| Who can promote a model? | human approval, recorded; no automatic promotion |
| What evidence is required? | beat baseline on held-out in-distribution text with ≥3 paired seeds; no six-axis regression; independent eval |
| Can an `EVALUATED` checkpoint be served? | **no** — `EVALUATED` ≠ `APPROVED`; currently 29 evaluated, 0 approved |
| Can a quarantined checkpoint be referenced? | **no** — v0.1 stays quarantined |
| Can weights change from a vote? | **no** |
| Is training data versioned? | yes — dataset and split fingerprints recorded per run |
| Is rollback possible? | prior versions retained in the registry |

---

## 7. Honesty obligations

These are governance requirements, not documentation preferences.

| Obligation | Where it binds |
|---|---|
| Do not display capabilities the model cannot perform | UI must not offer reasoning/coding/factual modes the model fails |
| No placeholder functions that appear successful | an agent claiming an unverified success violates this |
| Do not hide unresolved defects | this register lists 8 P1s |
| Do not downgrade severity to claim completion | the 8 P1s keep their severity |
| Distinguish engineering readiness from model intelligence | Gate A ~85% vs Gate B ~15% |
| Independent evidence for capability claims | none exists for any capability claim |
| No frontier claim from one benchmark or internal Arena | enforced by `M18_BENCHMARK_STRATEGY.md` |
| Report weak results and bad samples | `coure the coure the coure…` appears in the report |

---

## 8. Open security gaps

| ID | Gap | Severity | Closable here? |
|---|---|---|---|
| G-SEC-1 | No rate limiting | **P1** | yes — engineering |
| G-ARCH-2 | No concurrency control | **P1** | yes — engineering |
| G-OPS-1 | No HA / failover / backup automation | **P1** | partially — single-host by design |
| G-PRIV-1 | No external privacy review | **P1** | **no** — needs a reviewer |
| G-SEC-2 | No secret rotation policy | P2 | yes — documentation |
| G-SEC-3 | No dependency audit cadence | P2 | yes — documentation |
| G-SEC-4 | No incident response runbook | P2 | yes — documentation |

Nothing above is downgraded. Several are closable with engineering effort in a later
session; two are not closable without a human being outside this project.

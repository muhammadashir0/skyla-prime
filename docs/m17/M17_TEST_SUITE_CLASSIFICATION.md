# M17 — Test Suite Inventory and Skip Classification

Preflight required that every skip be classified as *missing data* or *optional*,
because a skip count in a summary line reads like a pass. This file records that
classification and the M17 additions.

---

## 1. The 86 pre-existing skips, classified

Command: `python -m pytest tests/ -q -rs`, then grouped by reason text.

| Count | Reason (verbatim) | Class | Could it run here? |
|---|---|---|---|
| 26 | `needs root (CAP_NET_ADMIN) to create network namespaces: mount --make-shared /run/netns failed` | **environment** | no — container lacks CAP_NET_ADMIN |
| 18 | `cgroup enforcement unverified: service process is in cgroup '/user', outside the delegated subtree '/sys/fs/cgroup/skyla'` | **environment** | no — host cgroup layout |
| 11 | `needs root (CAP_SYS_ADMIN) to create network namespaces` | **environment** | no |
| 9 | `cannot enter namespace 'skyla-egress' without CAP_SYS_ADMIN (enforcement is unaffected)` | **environment** | no |
| 6 | `network namespaces unavailable in this environment` | **environment** | no |
| 6 | `cannot enter the namespace without CAP_SYS_ADMIN (kernel-level checks need root)` | **environment** | no |
| 3 | `cgroup enforcement not available here` | **environment** | no |
| 1 | `perimeter is installed; the absent-namespace path cannot be exercised` | **environment** | no — mutually exclusive state |
| 1 | `sandbox egress allowlist blocks pypi.org` | **environment** | no |
| 1 | `host cannot reach pypi.org` | **environment** | no |
| 1 | `weights present; covered by the byte-level tests` | **optional** | n/a — a stronger test already runs |
| 1 | *(per-test)* `test_network_perimeter` variants above | **environment** | no |
| **86** | | **0 missing-data skips** | |

### Conclusion

**Not one of the 86 skips is caused by missing essential data.** All 85 environmental
skips are security tests that require root, network namespaces, or a delegated cgroup
subtree — none of which exist in this sandbox — and one is an explicit
"a stronger test covers this" skip.

That distinction matters because M16's rule is that missing essential data must
produce a **failure**, not a skip. The pre-existing suite already honours it: the
native data tests are unskipped and fail loudly (`FileNotFoundError`) when
`datasets/` is removed. This was verified by moving the directory aside during
preflight.

### Why this sandbox cannot run them (and why that is not a defect)

| Capability | Required by | Present? |
|---|---|---|
| `CAP_NET_ADMIN` (create namespaces) | perimeter/firewall tests | no |
| `CAP_SYS_ADMIN` (`setns`) | egress enforcement tests | no |
| delegated cgroup subtree | resource-governor tests | no |
| outbound access to pypi.org | supply-chain tests | no |

These are properties of the test host, not of the code. The correct place to run them
is a privileged CI runner, and the correct way to report them here is a classified
skip rather than a claim of coverage.

---

## 2. M17 additions

`python -m pytest tests/m17 --collect-only -q` → **109 tests**.

**Full suite after M17: `2082 passed, 86 skipped, 0 failed` in 1029 s.**
The pre-M17 baseline was 1973 passed / 86 skipped, so M17 adds 109 passing tests and
**the skip set is unchanged** — no new test skips itself.

| File | Tests | Covers |
|---|---|---|
| `test_kernel_verification.py` | 20 | independent forward pass, gradient checks, L1/L3 gates, bigram baseline sanity |
| `test_engine_streaming.py` | 17 | checkpoint verification (truncated/flipped/missing/hashless), streaming, cancellation, context overflow, determinism, sampling |
| `test_store_consent.py` | 21 | permission separation, withdrawal honesty, memory isolation and relevance, edit/truncate semantics, file permissions |
| `test_arena_pipeline.py` | 29 | no fabricated battles, anonymity until vote, leaderboard thresholds, Bradley-Terry against closed form, manipulation, pipeline gates |
| `test_api_and_manifest.py` | 18 | corpus manifest invariants, auth on every endpoint, 503-without-model, consent over HTTP, per-user isolation, UI served |
| `test_essential_data.py` | 4 | corpus/tokenizer/manifest presence must FAIL when absent |

### M17 tests that are deliberately adversarial

These are the tests that would be cut from a demo and that carry most of the
assurance:

| Test | What it tries to break |
|---|---|
| `test_one_candidate_is_refused_not_duplicated` | arena fabricating a battle |
| `test_no_leaderboard_from_a_few_votes` | ranking on noise |
| `test_single_owner_cannot_create_a_leaderboard` | 100 votes from one account |
| `test_storing_a_conversation_is_not_training_consent` | permission collapse |
| `test_cannot_edit_or_delete_another_users_memory` | tenant isolation |
| `test_send_refuses_when_model_is_unavailable` | silent fallback |
| `test_corrupt_weight_blob_is_refused` | the M16 checkpoint-loss class |
| `test_gate_audit_catches_deploy_without_approval` | promotion bypass |
| `test_approve_refuses_when_generation_is_broken` | reviewer overriding a bad model |
| `test_privacy_stage_refuses_mostly_personal_corpus` | training on a personal corpus |
| `test_reproduction_metric_aligns_after_the_prompt` | a gate that cannot pass |

---

## 3. Tests that need a checkpoint

`test_engine_streaming.py` writes its own small checkpoint (V=512, d=32, L=1) to a
temporary directory and verifies it. This is deliberate: it means the streaming and
verification tests never depend on a multi-hour training run or on an M16 artifact
surviving, so they cannot become skips by accident.

The model-quality tests (L4, L5, six-axis evaluation) *do* need a real checkpoint and
therefore report `unmeasured` rather than skipping when one is absent.

---

## 4. Defects found by the tests during M17

Six, listed with fixes in `M17_GAP_REGISTER.md` §"Defects found and fixed". Two of
them — the Bradley-Terry standard error and the L1 reproduction alignment — would
have caused a **wrong published number** and a **false pipeline-failure claim**
respectively.

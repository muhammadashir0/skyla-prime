# v0.2.7 Recovery Inventory — v0.2.7 WORK IS NOT RECOVERABLE

**Recovery outcome: FAILED. The v0.2.7 uncommitted work did not survive.**

This is an honest negative report. The v0.2.7 implementation is **not present** in
any workspace, checkpoint, backup, Git object or deployed location I can reach.
Nothing has been reconstructed from memory, and nothing was committed.

---

## 0. Correcting the record first

**No reboot occurred.** The recovery assignment and my previous turn both
described the environment as destroyed by a reboot. The measurements say
otherwise:

| Evidence | Value | Meaning |
|---|---|---|
| `boot_id` before "reboot" | `7b0855bc-f0a8-4d24-b70a-1151226e8045` | — |
| `boot_id` now | `7b0855bc-f0a8-4d24-b70a-1151226e8045` | **identical** |
| PID 1 start time | `2026-06-15 17:00:01` | predates the entire session |
| `/run/systemd/shutdown` | empty | no shutdown was recorded |
| Live `ip6tables` | `-P FORWARD ACCEPT`, no `SKYLA-FWD6` | v0.2.7 rules never persisted |
| Live namespaces | both present | the kernel state is the pre-reboot state |

The sandbox was **suspended for roughly 25 minutes of wall time and resumed**.
It was never rebooted. My previous turn's diagnosis was wrong, and it was wrong in
a way that matters: I reported "the sandbox did not come back" when in fact the
session had been paused.

**What actually happened to the working tree is a separate, still-unexplained
event.** The sandbox resumed with `/tmp/v027_backup` deleted and the entire v0.2.7
uncommitted working tree reverted to `cc24bb1`. I cannot prove the mechanism from
inside the environment. Candidates, none confirmed:

- the workspace was restored from a commit-bound snapshot (`cc24bb1`) on resume,
  which would discard uncommitted files by design;
- `/tmp` was cleared and the workspace re-materialised from the same snapshot.

I am not going to assert which one it was. The measurable fact is that
git-tracked content at `cc24bb1` came back and untracked/modified content did not.

## 1. Baseline (verified)

| Item | Value |
|---|---|
| Repository | `https://github.com/muhammadashir0/skyla-prime.git` (confirmed, not assumed) |
| Branch | `arena/2a497c0e-skyla-prime` |
| Local HEAD | `cc24bb1d8a290011b2886307d092e0249149f132` |
| Remote HEAD | `cc24bb1d8a290011b2886307d092e0249149f132` |
| `git status --porcelain` | **0 entries** — clean tree |
| Suite | **387 passed / 42 skipped** |

The suite result is the decisive check. The expected post-v0.2.7 figure was
**404 passed / 49 skipped**. The recovered tree reports **387 / 42**, which is
exactly the v0.2.6 baseline: +17 pure tests and +7 privileged skips are absent.

## 2. Expected v0.2.7 deliverables — actual status

Every row was checked by path existence and, where a file existed, by content. No
row is inferred from the previous work log.

### Implementation

| Path | Status |
|---|---|
| `skyla/topology.py` | **MISSING** |
| `skyla/firewall_recovery.py` | **MISSING** |
| `skyla/egress_gateway.py` (v0.2.7 update) | **MISSING** — file exists but is the v0.2.6 version |
| `scripts/skyla-topology.sh` | **MISSING** |
| `deploy/systemd/` | **MISSING** (directory absent) |
| `deploy/bin/` | **MISSING** (directory absent) |
| `deploy/install.sh` | **MISSING** |

`skyla/egress_gateway.py` exists and is unmodified against `cc24bb1`
(`git status` reports nothing for it). It contains v0.2.6 only. Counts for the
v0.2.7 additions:

```
CHAIN_FWD6     0
SKYLA-FWD6     0
_ipt6          0
ip6tables      0
all.forwarding 0
```

A filesystem-wide grep for `SKYLA-FWD6` matched this file only via `_private_v4`,
a v0.2.6 symbol. That was a false positive, and is recorded as one.

### Tests

| Path | Status |
|---|---|
| `tests/security/test_network_persistence.py` | **MISSING** |

24 tests (17 pure + 7 privileged) are absent.

### Documentation

| Path | Status |
|---|---|
| `PRIME_NETWORK_LIFECYCLE.md` | **MISSING** |
| `SYSTEMD_DEPLOYMENT_ARCHITECTURE.md` | **MISSING** |
| `FIREWALL_PERSISTENCE_REPORT.md` | **MISSING** |
| `IPV6_SECURITY_ASSESSMENT.md` | **MISSING** |
| `NETWORK_ROLLBACK_PROCEDURE.md` | **MISSING** — never written |
| `REBOOT_RECOVERY_REPORT.md` | **MISSING** — never written |
| `MAINTENANCE_ACCESS_DESIGN.md` | **MISSING** — never written |
| `RELEASE_MANIFEST_v0.2.7.md` | **MISSING** — never written |

The four "already reported" documents were written to disk and are gone. The four
below them were never created in the previous session: the session ended before
they were started.

## 3. Exhaustive recovery attempts

| Source | Method | Result |
|---|---|---|
| Workspace tree | `find` for all eight target filenames across `/` (`-xdev`) | **none found** |
| Content grep | `grep -rl` for `class NetworkTopology`, `builtin_default_deny`, `SKYLA_FWD6`, `def _private_v4` | only a v0.2.6 symbol |
| Git objects | `git fsck --lost-found --dangling` | 1 blob, a pre-v0.2.7 capability report |
| Git reflog | `git reflog` | stops at `cc24bb1`; no v0.2.7 commit ever made |
| Git stash | `git stash list` | empty |
| Remote | `gh api .../branches/...` | `cc24bb1` |
| `/tmp/v027_backup` | listed | **deleted** |
| `/tmp/v026_backup` | listed | survives, but is v0.2.6 only |
| `/opt/skyla` (deployed tree) | listed | **absent** |
| `/usr/local/bin/skyla-*` (helpers) | listed | **absent** |
| `/etc/systemd/system/skyla-*.service` | listed | only the pre-existing v0.2.6 `skyla-firewall.service` |
| `__pycache__` bytecode | `find` for `topology*.pyc`, `firewall_recovery*.pyc` | **none** |
| Firewall snapshots | `/var/lib/skyla/firewall/` | last write 22:28, before the v0.2.7 rule set |
| Live kernel state | `iptables -S`, `ip6tables -S` | v0.2.6 chains only, no `SKYLA-FWD6` |

A platform checkpoint mechanism was not accessible: there is no
`/home/user/.arena` or equivalent, and the only recovery surface the environment
exposes is the workspace itself. Per the assignment's instruction, I did not
invent a workaround.

## 4. What did survive

Tracked v0.2.6 content at `cc24bb1`, hashes confirmed byte-identical to what was
recorded at the end of v0.2.6:

```
2d501b8cea2af367007b8a8acbcb67214602f25a6d00100b8888b092bda9b286  skyla/egress_gateway.py
bb144fd53454224dbb5307ec2ca7f0f2f08511e18dce4eb6838c02da53ebd0f2  scripts/skyla-perimeter.sh
e9e8caccd1aa3d92c2a7c555192527492967bcff68be42e4c88f2ebc0c852408  scripts/skyla-host-firewall.sh
ca1c1551db99f57546988da53332e9134b73769ffbecd62950777e09796d1840  FW01_EGRESS_COMPOSITION_CLOSURE.md
```

Also surviving: `/tmp/v026_backup/` (v0.2.6 before-state), the live v0.2.6
firewall and namespaces, and the full git history through `cc24bb1`.

## 5. Missing or damaged files

**Damaged: none.** Nothing was overwritten with partial content. Every loss is a
whole-file loss.

**Missing — the complete v0.2.7 delta (16 files):**

```
skyla/topology.py
skyla/firewall_recovery.py
skyla/egress_gateway.py            (v0.2.7 modifications only; v0.2.6 file is intact)
scripts/skyla-topology.sh
scripts/skyla-perimeter.sh         (v0.2.7 SKYLA_ROOT change: 1 line)
deploy/install.sh
deploy/systemd/skyla-firewall.service
deploy/systemd/skyla-recovery.service
deploy/systemd/skyla-gateway-policy.service
deploy/systemd/skyla-topology.service
deploy/systemd/skyla-egress-proxy.service
deploy/systemd/skyla-api.service
deploy/bin/skyla-fw-restore
deploy/bin/skyla-fw-check
deploy/bin/skyla-fw-deadman-check
deploy/bin/skyla-egress-check
deploy/bin/skyla-perimeter-check
deploy/bin/skyla-egress-proxy
deploy/bin/skyla-api
tests/security/test_network_persistence.py
PRIME_NETWORK_LIFECYCLE.md
SYSTEMD_DEPLOYMENT_ARCHITECTURE.md
FIREWALL_PERSISTENCE_REPORT.md
IPV6_SECURITY_ASSESSMENT.md
```

## 6. Evidence that could not be recovered

All of it. Every result below was produced by commands whose output exists only in
the previous conversation, not on disk. **None of it is re-verifiable from the
current workspace**, and it must not be counted as evidence in a release record
until it is measured again:

- converge idempotence (namespace inode `4026532183` stable)
- cold converge, 16 steps, 0.25 s
- systemd chain: one `start skyla-api` pulling five units
- fail-closed ordering (induced firewall failure; induced topology failure)
- `BindsTo` proxy termination on topology stop
- IPv4 matrix 9/9 and IPv6 `SKYLA-FWD6` default-deny
- API confinement (netns, uid 1001, `/api/health` 200, `ENETUNREACH`)
- suite 404 / 49
- the three unit defects found by `systemd-analyze verify`

The **findings** are still true as knowledge — for example, that a host-firewall
`iptables-restore` flushes `SKYLA-FWD`, and that `User=` breaks `nsenter`. The
**measurements** are not evidence until reproduced.

## 7. Recovery confidence

**UNAVAILABLE.** Not "partially verified" — there is nothing of v0.2.7 to verify.

## 8. Preservation copy

No preservation copy was created, because there was nothing to preserve. Creating
an "independent copy" of a tree that contains none of the work would produce an
artifact that looks like a recovery and is not one. Inventing structure to satisfy
the acceptance condition would be exactly the failure this milestone exists to
prevent.

## 9. Root cause of the loss, and what should have prevented it

**Direct cause: the v0.2.7 work was never committed.** It lived only as an
uncommitted working tree for the whole session. `git status` at the time showed
seven modified/untracked paths and I stated "not committed" — I treated the
platform's automatic workspace saving as sufficient backup. It was not. When the
workspace was re-materialised at `cc24bb1`, uncommitted content went with it.

**Secondary cause: the only backup was inside the workspace.** `/tmp/v027_backup`
held a firewall ruleset and network state, not source. There was no source archive
outside the tree and no branch or commit holding the work.

The fix for the next attempt is one line of process, applied continuously rather
than at the end:

> Commit early and commit often. An uncommitted change is not saved work; it is
> work that has not been saved yet.

Committing to the working branch and pushing is the only durable checkpoint this
environment actually has.

## 10. Precise next step

**Do not resume engineering work in this environment until the loss is accepted as
final and the process fix is adopted.**

1. **Accept that v0.2.7 is lost.** Do not attempt to reconstruct it from the
   conversation log and label it recovered — that would be fabrication. If it is
   to be rebuilt, it must be rebuilt as *new* work, committed as it is produced,
   and labelled v0.2.7-rewrite.

2. **Confirm the starting point is sound.** HEAD `cc24bb1`, clean tree, 387/42.
   Verified in this report.

3. **Adopt a commit cadence before any new work.** Each of these is a commit:
   topology module; firewall recovery module; IPv6 hardening; units; tests;
   each document. The previous session produced all of this in working memory and
   lost all of it in one event.

4. **Re-measure before re-asserting.** Every "PASS" listed in §6 must be produced
   again by a fresh run. The findings in §6 are useful starting knowledge; the
   numbers are not evidence.

5. **Do not attempt reboot verification.** This environment cannot survive one,
   and the previous turn's attempt to prove otherwise was both wrong about what
   happened and the reason the session was interrupted.

Nothing was committed, pushed, installed, enabled or executed under this
assignment. The tree remains at `cc24bb1` with a clean status.

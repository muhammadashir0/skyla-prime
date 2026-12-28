# Boot-time Firewall Writer Audit and Installer Safety

Read-only investigation of the pre-existing firewall service, the behavioural
conflict detector that replaces name matching, and the evidence that the host was
not modified.

---

## 1. Starting state, verified

| Check | Result |
|---|---|
| HEAD at start | `3c71d82` |
| Branch | `arena/2a497c0e-skyla-prime` |
| Working tree | clean |
| Relationship of the three commits | **linear**: `5760167` → `f67b690` → `3c71d82` |
| `5760167` an ancestor of HEAD | **yes** |

The commits the task asked me to reconcile were not in conflict. `f67b690` and
`3c71d82` are Phase 4B *documentation* commits added directly on top of the
Phase 4A tip `5760167`; the reported HEAD `5760167` was simply the pre-Phase-4B
state. No history was rewritten, reset or cleaned.

Checkpoint exported before any source edit to
`/home/user/v027-phase4b-pre-fix/`:

* `0001-…`, `0002-…` — the two doc commits as patches
* `V027_PHASE4B_BLOCKED.md`
* `host-artifacts.sha256` — hashes of the three live host files recorded *before*
  any work, so non-interference can be proven rather than asserted
* `SHA256SUMS` — 4/4 verified

A full-history git bundle was created and verified (`The bundle records a
complete history`) and then removed: it was 56 MB because earlier milestones
committed 28 MB and 24 MB checkpoint tarballs, and the patches already reproduce
the tree exactly. Recorded here rather than left as a silent 108 MB artefact.

---

## 2. The existing firewall service — exact effect

### What it is

```
/etc/systemd/system/skyla-firewall.service            0644 root:root
/etc/systemd/system/multi-user.target.wants/
    skyla-firewall.service -> /etc/systemd/system/skyla-firewall.service
```

```
[Unit]
Description=SKYLA PRIME host egress firewall (default deny)
DefaultDependencies=no
Before=network-pre.target
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/iptables-restore /etc/skyla-firewall.v4
ExecStart=/usr/sbin/ip6tables-restore /etc/skyla-firewall.v6
```

* **No drop-ins** exist (`skyla-firewall.service.d`, `override.conf`, tmpfiles).
* **Enabled and inactive** — has not run since boot.
* Payload generated **2026-11-22 22:37:21**, older than the live ruleset.

### What the payload changes

`iptables-restore` **replaces the entire table** unless `--noflush` is given, and
this unit passes none. It declares `INPUT`, `FORWARD`, `OUTPUT` with policy
`ACCEPT` and defines only `SKYLA-EGRESS`.

| | Live now | After the unit runs |
|---|---|---|
| `FORWARD` policy | **DROP** | **ACCEPT** — fail-open |
| `INPUT` / `OUTPUT` | ACCEPT | ACCEPT |
| `SKYLA-EGRESS` | 14 rules | 11 rules (omits 3 approved egress hosts) |
| `SKYLA-FWD` | **54 rules** | **chain deleted** |
| `SKYLA-GW-IN` | **3 rules** | **chain deleted** |
| `SKYLA-GW-NAT` (nat) | **2 rules** | nat not touched; chain left unreferenced by the v4 filter |
| v6 `SKYLA-EGRESS` | matches | replaced with 3-rule drop-only version |

### Proven, not inferred

Two independent checks, neither of which touched the live host:

1. `iptables-restore --test /etc/skyla-firewall.v4` — payload parses (exit 0).
   Fingerprints before and after were identical
   (`0b8dadb5…b6ac4d` both times), confirming `--test` is non-committing.

2. The payload was applied **inside a throwaway network namespace** built to
   resemble the live shape (`SKYLA-EGRESS` 14 rules, `SKYLA-FWD` 54,
   `SKYLA-GW-IN` 3, `FORWARD` DROP):

   ```
   BEFORE  FORWARD DROP    SKYLA-FWD 55  SKYLA-GW-IN 4
   AFTER   FORWARD ACCEPT  SKYLA-FWD deleted  SKYLA-GW-IN deleted
           SKYLA-EGRESS 15 -> 12
   ```

   The probe namespace was deleted afterwards; the only namespaces now present
   are the two live ones.

This is why "a service that appears active is not enough" matters: the unit is
inactive and *correct right now*, and destructive on the next boot.

---

## 3. Why name matching missed it

The old `check_no_conflicting_units` compared `UNIT_DIR/<name>` for each of the
eight names this installer owns. `skyla-firewall.service` collides with none of
them, so the check reported "no unmanaged units with our names" and the install
proceeded.

The names differ; the ownership claim does not. Both units claim to own the host
firewall.

---

## 4. What replaces it

`skyla/deploy/conflicts.py` classifies **by behaviour**:

| Detected | How |
|---|---|
| `iptables/ip6tables/ebtables/arptables-restore` | direct, including under `-` prefix |
| `--noflush` / `-n` restore | separate reason — still **blocking** |
| `nft -f`, and mutating `nft add/insert/delete/flush/...` | subcommand analysis |
| direct `iptables`/`nft` mutations | flag analysis; `-S`/`-L`/`-C` are read-only |
| `ufw`, `firewall-cmd`, `shorewall` | named managers |
| shell wrappers `sh`/`bash`/`sudo`/`env`/`exec` | unwrapped, then analysed |
| `sh -c '<string>'` | the string is analysed as a command, **not** as a filename |
| referenced scripts | read and analysed, one level deep, recursion-bounded |
| unreadable/absent script with a firewall-ish name | reported as ambiguous |
| binary with a firewall-ish name | reported, never parsed as a script |
| drop-ins under `<unit>.d/` | analysed and attributed to the parent unit |
| enablement state | reported per finding (enabled / disabled / unknown) |

Three deliberate decisions:

1. **`--noflush` is not a pass.** It prevents the whole-table replace, but a
   payload can still redefine our chains or change a builtin policy. Distinct
   reason, still blocking.
2. **Ordering is analysed.** `Before=` our units, `Before=network-pre.target`, or
   `DefaultDependencies=no` places a writer early — it wins the race and our units
   converge against a different ruleset. `After=` our units means it silently
   undoes their work. The finding states which, because the remedies differ.
3. **Unknown is refused.** If `systemctl` is unavailable, enablement cannot be
   determined, so the installer refuses instead of assuming no writer is active.

### Defects found while building it

| Defect | Consequence |
|---|---|
| `sudo iptables -F` missed | wrapper branch stripped every `-` token, deleting the wrapped command's flags and reducing it to a read-only `iptables` |
| `sh script.sh` never inspected | only the first non-flag token was considered |
| comment treated as a command | `# iptables-restore x` reported a conflict |
| `fw` not recognised | unreadable `fw-setup.sh` assumed harmless |
| **`envd.service` false positive** | `/bin/bash -l -c "/usr/bin/envd"` — the token after `-c` was treated as a *file*, so an ELF binary was parsed as shell, producing ~25 imaginary conflicts and making the installer useless |

The last one matters most: a detector that refuses everything is as unusable as
one that refuses nothing, and it would have been reported as "installer refuses
safely" without anyone noticing it refused the wrong things.

---

## 5. Results

### Detector against the live host

```
scanned: 11 units | blocking: 2
  skyla-firewall.service [enabled] firewall-restore (iptables)
  skyla-firewall.service [enabled] firewall-restore (ip6tables)
```

Both flagged as *ordered before the SKYLA units*. Every other unit on the host —
including `envd.service` — is clean.

### Installer refusal

```
!! firewall-writers: units on this host write the firewall ...
   skyla-firewall.service [enabled] (firewall-restore): iptables-restore
   without --noflush replaces the entire table ...
   The installer will not adopt a firewall it did not write.
!! host-firewall: host chains exist with no recorded signature:
   SKYLA-EGRESS, SKYLA-FWD, SKYLA-GW-IN, SKYLA-GW-NAT

exit = 2  (REFUSED)
```

Two independent grounds, both fail-closed.

---

## 6. Tests

`tests/deploy/test_firewall_writer_conflicts.py` — **45 tests**, covering every
case the task listed:

| Case | Tests |
|---|---|
| the existing `skyla-firewall.service` | 4 (text reproduced so the regression is pinned) |
| unrelated unit name invoking `iptables-restore` | 4 |
| indirect shell-script execution | 7 (incl. `-c`, sudo, recursion) |
| nftables restore | 3 |
| `--noflush` with conflicting chains | 3 |
| enabled vs disabled | 3 |
| conflicting drop-ins | 3 |
| unavailable systemd runtime information | 3 |
| harmless unrelated services | 8 |
| installer refusal + non-interference | 5 |
| parsing fidelity | 4 |

One test asserts the conflict check does not modify the fixture: content and
`st_mtime_ns` are compared before and after.

### Mutation testing — proving the tests bite

| Mutation | Failures |
|---|---|
| treat `--noflush` as safe (the exact thing the task forbids) | **3 failed** |
| disable behavioural detection entirely | **23 failed** |

Restored immediately; suite back to 45 passed.

### Suites

| Suite | Result |
|---|---|
| `tests/deploy/` | **102 passed** |
| full suite | **620 passed, 79 skipped** (575 baseline + 45 new) |
| recovery focused as root | 82 passed |
| policy focused as root | 49 passed, 1 skipped |
| `systemd-analyze verify`, 8 units | clean |
| `py_compile`, all changed modules | clean |
| unused imports | none |
| `git diff --check` | clean |

Arithmetic: 575 + 45 = 620 exactly; no test lost.

---

## 7. Host non-interference evidence

| Check | Result |
|---|---|
| host v4 filter | `0b8dadb558a35af0f88e8935da0313aeeba4811194f7f1678a6168c0c4b6ac4d` — **identical** to Phase 3 baseline |
| gateway v4 filter | `0c0e67952ee910098f471a1c1ab6098cf87a61ab258e75c28e651711263c458d` — **identical** |
| host nat | `53f4db0c…` unchanged |
| host v6 | `668ed759…` unchanged |
| namespace identities | `skyla-egress` 4026532183, `skyla-egress-gw` 4026532084 — unchanged |
| `skyla-firewall.service` hash | `ad760df5…` — unchanged |
| `/etc/skyla-firewall.v4` | `2f43ad45…` — unchanged |
| `/etc/skyla-firewall.v6` | `b307b743…` — unchanged |
| that unit's state | still `enabled` / `inactive` — never started, stopped, disabled or edited |
| `/opt/skyla` | absent |
| `skyla` user | absent |
| Phase 4A units installed | none |
| test namespaces leaked | none (2 present = the live ones) |

No reboot, no `systemctl start/enable/disable`, no `daemon-reload`, no firewall
write, no temporary exception.

---

## 8. Commits

| Commit | Content |
|---|---|
| `dc71b1a` | behavioural conflict detector + installer integration |
| `8f1d3bc` | 45 regression tests + 5 detector fixes + regex gap |
| *this commit* | audit document |

---

## 9. Outstanding limitations

1. **Phase 4B remains NOT VERIFIED.** Nothing here is runtime qualification
   under systemd. No service was activated, no reboot occurred, no boot ordering
   was observed.
2. **The host unit is still enabled and still destructive.** I did not disable,
   edit or replace it — that is a host-wide change outside this task's
   authorisation. **Rebooting this host will still fail open.** Recommended fix,
   needing approval: regenerate `/etc/skyla-firewall.v4`/`.v6` from the current
   live ruleset with `iptables-save`, add `--noflush`, and either retire the unit
   or make it converge rather than replace.
3. **The detector is static analysis of unit text.** It cannot see what a
   compiled binary does, and it reads only one level into scripts. Both are
   reported as ambiguous rather than assumed safe, but a determined writer can
   still hide.
4. **`have_systemctl=True` against a nonexistent unit** returns a state of
   `disabled`/`unknown` from `systemctl is-enabled`; the tests assert only that
   the finding is not silently cleared.
5. **The `envd.service` regression depends on the `-c` path.** Other wrapper
   shapes (`xargs sh -c`, `bash -c` with nested quotes) are handled by the same
   branch but have no dedicated fixture.
6. The durable Phase 4A `deploy-tree.tar.gz` still contains 9 `__pycache__`
   entries. Harmless (checksum valid, patches are authoritative) but noted.

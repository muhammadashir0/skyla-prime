# v0.2.7 Phase 4A — Deployment Implementation and Static Verification

**Status: Phase 4A implemented and statically verified. Phase 4B is NOT VERIFIED.**
No service was installed, enabled, started, or run on this host. No reboot was
attempted. Production remains **NO-GO**.

---

## 1. Architecture

Seven components, with the two deliberate departures from the directive's
suggested order explained in `V027_PHASE4_SYSTEMD_ARCHITECTURE.md` §2:

* **Recovery before gateway policy.** A pending transaction's rollback restores a
  snapshot *of the gateway policy*. Resolving it after the policy service had
  converged would give two writers to one chain in a single boot, and the
  rollback would silently discard the policy just installed.
* **Perimeter validation is a gate, not a service.** It is `ExecStartPre=`, so a
  failed boundary prevents API startup rather than coexisting with it.

The startup gate checks five conditions and names each in its output:
`namespace_present`, `namespace_identity`, `gateway_policy`, `perimeter`,
`direct_bypass_blocked`. It composes `Topology.discover()`,
`FirewallPolicy.verify()`, `EgressPerimeter.verify()` and one real connection
attempt from inside the namespace — there is no second implementation of the
boundary.

## 2. Dependency graph

```
skyla-host-baseline ──Requires──▶ skyla-topology
                                        │
                        ┌───────────────┴───────────────┐
                 skyla-recovery                 skyla-gateway-policy
                        └───────────────┬───────────────┘
                                        ▼
                             skyla-egress-proxy
                                        ▼
                                  skyla-api  ◀── BindsTo topology + gateway-policy
                                  ▲
                          skyla-recovery-watchdog.timer
```

`Requires=`+`After=` on every edge; `BindsTo=` only where the dependent must stop
when the required unit disappears (API on topology and gateway policy).
`PartOf=` is used **nowhere** — nothing here should take its dependency down.

A test asserts every `After=` on a project unit is paired with a real dependency,
because ordering alone does not mean the other unit succeeded.

## 3. Units

All eight names from the directive exist and `systemd-analyze verify` is clean
for each (only path-not-executable warnings before installation, which are
expected on a development host).

| Unit | Type | User | Capabilities |
|---|---|---|---|
| `skyla-host-baseline.service` | oneshot | root | NET_ADMIN, NET_RAW |
| `skyla-topology.service` | oneshot | root | NET_ADMIN, SYS_ADMIN, NET_RAW |
| `skyla-recovery.service` | oneshot | root | NET_ADMIN, NET_RAW |
| `skyla-gateway-policy.service` | oneshot | root | NET_ADMIN, NET_RAW |
| `skyla-egress-proxy.service` | exec | root→skyla | none |
| `skyla-api.service` | exec | root→skyla | none |
| `skyla-recovery-watchdog.service` | oneshot | root | NET_ADMIN, NET_RAW |
| `skyla-recovery-watchdog.timer` | timer | — | — |

## 4. Identities and privileges

The measured constraint: `setpriv … ip netns exec` fails with
`Operation not permitted`, because the CAP_SYS_ADMIN-dependent `setns` runs after
the capability is dropped.

Working sequence, verified on this host:

```
ip netns exec skyla-egress setpriv --reuid=skyla --regid=skyla \
    --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs <api>
```

Measured from the resulting process: uid drops, `net:[4026532281]` (the
namespace) is retained, and `CapInh/CapPrm/CapEff/CapBnd/CapAmb` are all
`0000…0`. That process then fails both `ip netns add` (`Operation not
permitted`) and `iptables -S` (`Permission denied`).

`skyla-nsentry` performs this and `exec`s, so systemd's main PID becomes the
unprivileged program and no privileged supervisor survives. The API and proxy
request `CapabilityBoundingSet=` empty and `AmbientCapabilities=` empty: the API
must not inherit what the helper needed.

Service account is created by an explicit `useradd --system`, never by assuming
a UID.

## 5. Persistent layout

| Path | Mode / owner |
|---|---|
| `/opt/skyla/app`, `/opt/skyla/venv` | 0755 root:root |
| `/usr/local/lib/skyla/bin` | 0755 root:root |
| `/etc/skyla` | 0750 root:skyla |
| `/etc/skyla/skyla.conf` | 0640 root:skyla |
| `/etc/skyla/secrets/snapshot.key` | 0600 root:skyla |
| `/var/lib/skyla/data` | 0750 skyla:skyla |
| `/var/lib/skyla/firewall-snapshots` | 0700 root:root |
| `/var/lib/skyla/firewall-transactions` | 0700 root:root |
| `/run/skyla/locks` | 0750 root:skyla |

No `/tmp/env4`, no home directory, no shell profile, no `SKYLA_*` environment
variable for the key (it is `--key-file`, a path). Configuration is one
root-owned file; units set only `SKYLA_CONFIG` and `SKYLA_DB_PATH`.

## 6. Recovery integration

Boot path is `skyla-recovery.service` (oneshot, `Requires=`d by proxy and API),
which runs before any workload. It refuses digest-only snapshots, and fails the
unit if any transaction is corrupt. A missing key fails it explicitly via
`ConditionPathExists=` on the key rather than silently degrading.

The periodic watchdog is **not** the boot protection. `Persistent=` is
deliberately not set, so a missed tick is never reinterpreted as a rollback that
happened. `Watchdog.status()` continues to report `rollback_guaranteed: false`.

## 7. Installer behaviour

Dry-run by default; `--apply` required. Refuses:

* unmanaged units with one of our names (§ verified by test),
* host chains with no recorded signature — **verified against this host: it
  refuses on all four** (`SKYLA-EGRESS`, `SKYLA-FWD`, `SKYLA-GW-IN`,
  `SKYLA-GW-NAT`),
* inventing configuration when `/etc/skyla/skyla.conf` is absent,
* uninstalling without a manifest.

`deploy/record-host-chains.py` is the separate, explicit adoption step; it
requires `--confirm`, refuses to overwrite an existing signature file without
`--overwrite`, and is called by no unit.

The installer never runs `systemctl enable`/`start`; a test asserts those strings
appear only in printed operator instructions.

## 8. Static validation performed

| Check | Result |
|---|---|
| `systemd-analyze verify`, all 8 units | clean (0 unknown keys, 0 cycles with real system units resolvable) |
| `systemd-analyze security` (audit input, not certification) | api 4.2 OK, proxy 4.2 OK, recovery 4.9 OK, watchdog 4.9 OK, topology 5.5 MEDIUM |
| Dependency/ordering inspection | matches §2 |
| Installer dry-run as root | **refused** on ambiguous host firewall (exit 2) |
| Permission/ownership expectations | asserted in tests |
| Package-path validation | 4 referenced paths, all provisioned |
| Service identity | explicit `useradd --system`, no assumed UID |
| API startup gate | refuses live host (policy not converged); refuses on inode mismatch |
| Config validation | unknown keys, relative key paths, missing file all rejected |
| Python static | `py_compile` clean; unused import found and removed |
| Focused deploy tests | **57 passed** |
| Focused recovery as root | **82 passed** |
| Focused policy as root | **49 passed, 1 skipped** |
| Full suite | **575 passed, 79 skipped** |

Baseline before Phase 4A was 518 passed / 79 skipped; +57 new tests, arithmetic
matches, no test lost.

Live firewall verified **unchanged** after all probing:
host `0b8dadb5…b6ac4d`, gateway `0c0e6795…3c458d`, nat `53f4db0c…`, v6
`668ed759…`.

### Defects the static checks caught

1. `StartLimitIntervalSec`/`StartLimitBurst` were in `[Service]`, where systemd
   silently ignores them — the documented restart limits did not exist.
2. A filter-only host-chain scan missed `SKYLA-GW-NAT`, which lives in the nat
   table; it reported the chain "absent" and would have passed over a ruleset it
   never examined.
3. The `proxy` subcommand was referenced by a unit but never registered with
   argparse — the egress proxy would have failed to start.
4. `config_deploy` initially hardcoded `10.213.7.2`, which is not the workload
   address (`10.200.0.2`). Defaults are now imported from the owning modules.

## 9. Commit hashes

| Commit | Content |
|---|---|
| `7ee8c58` | deployment CLI, config loader, host-chain verifier |
| `782fd90` | systemd units, nsentry helper, installer |
| `0a60776` | 57 static tests |
| _this commit_ | architecture doc, Phase 4A report |

## 10. Outstanding limitations

1. **Phase 4B is NOT VERIFIED.** No disposable VM exists in this environment
   (`virsh`, `qemu-system-x86_64`, `vboxmanage`, `multipass`, `vagrant`, `docker`,
   `podman`, `lxc`, `incus` all absent). No install, no activation, no reboot.
2. **Dependency behaviour is untested at runtime.** `BindsTo=` and `Requires=`
   semantics are asserted from unit files only; actual stop propagation has not
   been observed.
3. **`systemd-analyze security` is not certification.** Topology scores 5.5
   MEDIUM for documented reasons (root, CAP_SYS_ADMIN, no `PrivateMounts`); that
   score is expected, not a defect to be optimised away.
4. **Clock discontinuity handling is reasoned, not measured.** The deadline is
   absolute and a backwards step does not extend it, but a VM clock-jump test has
   not been run.
5. **The host firewall remains ambiguous and unadopted.** `skyla-host-baseline`
   verifies; a deliberate signature must be recorded by an administrator before
   any deployment can pass. The live chains contain rules this project would not
   write (a `--dport 22` ACCEPT, an ACCEPT to `169.254.169.254`), which is exactly
   why they are not adopted automatically.
6. **Installer has never completed a real install**, only dry runs. Its venv,
   useradd and copy steps are unexercised.
7. **No uninstaller run.** Manifest-driven removal is asserted by test, not
   observed.
8. **Production remains NO-GO.** Registry unchanged: 156 records, 134 PASS /
   3 FAIL / 19 NOT VERIFIED.

---

## Phase 4B — NOT VERIFIED

Not performed, for the reason in §10.1. Every runtime claim — real start
ordering, dependency failure propagation, privilege separation observed under
systemd, watchdog behaviour, clock-change handling, `boot_id` evidence and
post-reboot packet enforcement — is **NOT VERIFIED** and must not be inferred
from anything above. Static analysis proves the files parse and contain the
intended directives; it proves nothing about what a running system does with
them.

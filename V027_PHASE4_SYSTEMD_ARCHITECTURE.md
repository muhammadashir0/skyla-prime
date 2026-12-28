# v0.2.7 Phase 4 — systemd Deployment and Lifecycle Architecture (4A)

Static design and verification only. **Nothing in this document is deployed to
the current host.** Runtime and reboot qualification (4B) requires a disposable
VM, which this environment does not have; see §11.

---

## 1. Preconditions and what changed

Phase 3 follow-up (`3eb90b4`) was completed first, because two of its findings
directly shape the units:

* The policy lock moved to `/run/skyla/locks` (root-owned 0750, group `skyla`).
  A unit that runs as the service user therefore needs `Group=skyla`, and
  `/run/skyla` must be created by provisioning, not by `RuntimeDirectory=` on one
  service — several services share it.
* Production recovery now **requires** an HMAC-authenticated snapshot. The boot
  path must refuse to activate workloads when the key is unavailable, rather than
  degrading to digest-only.

Validated environment: `systemd 252 (252.39-1~deb12u2)`, cgroup v2 unified
hierarchy, `iptables v1.8.9 (nf_tables)`, kernel `6.1.158+`.

---

## 2. Components and the order they must start

The implemented components, and what each actually needs:

| # | Unit | What it does | Needs |
|---|---|---|---|
| 1 | `skyla-host-baseline.service` | **Verifies** the host firewall chains; never writes them | ambiguous chains resolved by signature, or it fails |
| 2 | `skyla-topology.service` | `Topology().converge()` — namespaces, veths, addresses, routes | `CAP_NET_ADMIN`, root |
| 3 | `skyla-recovery.service` | Resolves pending/expired transactions **before** any workload | root, HMAC key, validated snapshots |
| 4 | `skyla-gateway-policy.service` | `FirewallPolicy().converge()` in the gateway namespace | `CAP_NET_ADMIN`, lock in `/run/skyla/locks` |
| 5 | `skyla-egress-proxy.service` | The allowlisting proxy, inside the gateway namespace | network only |
| 6 | `skyla-api.service` | API, inside the workload namespace, unprivileged | namespace + verified perimeter |
| 7 | `skyla-recovery-watchdog.service` + `.timer` | Periodic dead-man sweep | root, HMAC key |

### Deviation from the directive's suggested order, and why

The directive lists *"gateway firewall policy establishment (4)"* before
*"pending recovery transaction inspection (3)"*. **This document reverses them**,
and the reversal is deliberate:

A pending transaction means a previous policy change was never confirmed. Its
rollback restores a snapshot **of the gateway policy**. Resolving that after the
policy service has already converged would mean the policy service installs a
policy, and then recovery immediately overwrites it with an older one — two
writers to the same chain in the same boot, with the second silently discarding
the first's work.

Recovery therefore runs *before* the policy service, and the policy service
depends on it. This satisfies the directive's actual requirement ("recovery is
resolved before API traffic is permitted") more strictly than its suggested
ordering does.

**Second deviation:** the directive's step 6 is "API perimeter validation".
That is not a separate long-running service — it is a check. It runs as an
`ExecStartPre=` on `skyla-api.service` so that a failed boundary prevents the API
from starting at all, rather than being a service that can be "up" while the API
is also up.

### The startup gate, measured

`skyla-deploy perimeter` checks five conditions and reports each by name:

| Condition | Source |
|---|---|
| `namespace_present` | `Topology.discover()` |
| `namespace_identity` | recorded inodes vs live `/var/run/netns/<ns>` inode |
| `gateway_policy` | `FirewallPolicy.verify()` |
| `perimeter` | `EgressPerimeter.verify()` |
| `direct_bypass_blocked` | a real connection attempt from inside the namespace |

It contains no policy logic of its own; it composes the existing checks so there
is no second, weaker definition of "the boundary is intact".

Run against the live host with correct recorded inodes:

```
exit=1
direct_bypass_blocked      ok=True
gateway_policy             ok=False     <- policy not converged; gate refuses
namespace_identity         ok=True
namespace_present          ok=True
perimeter                  ok=True
```

and with a deliberately wrong inode (namespace substitution):

```
identity ok: False   expected 999999   actual 4026532183
exit=1
```

The identity check matters because a namespace can be destroyed and recreated
under the same name with a different inode; a gate that only checks the name
would accept a substitute.

---

## 3. Dependency graph

```
                        skyla-host-baseline.service
                                    │  (Requires= + After=)
                        skyla-topology.service
                          │                 │
        (Requires=+After=)│                 │(Requires=+After=)
                          ▼                 ▼
              skyla-recovery.service   skyla-gateway-policy.service
                          │                 │
                          └────────┬────────┘
                                   │ (Requires= + After=)
                                   ▼
                        skyla-egress-proxy.service
                                   │ (Requires= + After=, BindsTo= on topology)
                                   ▼
                            skyla-api.service
                                   ▲
                                   │ (BindsTo= topology/service-policy)
                        skyla-recovery-watchdog.service
                            ▲
                            │ (timer)
                        skyla-recovery-watchdog.timer
```

### Directive-by-directive rationale

| Directive | Where used | Why the exact semantics are needed |
|---|---|---|
| `Requires=` | topology→baseline, policy/recovery→topology, proxy→policy+recovery, api→proxy | stopping the required unit **stops the requiring one**. Ordering alone would let the API keep running with no boundary. |
| `After=` | every edge above | ordering only. Always paired with `Requires=`, because `After=` alone is not a dependency and does not imply the other unit succeeded. |
| `BindsTo=` | api→topology, api→gateway-policy | stronger than `Requires=`: the dependent stops if the required unit **disappears into a failed state or is stopped**, not only on an explicit stop. Used where "the boundary no longer exists" must mean "the API must not run". |
| `PartOf=` | watchdog→(none), policy→(none) | deliberately **not** used. `PartOf=` propagates stop/restart to the listed unit; nothing here should take its dependency down with it. Adding it would be decoration. |
| `Before=` | baseline→topology | not needed in the other direction; `After=` on each dependent expresses the same ordering and is easier to audit. |

`Wants=` (not `Requires=`) is used for the watchdog timer from
`multi-user.target`: a watchdog that fails to start must be visible as a failure,
but must not prevent the API from running on a host where the operator has
deliberately not installed a key. The watchdog's own absence is reported by
`skyla-recovery-watchdog.service` failing to start and by the `status()`
`rollback_guaranteed: false` output — it is never silently treated as "rollback
available".

---

## 4. Namespace entry and privilege drop

This is the sequence the directive warns about, and it was validated
empirically on this host before being written into a unit.

### The ordering that does **not** work

```
setpriv --reuid=1000 ... ip netns exec <ns> ...
→ setting the network namespace "privtest" failed: Operation not permitted
```

`ip netns exec` needs `CAP_SYS_ADMIN`. Dropping privileges first removes the
capability that entering the namespace requires.

### The ordering that works, and was measured

```
ip netns exec <ns> \
  setpriv --reuid=skyla --regid=skyla --clear-groups \
          --inh-caps=-all --bounding-set=-all --no-new-privs \
  <command>
```

Measured from inside the resulting process:

```
uid=1000(node) gid=1000(node)
net:[4026532281]              <- the namespace, not the host's 4026531840
CapInh: 0000...0
CapPrm: 0000...0
CapEff: 0000...0
CapBnd: 0000...0
CapAmb: 0000...0
```

and the dropped process cannot change the network:

```
ip netns add shouldfail  -> mount --make-shared /run/netns failed: Operation not permitted
iptables -S              -> Could not fetch rule set generation id: Permission denied
```

So the process keeps *membership* of the namespace while holding **zero**
capabilities and being unable to alter any firewall state. That is the intended
boundary: the namespace is a container it lives in, not a privilege it holds.

### How this appears in the unit

`skyla-api.service` does **not** use `User=skyla` with namespace entry in
`ExecStart=`. It uses:

```
User=root
ExecStart=/usr/local/lib/skyla/bin/skyla-nsentry --netns skyla-egress \
          --uid skyla -- /opt/skyla/venv/bin/python -m skyla.api.app
```

`skyla-nsentry` (a small helper, §5) performs `ip netns exec` then
`exec`s `setpriv`. `exec` replaces the process, so there is no privileged parent
left behind supervising the API: systemd's main PID becomes the unprivileged API
process. `NotifyAccess`/`Type=exec` is used so systemd tracks the right process
after the exec.

The earlier `User=` workaround is **not** copied. It failed for a specific
reason: `User=` is applied by systemd before `ExecStart`, which removes
`CAP_SYS_ADMIN` before the namespace can be entered. The helper exists precisely
because of that ordering.

### Why a helper rather than `PermissionsStartOnly=`

`PermissionsStartOnly=` would let `ExecStartPre` run as root and `ExecStart` as
the user, but the namespace entry must happen in the *same* process that becomes
the API — entering a namespace in a pre-start process changes only that process.
The helper is the narrowest thing that can do it.

---

## 5. Service identities

| Unit | User | Capabilities | Rationale |
|---|---|---|---|
| `skyla-host-baseline` | `root` | `CAP_NET_ADMIN` | must read host rulesets |
| `skyla-topology` | `root` | `CAP_NET_ADMIN`, `CAP_SYS_ADMIN` | creates namespaces and veths |
| `skyla-recovery` | `root` | `CAP_NET_ADMIN` | restores policy |
| `skyla-gateway-policy` | `root` | `CAP_NET_ADMIN` | writes the gateway ruleset |
| `skyla-egress-proxy` | `skyla` (via nsentry) | none | network only |
| `skyla-api` | `skyla` (via nsentry) | none | app only |
| `skyla-recovery-watchdog` | `root` | `CAP_NET_ADMIN` | must be able to roll back |

Group `skyla` on every unit that touches the lock directory, so the 0750/0640
lock model works as designed.

The API and proxy are the only long-running unprivileged processes. The
privileged units are `Type=oneshot` and exit — they do not linger with
capabilities held.

---

## 6. Persistent layout

Nothing may depend on `/tmp/env4`, a home directory, or an interactive shell.

| Purpose | Path | Mode / owner |
|---|---|---|
| Application source | `/opt/skyla/app` | `0755 root:root` |
| Python environment | `/opt/skyla/venv` | `0755 root:root` |
| Entry helpers | `/usr/local/lib/skyla/bin` | `0755 root:root` |
| Configuration | `/etc/skyla/skyla.conf` | `0640 root:skyla` |
| HMAC key | `/etc/skyla/secrets/snapshot.key` | `0600 root:skyla`, dir `0700` |
| Persistent database | `/var/lib/skyla/data` | `0750 skyla:skyla` |
| Recovery snapshots | `/var/lib/skyla/firewall-snapshots` | `0700 root:root` |
| Transaction state | `/var/lib/skyla/firewall-transactions` | `0700 root:root` |
| Lock files | `/run/skyla/locks` | `0750 root:skyla` |
| Runtime namespace refs | `/run/netns` | `0755 root:root` (kernel/iproute2) |
| Logs | journald | n/a |

Service user creation is explicit and idempotent (`systemd-sysusers` drop-in
`/usr/lib/sysusers.d/skyla.conf`), **not** a hardcoded UID. The previous
deployment assumed uid 1001; this one creates or reuses a named account and never
assumes a number.

---

## 7. Recovery before workload startup

`skyla-recovery.service` implements, as an `ExecStart` that must exit 0:

1. Establish the restrictive baseline (policy `DROP` before anything else).
2. Discover pending transactions (`TransactionStore.pending()`).
3. Validate each snapshot: schema, digest, **and HMAC** (`require_hmac=True`).
4. Check backend, scope and namespace inode compatibility.
5. Resolve pending/expired transactions (`Watchdog.run()`).
6. Re-read kernel state and verify.
7. Exit non-zero on any unresolved problem.

`skyla-egress-proxy.service` and `skyla-api.service` both `Requires=` this unit.
If a snapshot is invalid or cannot be authenticated, the recovery unit fails,
and systemd does not start the proxy or the API. That is the required behaviour:
*restricted and requiring intervention*, not *started anyway*.

The periodic watchdog is **not** the boot path. A timer that fires every minute
cannot protect a boot that takes ten seconds, so the boot-time check is a
separate one-shot service. The directive explicitly warns against relying on the
timer alone; this design does not.

---

## 8. Watchdog integration

| Behaviour | Decision |
|---|---|
| Initial start | one-shot sweep at boot, via `skyla-recovery.service` |
| Periodic | `OnUnitActiveSec=60s`, `AccuracySec=5s` |
| Process restart | `Restart=on-failure`, `RestartSec=15s`, bounded by `StartLimitBurst=5` per `StartLimitIntervalSec=300` |
| Recovery timeout | `TimeoutStartSec=120s`; a sweep that hangs is killed and counted as failure |
| Duplicate execution | prevented by the transaction lock; a second sweep blocks or fails, and the state transition is the gate so a duplicate cannot double-roll-back (tested in Phase 3) |
| Persistent metadata | `/var/lib/skyla/firewall-transactions`, survives restart (tested) |
| Failure reporting | non-zero exit → unit failed → visible in `systemctl status`; no silent success |
| Missed execution | **not** treated as success. `Watchdog.status()` reports `rollback_guaranteed: false`; nothing infers a rollback that did not happen |
| Clock discontinuity | the deadline is absolute; a backwards step does not extend it. If continuity cannot be established, the conservative outcome is that `skyla-recovery.service` refuses activation until policy state is verified |

Survival across reboot requires both units enabled; that claim is **NOT
VERIFIED** until 4B.

---

## 9. systemd hardening, per unit

Applied only where compatible. Each omission is a decision, not an oversight.

| Setting | oneshot root units | proxy / api |
|---|---|---|
| `NoNewPrivileges=` | `yes` | `yes` |
| `CapabilityBoundingSet=` | `CAP_NET_ADMIN` (+`CAP_SYS_ADMIN` for topology) | **empty** |
| `AmbientCapabilities=` | same as bounding | **none** — the API must not inherit the helper's needs |
| `ProtectSystem=strict` | yes | yes |
| `ProtectHome=yes` | yes | yes |
| `PrivateTmp=yes` | yes | yes |
| `PrivateDevices=yes` | yes | yes |
| `ProtectKernelTunables=` | **no for topology** (it sets per-namespace sysctls) | `yes` |
| `RestrictAddressFamilies=` | omitted for root units that manipulate links | `AF_INET AF_INET6 AF_UNIX AF_NETLINK` |
| `RestrictSUIDSGID=yes` | yes | yes |
| `LockPersonality=yes` | yes | yes |
| `MemoryMax=` / `TasksMax=` | modest | `MemoryMax=1G`, `TasksMax=256` |
| `KillMode=` | `control-group` | `control-group` (no process may escape the cgroup) |
| `TimeoutStopSec=` | 30s | 60s |
| `Restart=` | `no` (oneshots) | `on-failure`, bounded |

Two deliberate omissions:

* `ProtectKernelTunables=yes` is **not** used for `skyla-topology`, which sets
  `net.ipv6.conf.all.disable_ipv6` **inside** the namespaces it creates. Masking
  `/proc/sys` would break the IPv6 decision from Phase 2.
* `RestrictAddressFamilies=` is **not** applied to root units that create veth
  pairs, which need `AF_NETLINK` and packet sockets.

`systemd-analyze security` output is recorded as an audit input, not a
certificate; it scores many directives that are irrelevant to a `Type=oneshot`
root unit.

Existing cgroup resource controls (`skyla/execution/cgroups.py`, delegating
`/sys/fs/cgroup/skyla`) are preserved: services run in their own slices, and the
delegated subtree remains the place workload cgroups are created.

---

## 10. Host firewall: deliberate non-adoption

The four host chains (`SKYLA-EGRESS`, `SKYLA-FWD`, `SKYLA-GW-IN`,
`SKYLA-GW-NAT`) remain **ambiguous**. No unit writes them.

`skyla-host-baseline.service` **verifies** and never modifies:

* If a chain matches a signature recorded in `/etc/skyla/host-chains.sig`, it is
  adopted for *verification only*, and the unit reports success.
* If it does not match, or no signature exists, the unit **fails** with an
  explicit message naming the chain and the mismatch. The deployment stops.

Migration is a **separate, explicit procedure** (§ installer) that requires an
administrator to record signatures deliberately. It is never automatic, and it is
never part of `install`.

Phase 2's policy manager remains the way to *write* a gateway policy; no unit in
this deployment writes the host ruleset.

---

## 11. Phase 4B status

**No disposable VM is available in this environment.** Verified absent: `virsh`,
`qemu-system-x86_64`, `vboxmanage`, `multipass`, `vagrant`, `docker`, `podman`,
`lxc`, `incus`. The current host is the Arena workspace and is explicitly not
disposable.

Therefore:

* Phase 4A is implemented and statically verified.
* **Phase 4B is NOT VERIFIED.** No installation was performed, no unit was
  activated, no service was started, no reboot was attempted.
* Every claim that would require a running systemd deployment — real start
  ordering, dependency failure, privilege separation at runtime, watchdog
  behaviour, reboot persistence — is recorded as NOT VERIFIED and must not be
  inferred from the static checks.

`systemd-analyze verify` parses and checks units; it does not prove they start,
and it is not treated as runtime evidence.

### What static verification actually caught

| Finding | Consequence if shipped |
|---|---|
| `StartLimitIntervalSec`/`StartLimitBurst` in `[Service]` | systemd ignores them there; the restart limits documented here would not have existed |
| `SKYLA-GW-NAT` missed by a filter-only scan | the chain lives in the nat table; it was reported "absent" and a modified chain would have passed |
| `proxy` subcommand unregistered | the egress-proxy unit would have failed to start with an argparse error |

All three were found by the checks, not by reading the files.

# V027 — Network Lifecycle Rewrite: Design

**Phase 0 deliverable. Nothing here is implemented yet.**

This document is the architecture audit and design for the v0.2.7 network lifecycle
rewrite. All findings below were measured on the live host at `cc24bb1` during
this phase; none are carried over from the lost session. Where a value is quoted,
the command that produced it is named.

---

## 0. Scope and provenance

The previous v0.2.7 implementation was lost uncommitted. This is a **new** effort.
Prior findings were used only as hypotheses to re-test — several were confirmed,
one important claim did not survive checking (§3.4), and one previous assertion
was found to be simply wrong (§3.3).

**Baseline verified independently this phase:**

| Fact | Expected | Measured | Status |
|---|---|---|---|
| HEAD | `cc24bb1` | `cc24bb1d8a290011b2886307d092e0249149f132` | PASS |
| Branch | clean tree | `arena/2a497c0e-skyla-prime` + 1 untracked doc | PASS (see §10) |
| Remote | `muhammadashir0/skyla-prime` | `https://github.com/muhammadashir0/skyla-prime.git` | PASS |
| Remote HEAD | `cc24bb1` | `cc24bb1` | PASS |
| Suite | 387 passed / 42 skipped | 387 passed / 42 skipped | PASS |

## 1. Existing architecture (as measured)

### 1.1 Components

| File | Lines | Role |
|---|---|---|
| `skyla/perimeter.py` | 616 | Builds both namespaces, veths, routes, in-namespace rules |
| `skyla/egress_gateway.py` | 350 | Host `FORWARD`/`INPUT` policy + NAT for gateway traffic |
| `skyla/egress.py` | 579 | The proxy: policies, authorisation, audit |
| `skyla/egress_client.py` | 270 | Client factory; `is_namespaced()`, `route_confirmation()` |
| `skyla/netguard.py` | 177 | SSRF vetting; `validate_url()` |
| `scripts/skyla-perimeter.sh` | 156 | Operator entry: `setup`, `verify`, `proxy`, `proxy-ns` |
| `scripts/skyla-host-firewall.sh` | 308 | `SKYLA-EGRESS`: apply / persist / rollback / verify |

### 1.2 Topology

```
host (e2b.local)
├── sk999dg   10.201.0.1/30  ──┐
├── skyla-egress-gw  (netns)   │
│   ├── sk999dgp 10.201.0.2/30 ┘
│   ├── sk999dw  10.200.0.1/30 ──┐  proxy binds 10.200.0.1:8155
└── skyla-egress     (netns)     │
    └── sk999dwp 10.200.0.2/30 ──┘  API binds 10.200.0.2:8080
```

Workload routing table contains **one** route: `10.200.0.1/32`. No default route.

### 1.3 Firewall ownership — three independent domains

This is the central architectural fact, and the one the previous session's
post-mortem identified as the cause of a silent outage:

| Domain | Table/chain | Owner | Scope |
|---|---|---|---|
| 1. Host own traffic | `filter/SKYLA-EGRESS`, jumped from `OUTPUT` | `scripts/skyla-host-firewall.sh` | Host processes |
| 2. Gateway-forwarded | `filter/SKYLA-FWD`, `filter/SKYLA-GW-IN`, `nat/SKYLA-GW-NAT` | `skyla/egress_gateway.py` | Traffic from the gw ns |
| 3. Gateway-internal | `filter/FORWARD` in the **gw namespace**, anonymous rules | `skyla/perimeter.py` | gw ns → workload ns |

Domains 1 and 2 live in the **host** netfilter instance. Domain 3 lives inside the
gateway namespace, which has its own netfilter instance entirely.

`iptables-restore` operates per table. Restoring a v0.4 snapshot replaces the whole
`filter` table and therefore deletes domain 2 — but *not* domain 3, which is in a
different namespace and invisible to a host-level restore. Any recovery design
must treat these three domains as separately owned, snapshotted and restored.

## 2. Invariants that must survive the rewrite

1. The workload namespace has **no default route**. Isolation is the routing table.
2. The host `OUTPUT` policy is never relaxed to make egress work.
3. The proxy runs **inside** the gateway namespace (closes FW-01), never on the host.
4. Gateway → host-service traffic is blocked by `SKYLA-GW-IN` (`FORWARD` never sees it).
5. No chain may contain an unconstrained `ACCEPT` above its terminal `DROP`.
6. Every policy's `verify()` reads back **live kernel state**, never a config file.

## 3. Defects found during this audit

### 3.1 `perimeter.py` `create()` is not idempotent — CONFIRMED

`EgressPerimeter.create()` carries the comment *"Idempotent: an existing namespace
is reused only if it is ours and clean"* and then immediately calls
`self.destroy(quiet=True)` on the next line (perimeter.py:203). It is a **rebuild**,
not a convergence. Calling it on a live deployment destroys the namespaces the
running API depends on.

### 3.2 Gateway-namespace rules are anonymous appends — CONFIRMED

Measured inside `skyla-egress-gw`:

```
-P FORWARD ACCEPT
-A FORWARD -i sk999dw -o sk999dgp -p tcp --dport 8155 -j ACCEPT
-A FORWARD -i sk999dgp -o sk999dw -m state --state RELATED,ESTABLISHED -j ACCEPT
-A FORWARD -j DROP
```

There is no owned chain and no `-C` check before `-A`, so re-running appends a
second copy of each rule. The `DROP` is therefore preceded by duplicates after a
rebuild. Ownership must move to a named chain so convergence is checkable.

### 3.3 The gateway `FORWARD` policy is `ACCEPT` — CONFIRMED

`-P FORWARD ACCEPT` with three rules and a terminal `DROP` after them. Correct
today, but fail-**open** if the chain is ever flushed or partially applied: the
first two rules are permits and the third is the DROP, so an interrupted build
leaves the namespace forwarding freely to anywhere it can route. The policy must
be `DROP` with jumps into owned chains.

### 3.4 The IPv6 claim that did not survive checking — CORRECTED

The previous session's record states *"IPv6 forwarding is enabled"*. Measured now:

```
net.ipv6.conf.all.forwarding     = 0
ip6tables -P FORWARD             = ACCEPT
ip6tables -P INPUT               = ACCEPT
SKYLA rules in ip6tables         = 5, all in OUTPUT
net.ipv6.conf.all.disable_ipv6   = 0   (host)
IPv6 addresses on host           = 3
```

**v6 forwarding is 0, not 1.** The correction matters because it changes the risk
statement: the v6 `FORWARD` path is not currently live, so there is no active leak.
What exists is a **latent fail-open**: a single sysctl (`all.forwarding=1`, which
any container runtime or VPN may set) turns a namespace's traffic into unfiltered
v6 transit, because the v6 `FORWARD` policy is `ACCEPT` with no rules behind it.

The in-namespace situation is genuinely safe today and only by construction:

| Namespace | `disable_ipv6` | v6 addresses | v6 routes |
|---|---|---|---|
| `skyla-egress` | 1 | 0 | 0 |
| `skyla-egress-gw` | 1 | 0 | 0 |

### 3.5 `AF_INET6` sockets are still permitted — CONFIRMED

`disable_ipv6=1` does not prevent socket creation inside the namespace; only
binding an address fails. So "IPv6 is disabled" must be read as "IPv6 has no
usable path", which is the claim that must actually be tested.

## 4. Proposed topology and ownership

Topology is **unchanged**. The rewrite changes *ownership and lifecycle*, not the
address plan — changing a working boundary for cosmetic reasons would invalidate
every existing measurement.

Ownership becomes explicit and complete:

| Chain | Namespace | Owner module | Policy |
|---|---|---|---|
| `SKYLA-EGRESS` | host | `firewall_policy.py` | OUTPUT deny-by-default |
| `SKYLA-FWD` | host | `firewall_policy.py` | FORWARD deny-by-default |
| `SKYLA-GW-IN` | host | `firewall_policy.py` | INPUT for gw subnet |
| `SKYLA-GW-NAT` | host (nat) | `firewall_policy.py` | egress masquerade |
| `SKYLA-GWFWD` | **gw ns** | `topology.py` | gw ns forwarding, **new** |

`SKYLA-GWFWD` is new: it moves the gateway's anonymous rules into an owned chain
so that §3.2 and §3.3 are fixed by construction — idempotent, verifiable, and
fail-closed (`FORWARD` policy `DROP`).

## 5. Firewall restoration and ordering

Three domains, three snapshots, one restore sequence:

1. Restore **host** tables (`filter`, `nat`, `mangle`) from a digest-verified snapshot.
2. Re-apply **domain 2** (`egress_gateway`) — because step 1 deletes it.
3. Re-apply **domain 3** inside the gateway namespace — because it is only valid
   while the namespace exists, and a fresh namespace has none.

Step 2 after step 1 is an ordering requirement, not a convenience: it is exactly
the failure the previous session hit, where the API stayed healthy while every
request hung.

Restoration accepts only a snapshot whose SHA-256 matches the recorded digest,
whose ruleset is fail-closed, and whose chain set matches the expected schema
version. No valid snapshot ⇒ built-in default-deny. **`ACCEPT` is never a fallback.**

## 6. IPv4 and IPv6 policy

**IPv4** — unchanged semantics, expressed as explicit chains with `DROP` policies
rather than `ACCEPT`-with-a-tail-DROP.

**IPv6** — strategy B: no routing in restricted namespaces, plus explicit
`ip6tables` default-deny so the boundary does not rest on a sysctl being 0.

| Layer | Control |
|---|---|
| 1 | no v6 address in either namespace ⇒ no source address |
| 2 | no v6 route ⇒ no next hop |
| 3 | `ip6tables -P FORWARD/INPUT DROP` + owned chains ⇒ blocked even if 1–2 regress |
| 4 | `net.ipv6.conf.all.forwarding=0` asserted, not assumed |

Tests must prove each layer independently, and must include IPv4-mapped
(`::ffff:0:0/96`) and link-local (`fe80::/10`) destinations.

## 7. Systemd dependency graph

```
skyla-firewall.service        (restore host tables + verify)
        │
        ├── skyla-recovery.service   (snapshot/dead-man check, oneshot)
        │
        v
skyla-gateway-policy.service  (domains 2 and 3; re-applies what step 1 deleted)
        │
        v
skyla-topology.service        (namespaces, veths, routes, gw-ns chains)
        │
        v
skyla-egress-proxy.service    (BindsTo=topology; binds 10.200.0.1:8155)
        │
        v
skyla-api.service             (in-namespace preflight, then unprivileged exec)
```

**Ordering rule:** `After=` for sequence, `Requires=` for propagation. Neither is
sufficient alone and the design uses both deliberately. `BindsTo=` on the proxy
prevents a process being stranded in a deleted namespace.

**Dependency inversion to avoid:** `skyla-gateway-policy` must run *after*
`skyla-firewall` (it repairs what the restore deletes) but its policy must be
present *before* the proxy starts. Its position in the graph encodes that.

## 8. Privilege separation

Namespace entry requires `CAP_SYS_ADMIN`; the workload must not have it. The
transition is:

```
root → nsenter --net=/var/run/netns/skyla-egress → setpriv --reuid=1001
     --regid=1001 --clear-groups --inh-caps=-all --bounding-set=-all → app
```

This matches the model already documented in `EGRESS_GATEWAY_DEPLOYMENT.md`, which
is the authority rather than a new invention.

**`User=` is not used, and the reason is mechanical, not stylistic:** `User=`
drops privileges *before* `ExecStart`, so `nsenter` runs without `CAP_SYS_ADMIN`
and fails with `Operation not permitted`. The previous session hit this; it will be
re-verified in Phase 4 rather than copied.

Confinement must be proven by **observed state** — netns inode, uid, visible
interfaces — not by environment variables. `skyla/egress_client.is_namespaced()`
already performs this check and must be reused, not reimplemented.

## 9. Failure and rollback behaviour

| Failure | Required behaviour |
|---|---|
| Firewall restore fails | Unit fails; every dependent unit refuses to start |
| Snapshot absent/corrupt | Built-in default-deny installed; failure reported |
| Topology converge fails | Proxy and API do not start |
| Topology stopped | Proxy stopped via `BindsTo`; no stranded process |
| Proxy crashes | Restarted; API does not silently degrade |
| Namespace torn down under a live process | Teardown terminates members first (exists, keep) |
| Any policy chain missing/reordered | `verify()` fails closed |

A rollback restores a **verified snapshot** or the built-in default-deny. Removing
the policy is never a recovery strategy.

## 10. Test plan

| Phase | Unprivileged | Privileged (isolated) | Never here |
|---|---|---|---|
| 1 topology | state-diff logic, no-op detection | **isolated test namespace pair** `skyla-test-*`; cold build; repair; teardown | — |
| 2 policy | ruleset-shape assertions | kernel behaviour in isolated ns | host rule changes |
| 3 recovery | digest/schema/validation, mutation tests | restore into isolated ns, inspect rules | host restore |
| 4 systemd | unit-file parsing, graph assertions, `systemd-analyze verify` | **disposable VM only** | install/enable on this host |
| 5 docs | — | — | — |

**Isolation rule for this phase onward:** privileged tests create
`skyla-test-*` namespaces and chains only, and remove only what they created. They
never touch `skyla-egress`, `skyla-egress-gw`, `SKYLA-EGRESS`, `SKYLA-FWD`,
`SKYLA-GW-IN`, `SKYLA-GW-NAT`, or any default policy on the working host.

## 11. Environment limitations

| Capability | Status | Consequence |
|---|---|---|
| Root + netns + iptables | available | kernel tests feasible in isolated ns |
| `systemd-analyze verify` | available | unit files validated statically |
| systemd runtime (PID 1) | available | **must not be used** for new units |
| Disposable VM for systemd/reboot | **absent** | systemd lifecycle, reboot persistence = **NOT VERIFIED** |
| Second host | **absent** | cross-host verification = **NOT VERIFIED** |
| External review | **absent** | = not performed |

Phase 4 unit files will be committed and statically verified. Their runtime
behaviour, and all reboot persistence, remain **NOT VERIFIED** until a disposable
VM exists. This is a hard boundary, not a scheduling preference.

## 12. Phase plan and commit points

| Phase | Increment | Commit point |
|---|---|---|
| 0 | this document | **now** |
| 1 | `skyla/topology.py` + tests | after focused tests pass |
| 2 | `skyla/firewall_policy.py` (v4+v6 explicit) + matrix tests | after tests pass |
| 3 | `skyla/firewall_recovery.py` + mutation tests | after tests pass |
| 4 | `deploy/systemd/*`, `deploy/bin/*` + static tests | after `systemd-analyze verify` |
| 5 | eight documents + manifest | after review |

Each increment is committed on its own, with its tests, before the next begins.

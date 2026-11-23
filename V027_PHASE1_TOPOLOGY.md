# v0.2.7 Phase 1 — Idempotent Topology Lifecycle

**Deliverable:** `skyla/topology.py` + `tests/security/test_topology_lifecycle.py`.
No existing source file was modified.

## 1. What this replaces

`perimeter.py:203` calls `destroy()` immediately after a comment claiming an
existing namespace is reused. It is a rebuild, not a convergence: on a live
deployment it tears down the namespaces a running service depends on. That
behaviour is correct for a one-time deploy and wrong for anything that restarts.

`Topology` converges instead. `perimeter.py` is left untouched and remains the
authoritative cold-deploy builder.

## 2. Separation of responsibilities

| Concern | Mechanism |
|---|---|
| Discovery | `discover()` reads `ip -j` output every call; nothing cached |
| Ownership | In-kernel `ifalias` marker `skyla-owned:v027` |
| Convergence | `_plan()` (pure) then `_apply()` — create only what is absent |
| Verification | `TopologyState.complete` + explicit `problems` / `foreign` |
| Teardown | `teardown()` removes only marked resources; reports the rest |

Each is separately testable: `_plan()` is pure, and discovery takes injectable
kernel output.

## 3. The address plan is imported, not restated

`topology.py` imports `_WL_IP`, `_GW_SIDE_OF_WL`, `_HOST_SIDE_OF_GW`,
`_GW_SIDE_OF_HOST`, `_PREFIX`, `_DEFAULT_NS`, `_GATEWAY_NS` from `perimeter.py`.
A second copy would drift, and a drifted address plan is a silently different
boundary. Namespaces and addresses are constructor parameters so tests can build
a uniquely named topology without touching the live one.

## 4. Ownership: why not the name

A namespace called `skyla-egress` proves nothing. Measured: a freshly created
namespace with a SKYLA-looking name carries no marker at all. Adopting by name
would put SKYLA's addresses and routes on a resource someone else created.

The marker is `IFLA_IFALIAS` on each veth end:

- it lives in the kernel,
- it is readable through `ip -j link show`,
- it survives a move into a network namespace **if set after the move**.

A link with the expected name but an empty or different alias is classified
`foreign`, and convergence **refuses** rather than adopting it. Teardown
preserves it.

## 5. Bugs found while building this

All four were found by the kernel integration tests, not by the mocked ones.
This is the argument for testing against a real kernel even when the logic is
unit-testable.

### 5.1 `ifalias` is cleared by a namespace move — but only in one direction

Measured: set the alias on the host end, then move the *peer*; the moved end has
no alias (`GONE`). Setting the alias **after** moving persists on both ends.
The first implementation marked before moving, so every created link was
immediately classified foreign and convergence could never succeed.

### 5.2 `ip -j link show` and `ip -j addr show` are not interchangeable

- `addr show` carries `addr_info`, and **omits** `ifalias`.
- `link show` carries `ifalias`, and **omits** `addr_info`.

Discovery initially used only `addr show` (to fix a different bug where
addresses read as unset) and silently lost the alias. Both commands are now
issued and the results merged. This is documented at the call site because it
looks like redundant I/O and is not.

### 5.3 veth ends were placed in the wrong namespaces

`_create_veth(link, peer, peer_ns, link_ns)` took four positional strings two of
which were namespace names. The workload peer was moved into the *gateway*
namespace. The signature was changed to `(peer, peer_ns, link, link_ns)` so a
call reads as "peer into peer_ns" and the transposition is no longer expressible.

### 5.4 A default route satisfied the "route to the gateway" check

The check was `any(gateway_address in route)`. That accepts
`default via <gateway>`, which is the opposite of what the topology enforces: a
workload default route sends *all* traffic to the gateway, not just its subnet.
A leaking namespace was reported healthy. The check now requires the route's
*destination* to be the gateway address, and a default route is reported
separately as a leak. Any `via <gateway>` route is excluded by construction.

Conversely, the mocked fixture only modelled `ip ... del`. Convergence could
report success while building nothing, so the mocked layer agreed with any
sequencing bug — the same failure mode that hid bugs 5.2 and 5.3. It now models
`netns add`, `link add`, `link set … netns`, `alias`, `addr add` and `route add`,
including the alias-cleared-by-move quirk.

### 5.5 Teardown treated absence of evidence as evidence of ownership

This is the most serious defect found in Phase 1, and it was found by reading
the code after the tests were green, not by a test.

`teardown()` skipped a namespace only when it found an interface with an
unexpected alias. If the expected interface was **absent entirely**, the check
was skipped and the namespace was deleted. A namespace that merely collides by
name — containing no interface of ours — was destroyed. Demonstrated: two
unowned namespaces removed.

Two things were wrong. First, ownership requires *positive* evidence; the
absence of a contrary signal is not evidence. Second, the audit checked only the
two interface names we expect, so an interface somebody else added inside the
namespace (`intruder`) was invisible and would have been destroyed with it.

Teardown now enumerates every interface in the namespace and refuses to delete
it unless every one of them carries the marker. Regression tests exist at both
levels and were mutation-checked: disabling the guard makes
`test_teardown_will_not_delete_a_namespace_with_no_marker` fail. The real-kernel
test builds a colliding namespace containing an unmarked `someoneelse` dummy and
asserts it survives.

### 5.6 IPv6 link-local masqueraded as "the address"

When an interface has no IPv4 address it still has `fe80::…`. The first version
fell back to any address family, so a flushed interface reported a link-local as
its configured address — making a broken link look healthy and making the repair
path unreachable. Discovery now accepts IPv4 only.

## 6. What is verified, and how

| Claim | Verified by | Environment |
|---|---|---|
| Cold build from empty | `test_kernel_cold_build_from_empty` | real kernel, isolated ns |
| Repeat converge is a true no-op | `test_kernel_repeat_converge_preserves_namespace_identity` | real kernel |
| Namespace identity stable | inode compared before/after | real kernel |
| Partial repair touches only the defect | `test_kernel_partial_repair_creates_only_the_missing_resource` | real kernel |
| Foreign link refused and preserved | `test_kernel_foreign_link_is_refused_and_preserved` | real kernel |
| Default route removed | `test_kernel_default_route_is_removed_and_reported` | real kernel |
| Teardown clears owned topology | `test_kernel_teardown_removes_owned_and_reports_clean` | real kernel |
| Teardown preserves bystanders | `test_kernel_teardown_preserves_unrelated_namespace` | real kernel |
| Default route not read as gateway route | `test_kernel_default_route_is_not_mistaken_for_the_gateway_route` | real kernel |
| Partial setup failure recorded, recoverable | 3 mocked tests, scenario F | any |
| Teardown refuses unprovable ownership | 3 mocked + 1 kernel test | any / real kernel |
| Teardown refuses a namespace with a foreign interface | 1 mocked test | any |
| Marker survives the move | `test_kernel_ownership_marker_survives_namespace_move` | real kernel |
| Discovery classification | 9 mocked tests | any |
| Refusal semantics | 3 mocked tests | any |
| Default route is a leak | 2 mocked + 1 kernel test | any / real kernel |

Verification does not rely on exit codes alone: `complete` is computed from parsed
kernel state, and the teardown post-condition re-reads the kernel rather than
trusting the deletion commands.

## 7. Isolation discipline

Kernel tests use namespaces `skyla-test-*` and links `skt*` in CIDRs
`10.202.0.0/30` / `10.203.0.0/30`, deliberately outside the live plan
(`10.200.0.0/14`, `10.201.0.0/16`) so an accidental overlap would be obvious.
The fixture asserts on teardown that it leaked nothing. Verified after a full
run: 0 remaining test namespaces, 0 remaining test links.

The live topology was confirmed unchanged throughout (inodes `4026532183` /
`4026532084` before and after).

## 8. Not verified

| Item | Status |
|---|---|
| Convergence under systemd | **NOT VERIFIED** — no disposable VM |
| Behaviour across reboot | **NOT VERIFIED** — same reason |
| Concurrent convergence | **NOT TESTED** — no locking; the caller is expected to be a serialised oneshot. A second concurrent converge would race on veth creation. |
| Gateway netfilter ownership | out of scope — Phase 2. The gateway `FORWARD` policy is still `ACCEPT` with a tail `DROP`; **convergence does not fix it and does not claim to**. |
| Unusual kernel/iproute2 versions | **NOT VERIFIED** — one kernel (6.1.158+), one iproute2 (1.8.9/nf_tables) |

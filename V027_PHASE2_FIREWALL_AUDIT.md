# v0.2.7 Phase 2 — Firewall Policy Audit

Status: audit committed **before** implementation, as required.
Every finding below was re-derived from the current code and read-only inspection
of the live kernel on this host. Where a previous audit's description did not
survive re-checking, that is stated.

## 1. Environment

| Property | Value |
|---|---|
| `iptables --version` | `iptables v1.8.9 (nf_tables)` |
| `ip6tables --version` | `ip6tables v1.8.9 (nf_tables)` |
| `iptables-legacy` | present, same 1.8.9 |
| native `nft` binary | **absent** |
| Netfilter backend in use | nf_tables, reached through the iptables compatibility layer |

The `nft` CLI being absent is not a gap for this phase: no design here depends on
it. It does mean the compatibility layer is not merely the preferred path but the
only one, and mixing `iptables-legacy` with `iptables-nft` on the same host would
produce two disjoint rulesets that each report success. See §7.

## 2. Current live state (read-only)

Host `filter`:

```
-P INPUT ACCEPT      -P FORWARD DROP      -P OUTPUT ACCEPT
-N SKYLA-EGRESS, SKYLA-FWD, SKYLA-GW-IN
-A INPUT  -j SKYLA-GW-IN
-A FORWARD -j SKYLA-FWD
-A OUTPUT -j SKYLA-EGRESS
```

Host `nat`: `POSTROUTING -j SKYLA-GW-NAT`, `SKYLA-GW-NAT -s 10.201.0.0/30 -o eth0 -j MASQUERADE`.
Host `ip6tables`: `OUTPUT -j SKYLA-EGRESS` containing `-o lo ACCEPT`,
`RELATED,ESTABLISHED ACCEPT`, then `DROP`. **`FORWARD` policy is ACCEPT with no
rules.**

Gateway namespace `skyla-egress-gw` (`filter`, no `nat` rules, no v6 rules):

```
-P INPUT ACCEPT      -P FORWARD ACCEPT      -P OUTPUT ACCEPT
-A FORWARD -i sk999dw  -o sk999dgp -p tcp --dport 8155 -j ACCEPT
-A FORWARD -i sk999dgp -o sk999dw  -m state --state RELATED,ESTABLISHED -j ACCEPT
-A FORWARD -j DROP
```

Workload namespace `skyla-egress`: all three policies `ACCEPT`, no rules.
Gateway `ip_forward=1`, v6 forwarding `0`; workload `ip_forward=0`.

## 3. Packet-flow map

Netfilter is **per network namespace**. The host's `SKYLA-*` chains and the
gateway namespace's `FORWARD` rules are separate rulesets that never see each
other's packets.

| # | Path | Netfilter ns | Table/hook | Locally generated? | Expected | Actual (this host) |
|---|---|---|---|---|---|---|
| 1 | workload `10.200.0.2` → proxy `10.200.0.1:8155` | gateway ns | filter/FORWARD | forwarded | permit | permitted by rule 1 |
| 2 | proxy → upstream internet | **host** | filter/OUTPUT | **locally generated** | permit only allowlisted | permitted by `SKYLA-EGRESS` |
| 3 | workload → internet without the proxy | gateway ns | filter/FORWARD | forwarded | deny | denied by terminal DROP — **but see finding B** |
| 4 | gateway ns → internet bypassing the proxy | gateway ns | filter/FORWARD + host OUTPUT | forwarded + locally generated | deny | denied only by the gateway terminal DROP |
| 5 | return traffic for 1 | gateway ns | filter/FORWARD | forwarded | permit established | permitted |
| 6 | DNS from gateway ns | gateway ns `OUTPUT` then host `FORWARD` | both | locally generated, then forwarded | named resolvers only | restricted by `SKYLA-FWD` |
| 7 | IPv4 throughout | — | — | — | as above | as above |
| 8 | IPv6 from either namespace | both namespaces | filter/FORWARD | — | no path | `disable_ipv6=1` plus v6 forwarding 0 |
| 9 | IPv4-mapped IPv6 (`::ffff:a.b.c.d`) | — | — | — | no bypass | **NOT VERIFIED** — v6 stack absent in the namespaces |
| 10 | link-local `169.254.0.0/16` | host + gateway | filter/FORWARD, OUTPUT | both | deny | host `SKYLA-FWD`/`SKYLA-EGRESS` drop metadata |
| 11 | namespace → foreign private networks | gateway | filter/FORWARD | forwarded | deny | host `SKYLA-FWD` drops RFC1918 |
| 12 | loopback and `169.254.169.254` | both | filter/OUTPUT, FORWARD | both | loopback permitted, metadata denied | as designed |

### The correction that matters (finding D)

The previous audit's framing — "the gateway's FORWARD policy is the security
boundary" — is **incomplete**, and the completion changes the design.

Per `skyla/egress_gateway.py` (docstring and `_uplink()`), and confirmed against
the live ruleset, **the egress proxy runs inside the gateway namespace**. Its
upstream connections are therefore *locally generated* in that namespace and
traverse `OUTPUT` there, then arrive on the host as FORWARD only because the
gateway namespace is itself reached over a veth. The host-side `SKYLA-EGRESS`
chain on `OUTPUT` governs genuinely host-local processes; it does not govern the
proxy.

Consequence: a policy manager that only hardens the gateway `FORWARD` chain
would leave path 2, the one path that carries actual internet traffic, untouched.
Paths 1, 3, 4 and 5 are the *only* ones the gateway `FORWARD` chain controls.

**This is why Phase 2C must evaluate OUTPUT separately rather than assuming
FORWARD is the boundary.**

## 4. Findings re-validated

### A. Anonymous gateway forwarding rules — CONFIRMED

`perimeter.py:286-294` appends three rules directly to the **built-in**
`FORWARD` chain with `iptables -A`, no `-C` pre-check, no comment, no chain of
its own. Re-running `create()` appends a second and third copy. Live state shows
exactly one copy of each, consistent with a single `create()` since the last
rebuild. There is no ownership record: any of these rules is
indistinguishable from a rule an administrator added by hand.

### B. Permissive gateway FORWARD policy — CONFIRMED

`-P FORWARD ACCEPT` with a trailing `-A FORWARD -j DROP`. Security depends
entirely on the third rule existing and being last. `iptables -F FORWARD` leaves
`ACCEPT`. So does deleting the DROP rule alone. So does any rule inserted before
it. Measured on the live host, and reproduced in an isolated namespace in §8.

### C. IPv6 — CONFIRMED, with one correction to the previous wording

The gateway namespace has **no IPv6 rules at all** and `-P FORWARD ACCEPT`.
There is no dedicated SKYLA v6 policy anywhere in the gateway.

The previous audit described "ACCEPT default FORWARD policy without a dedicated
IPv6 policy" as latent. That is right, but the accurate mechanism is worth
stating precisely: the reason it is currently unexploitable is
`net.ipv6.conf.all.disable_ipv6=1` **inside the two namespaces** — not the host
sysctl, which was previously recorded as forwarding `0` and is still `0`. Both
protections are sysctls. Neither is a firewall rule. Either one being flipped
restores the hole, and a namespace recreated without `disable_ipv6=1` gets a
link-local address and an ACCEPT-permissive FORWARD policy at once.

### D. Traffic-hook ownership — CONFIRMED and material

See §3. The proxy is in the gateway namespace; its upstream traffic is not
governed by the gateway's FORWARD chain.

## 5. Existing chain inventory

| Chain | Where | Owner (by code) | Identity marker |
|---|---|---|---|
| `SKYLA-EGRESS` | host filter | `scripts/skyla-host-firewall.sh` | **none** |
| `SKYLA-FWD` | host filter | `egress_gateway.py` | **none** |
| `SKYLA-GW-IN` | host filter | `egress_gateway.py` | **none** |
| `SKYLA-GW-NAT` | host nat | `egress_gateway.py` | **none** |
| *(none)* | gateway filter | `perimeter.py` | **none — built-in chain** |

No chain carries an ownership comment. `SKYLA-GW-NAT` is additionally
**misnamed**: it is installed in the *host* nat table and has nothing to do with
the gateway namespace.

## 6. Defects this phase must not expand

| # | Defect | Location | Phase 2 treatment |
|---|---|---|---|
| 1 | `create()` calls `destroy()` | `perimeter.py:203` | Phase 1 already avoided it; unchanged here |
| 2 | Anonymous built-in-chain rules, no dedup | `perimeter.py:286-294` | **In scope.** Replaced by an owned chain |
| 3 | ACCEPT default with trailing DROP | gateway ns | **In scope.** Policy becomes DROP |
| 4 | No IPv6 policy in gateway | gateway ns | **In scope.** Explicit decision required |
| 5 | Host chains have no identity marker | scripts/egress_gateway | **Out of scope for changes** — host policy is not modified this phase; noted for Phase 3 |

## 7. Backend coexistence

`iptables-nft` and `iptables-legacy` maintain separate rulesets. On a host where
the active rules arrived through one backend, authoring through the other
succeeds, reports zero, and enforces nothing. **Not hypothetical**: both binaries
are installed here (with the `e1000`-style name overridden by the container
entrypoint), and `iptables-legacy -S` shows a different, empty ruleset.

Design consequence: the policy manager must record and verify **which backend**
it is talking to, and must read back through the same backend it wrote through.
Verification that only inspects its own process's exit codes cannot detect this.

## 8. Measured behaviour in an isolated namespace

Performed in throwaway namespaces `pf2c`/`pf2r`/`pf2s` on `10.241.0.0/30` and
`10.242.0.0/30`, on this host, with the live topology untouched.

| Step | Result |
|---|---|
| client → server, no firewall, `ip_forward=1` | connected |
| set router `-P FORWARD DROP` | **connection blocked** (timeout) |
| add `-A FORWARD -i <in> -o <out> -p tcp --dport 9000 -j ACCEPT` + established return | connected |
| counters | `policy DROP 3 packets`; ACCEPT rule `4 packets`, return rule `3 packets` |

This establishes that real packet testing is possible in isolation on this host,
which is the prerequisite for Phase 2F. A rule listing alone was not treated as
evidence: the same three tests report reachability *and* kernel counters.

## 9. Design decisions taken from this audit

1. **Own chains only.** SKYLA policy lives in `SKYLA2-*` chains owned by
   `firewall_policy.py`, reached by exactly one jump each. No rule is ever
   appended to a built-in chain except that single, verifiable jump.
2. **Comments as the ownership record**, schema `skyla:v027:<role>:<scope>:<gen>`,
   verified on read-back.
3. **Restrictive baseline before dependent rules.** `-P FORWARD DROP` is set
   before any ACCEPT rule is installed, so an interrupted application is
   restrictive, never permissive.
4. **IPv6: option B**, explicit disable-in-namespace *plus* an explicit
   ACCEPT-free v6 policy where a v6 stack exists. Not a bare reliance on the
   sysctl — the sysctl is verified, and the absence of v6 rules is itself
   treated as a verification failure rather than as implicit safety.
5. **Host chains are read-only this phase.** Their missing identity markers are
   recorded for Phase 3, not retrofitted silently.

## 10. Not verified in this audit

- IPv4-mapped IPv6 behaviour (no v6 stack inside either namespace).
- Behaviour on a host whose active backend is legacy.
- Any host other than this one.

---

# Implementation notes (added with the implementation commit)

## Ownership model as built

| Concern | Mechanism |
|---|---|
| Chain identity | Every rule in an owned chain carries `skyla:v027:<role>:<hook>:v027` |
| Hook identity | Exactly one commented jump per hook; duplicates detected by marker |
| Proof of ownership | Marker on rules; **or** marker on the jump when the chain is empty |
| Ambiguity | A chain with our name but no marker, or a foreign marker, is `ambiguous` → refuse |
| Foreign rules | Never deleted; reported; an ACCEPT in the parent hook fails verification |

The "jump as secondary proof" rule exists for recoverability, and it was added
because the opposite behaviour was measured: after `iptables -F SKYLA2-GW-FWD`,
ownership read `ambiguous` forever, so the policy could never be restored. A
fail-closed design that cannot recover is a different outage, not a safer one.

## Rule order is the policy

Ordering is not incidental. Two orderings were wrong in the first draft and both
were caught by real packet tests, not by inspection:

1. **Private-space DROP before the relay permit.** Production's relay
   destination is `10.201.0.1`, inside `10.0.0.0/8`. The relay was silently
   killed while the policy "verified" clean. Permits now precede the private
   drops, and the relay rule can be pinned to its exact destination.
2. **Private-space DROP before the return path.** Replies to the workload
   (`10.200.0.2`) also match `-d 10.0.0.0/8`. The connection appeared accepted
   and carried nothing. An explicit per-address ACCEPT now precedes the drops;
   `iptables` cannot express "10.0.0.0/8 except this address" in one rule
   (measured: `multiple -d flags not allowed`).

Both were invisible to a mocked test and to a rule listing. Only sending a real
packet and watching it fail exposed them.

## Fail-closed behaviour after each partial application

`-P <hook> DROP` is applied first, before any chain exists or any ACCEPT is
installed. Therefore:

| Interruption point | Resulting state | Traffic |
|---|---|---|
| Before step 1 | policy as found | **unchanged** — nothing was done |
| After step 1 (DROP set) | restrictive, no chains | denied |
| After chain creation, before populate | empty chain, jump absent | denied by policy |
| After populate, before jump | rules present, unreachable | denied by policy |
| After jump | complete | permitted exactly as declared |
| Flush of an owned chain | empty chain, jump intact | denied by policy |
| Deletion of the terminal DROP | rules truncated | denied by policy |
| Policy set back to ACCEPT | permissive *unless* the chain terminates in DROP | denied by chain |

The last two rows are the point of two independent mechanisms: neither the
policy nor the chain's terminal rule alone is sufficient, and losing either one
still denies. The old design had only the terminal rule.

## IPv6 — option B, verified

`disable_ipv6=1` inside the managed namespace, **and** `verify()` fails when it
is not set. The audit's objection was that the previous design relied on a sysctl
while treating the absence of v6 rules as safety; the module now treats an
unset sysctl as a verification failure rather than a green result.

## Concurrency

One lock per (namespace, uid), held across discovery, baseline, population, jump
installation and verification. `LockedOut` is raised rather than waiting, so a
second applier fails loudly instead of interleaving `-F` with `-A`.

Per-uid rather than a global path: a root-run test previously left a root-owned
lock file that an unprivileged run could not open, making the same suite pass as
one user and fail as the other. Two uids cannot both be authorised to manage one
namespace's policy anyway.

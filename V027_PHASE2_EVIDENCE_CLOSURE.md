# v0.2.7 Phase 2 — Evidence Closure

Precondition for Phase 3. Items A–D from the Phase 3 directive, resolved against
actual kernel behaviour on this host rather than by re-reading the Phase 2 report.

Captured 2026-11-23T08:11Z · kernel `6.1.158+` · host `e2b.local`.

---

## A. Fingerprint correction

The Phase 2 report quoted abbreviated prefixes (`0b8dadb558a35af0`, 16 hex
characters) and called three regions "byte-identical". That was enough to detect
a change but not enough to be evidence of no change: a 16-character prefix is a
64-bit comparison, and the report never stated the exact command, the table, or
the backend for each line. Corrected below with full digests and explicit scope.

### Backend identity — the thing Phase 2 previously got wrong

| Binary | Path | Reports |
|---|---|---|
| `iptables` | `/usr/sbin/iptables` → `/etc/alternatives/iptables` | v1.8.9 (**nf_tables**) |
| `ip6tables` | `/usr/sbin/ip6tables` | v1.8.9 (**nf_tables**) |
| `iptables-nft` | `/usr/sbin/iptables-nft` | v1.8.9 (nf_tables) |
| `iptables-legacy` | `/usr/sbin/iptables-legacy` → `xtables-legacy-multi` | v1.8.9 (**legacy**) |
| `ip6tables-legacy` | `/usr/sbin/ip6tables-legacy` | v1.8.9 (legacy) |
| native `nft` CLI | — | **NOT INSTALLED** |
| `/proc/net/nf_tables` | — | **ABSENT** (no kernel introspection path) |

Correction to the Phase 2 audit: it stated "`iptables --version` / `ip6tables
--version` → nf_tables" and listed `iptables-legacy` as "present, same 1.8.9" but
never recorded that **the legacy backend has its own live tables**. It does:
`iptables -S` prints `# Warning: iptables-legacy tables present, use
iptables-legacy to see them`. Those tables are separate and are *not* the active
policy.

A second correction: Phase 2 wrote "`command -v iptables` → not installed" in one
draft because the sandbox PATH lacks `/usr/sbin`. Reported here from resolved
absolute paths only.

### Full digests

| Scope | Exact command | Backend | Table | SHA-256 |
|---|---|---|---|---|
| Host IPv4 | `iptables -S` | nf_tables | filter | `0b8dadb558a35af0f88e8935da0313aeeba4811194f7f1678a6168c0c4b6ac4d` |
| Host IPv4 | `iptables -t nat -S` | nf_tables | nat | `53f4db0c5278089b9cd6edd8f9853d8a9f2bc9aeb9ccad43a3d9d96bbf464a55` |
| Host IPv4 | `iptables -t mangle -S` | nf_tables | mangle | `623c6ed9997e81741bfb4c2445d8def04716fe5d8f71febce805dea81e10d153` |
| Host IPv6 | `ip6tables -S` | nf_tables | filter | `668ed759180ef314dbc7f6daef18a2f63f48dcc30860aadad01c7eafb1328c42` |
| Host IPv6 | `ip6tables -t nat -S` | nf_tables | nat | `c575f960647a176d5f2595ecf1fce50e6f8b4aff748e1ec68a4c20efebdc3128` |
| Host IPv4 | `iptables-legacy -S` | **legacy** | filter | `a84f78f9ef50af084003d51d1863a852618c8cda6edb98181c7e30a3b1516836` |
| Host IPv6 | `ip6tables-legacy -S` | **legacy** | filter | `a84f78f9ef50af084003d51d1863a852618c8cda6edb98181c7e30a3b1516836` |
| netns `skyla-egress-gw` | `ip netns exec skyla-egress-gw iptables -S` | nf_tables | filter | `0c0e67952ee910098f471a1c1ab6098cf87a61ab258e75c28e651711263c458d` |
| netns `skyla-egress-gw` | `ip netns exec skyla-egress-gw iptables -t nat -S` | nf_tables | nat | `c575f960647a176d5f2595ecf1fce50e6f8b4aff748e1ec68a4c20efebdc3128` |
| netns `skyla-egress-gw` | `ip netns exec skyla-egress-gw iptables -t mangle -S` | nf_tables | mangle | `623c6ed9997e81741bfb4c2445d8def04716fe5d8f71febce805dea81e10d153` |
| netns `skyla-egress-gw` | `ip netns exec skyla-egress-gw ip6tables -S` | nf_tables | filter | `a84f78f9ef50af084003d51d1863a852618c8cda6edb98181c7e30a3b1516836` |
| netns `skyla-egress` | `ip netns exec skyla-egress iptables -S` | nf_tables | filter | `a84f78f9ef50af084003d51d1863a852618c8cda6edb98181c7e30a3b1516836` |

Namespace identity: `skyla-egress` inode `4026532183`, `skyla-egress-gw` inode
`4026532084`.

### What these digests actually mean

Several regions share a digest, and that is a **finding, not a coincidence**:

* `a84f78f9…` is the digest of *three* distinct rulesets: legacy v4 filter,
  legacy v6 filter, gateway v6 filter, and the workload namespace's filter.
  All four are the identical string `-P INPUT ACCEPT / -P FORWARD ACCEPT /
  -P OUTPUT ACCEPT`. Equal digests therefore prove *equality with each other*,
  not that each was separately inspected.
* `c575f960…` and `623c6ed9…` likewise repeat, because those tables are empty
  and print only their policy lines.

Conclusion: **`iptables -S` alone cannot prove "nothing changed" for a table that
was already at its default.** The Phase 2 claim of byte-identical state is
accurate but weaker than it read. A snapshot with real evidence value must record
the parsed structure and per-chain policies, not only a digest of the text.

### Determinism

`iptables -S` read three times: identical. `iptables -S -v` **includes packet
counters** (`-c 56576 5573445`) and is therefore non-deterministic; it must never
be used for a fingerprint. Recorded because it is an easy mistake to make.

---

## B. Concurrency lock review — a real defect, fixed in `646a668`

Phase 2 keyed the lock on `(namespace, euid)`:
`/tmp/skyla-fwpol-<ns>-<euid>.lock`.

**That was wrong.** Two different users took two *different* locks for the *same*
namespace and could mutate it concurrently. The original comment justified it as
fixing a root-created file locking out an unprivileged run — a real symptom, but
the remedy removed the mutual exclusion it was meant to protect.

### Proof, multiprocess, before the fix

```
$ sudo python lockproof.py skyla-egress-gw hold uid &   # holds ...-0.lock
$ python lockproof.py skyla-egress-gw try uid
ACQUIRED /tmp/skyla-fwpol-skyla-egress-gw-1001.lock (uid 1001) -- NO SERIALISATION
```

Both processes held a lock; neither blocked. For the *same* namespace.

### Corrected scheme

Key is the **namespace inode** — the identity that cannot disagree with itself,
and the same one `egress_client.is_namespaced()` and Phase 1's `topology.py`
already use. `/run/netns` is 0755, so an unprivileged caller computes the same
key as root. Fallback `name:<ns>` when the namespace does not exist yet, prefixed
so the two forms can never collide.

After the fix, both directions block correctly:

```
root holds  → uid 1001: REFUSED -- serialised correctly
uid 1001 holds → root:  REFUSED -- serialised correctly
```

A second, separate defect surfaced while fixing it: lock files were created
`0644`, so a root-run test left files an unprivileged run could not open, and it
raised `PermissionError` instead of blocking. Creation now forces `0o666`
regardless of umask.

### The regression test was itself inadequate

The first version asserted `"-<euid>-" not in path`. That substring never matches
the `-<euid>.lock` suffix, so it **passed with the bug reintroduced**. It now
asserts the exact expected path; verified by re-applying the mutation and
watching it fail.

---

## C. IPv4-mapped IPv6 — now measured, not inferred

Phase 2 left this NOT VERIFIED because the namespaces had no v6 stack. It has
now been tested on a genuine three-namespace path (`v6c → v6r → v6s`, router
forwarding, real packets, isolated namespaces).

| Observation | Result |
|---|---|
| `::ffff:127.0.0.1` socket binds with `disable_ipv6=1` | **binds** — disabling v6 does not remove the v4-mapped socket family |
| v4-mapped listener accepts *locally* originated IPv4 | yes |
| v4-mapped listener accepts **forwarded** IPv4 through a router | **yes** |
| With router `disable_ipv6=1` and v4 `FORWARD` DROP: forwarded connection to a v4-mapped listener | **BLOCKED** (`policy DROP 4 packets`), v6 FORWARD counter 0 |
| With router `disable_ipv6=0`, v6 `FORWARD ACCEPT`, v4 `FORWARD` DROP | **BLOCKED**, v4 FORWARD counter incremented, v6 counter 0 |
| `disable_ipv6=0` alone (no `ip_forward`) | no forwarding |

**Conclusion.** A v4-mapped socket is a way for an application to *listen*, not a
second netfilter path. Forwarded IPv4 is evaluated in the IPv4 FORWARD chain
whether or not the listener used a mapped socket, and `disable_ipv6=1` does not
disable that chain. The mapping therefore does **not** create a bypass around an
IPv4-only policy.

This is now a *measured* result for the reachability question, and the residual
limitation is stated precisely: only same-host namespaces with `ip_forward` on the
router were exercised. Cross-host, NAT'd, and dual-stack-host cases remain NOT
VERIFIED. Phase 2's "NOT VERIFIED" was correct to hold; it is now narrowed rather
than replaced by assumption.

---

## D. Backend compatibility — kept explicit

* The active policy is **nf_tables**, reached through the iptables compatibility
  layer. There is no native `nft` CLI here and no `/proc` introspection path, so
  the compatibility layer is the only interface.
* **legacy has its own live tables** (see the warning lines in §A). They are
  independent: writing through `iptables-legacy` would enforce nothing for
  traffic that the nf_tables ruleset governs, and would report exit code 0.
* No design in this project combines the two. Every snapshot and every
  verification records which backend it came from and refuses a mismatch.
* A snapshot taken through one backend can never be restored through the other.
  This is enforced by the schema, and tested.

---

## Net effect on Phase 2 claims

| Phase 2 claim | Status after closure |
|---|---|
| "byte-identical host state" | **Downgraded** to exact-digest equality per (scope, command, backend); four distinct regions share a digest because they are all default policy lines, so digest equality alone is weak evidence |
| Lock serialises policy operations | **Was false** across uids → fixed in `646a668`, proven by multiprocess test |
| IPv4-mapped IPv6 NOT VERIFIED | **Narrowed** to measured non-bypass on same-host namespaces; cross-host still NOT VERIFIED |
| Backend distinctions explicit | **Strengthened** — legacy tables confirmed live and separate |

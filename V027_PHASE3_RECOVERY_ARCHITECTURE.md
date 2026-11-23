# v0.2.7 Phase 3 — Recovery Architecture Audit

Committed before any recovery code, as required. Everything below was
established by reading the current source and inspecting the live kernel
read-only.

---

## 1. Every domain that could need snapshot or recovery

Netfilter is **per network namespace**. The host and the gateway namespace are
two independent rulesets that never see each other's packets, and a snapshot
that does not say which one it came from is not a snapshot.

### Host namespace (`scope: host`)

| Chain | Table | Written by | Marker | Built-in parent | Policy | Notes |
|---|---|---|---|---|---|---|
| `SKYLA-EGRESS` | filter | `scripts/skyla-host-firewall.sh:34` | **none** | `OUTPUT` (`-j SKYLA-EGRESS`) | — | 13 rules, ends `-j DROP` |
| `SKYLA-FWD` | filter | `skyla/egress_gateway.py:126` | **none** | `FORWARD` (`-j SKYLA-FWD`) | — | drops RFC1918 + metadata, permits upstream ports |
| `SKYLA-GW-IN` | filter | `skyla/egress_gateway.py:127` | **none** | `INPUT` (`-j SKYLA-GW-IN`) | — | permits only the relay port |
| `SKYLA-GW-NAT` | **nat** | `skyla/egress_gateway.py:128` | **none** | `POSTROUTING` | — | `-s 10.201.0.0/30 -o eth0 -j MASQUERADE`. Misnamed: it is a *host* chain |

Host built-in policies: `INPUT ACCEPT`, `FORWARD DROP`, `OUTPUT ACCEPT`.
`FORWARD DROP` is **set by `egress_gateway.apply()`** (`-P FORWARD DROP`) and is
a *host-wide* policy that other software also relies on.

Host IPv6: one chain, `SKYLA-EGRESS`, on `OUTPUT`, ending in `DROP`. Host
`ip6tables -P FORWARD ACCEPT` — **permissive and unowned**.

### Gateway namespace (`scope: netns:<inode>`)

| Chain | Table | Written by | Marker | Parent | Policy |
|---|---|---|---|---|---|
| `SKYLA2-GW-FWD` | filter | `skyla/firewall_policy.py` | **yes** (`skyla:v027:gw:forward:v027`) | `FORWARD` (1 committed jump) | — |
| `SKYLA2-GW-OUT` | filter | `skyla/firewall_policy.py` | **yes** (`skyla:v027:proxy:output:v027`) | `OUTPUT` (1 committed jump) | — |

Gateway built-in policies: `INPUT ACCEPT`, `FORWARD ACCEPT`, `OUTPUT ACCEPT` —
**all three permissive, unowned, and still permissive today.** Phase 2 built the
replacement policy but did not deploy it; the live gateway still runs the v0.2.6
anonymous `FORWARD` rules with the trailing `DROP`.

Gateway IPv6: no rules, `FORWARD ACCEPT`, `disable_ipv6=1`. Confirmed by the
Phase 2 closure work that this is currently unexploitable but is a sysctl
dependency, not a firewall property.

### Ownership classification

| Class | Meaning | Examples today |
|---|---|---|
| **Managed** | Marked by SKYLA, safe to rewrite wholesale | `SKYLA2-*` (marker present) |
| **Shared** | SKYLA depends on it, others may too; change only deliberately | host `-P FORWARD DROP`; host built-in policies |
| **Ambiguous** | Right name, no proof | `SKYLA-EGRESS`, `SKYLA-FWD`, `SKYLA-GW-IN`, `SKYLA-GW-NAT` |
| **Foreign** | Not ours at all | any unmarked rule in a hook, other tools' chains |

The four host `SKYLA-*` chains are **ambiguous**, not managed. They have the
familiar prefix and nothing else. Phase 2 already established that a namespace
called `skyla-egress` proves nothing, and Phase 1 spent three bugs learning it
again; the same standard applies to chain names.

---

## 2. Legacy host-chain adoption strategy

The host chains must never be adopted because they are named `SKYLA-*`. Three
defensible mechanisms, in order of preference:

### (a) Signature adoption — primary

An administrator records a **known-good policy signature** for each chain: the
exact ordered rule text plus the table and backend. Adoption succeeds only on an
exact match. This is verifiable without trusting anything SKYLA wrote earlier,
and it cannot silently adopt a *modified* chain, which is the case that matters
— a chain with an injected `ACCEPT` has the right name and the wrong content.

Implementation: signature = SHA-256 over the canonicalised rule list for that
chain (same canonical form Phase 2 needed for `iptables -S` normalisation).
Stored in the snapshot; never derived from the live state at restore time.

### (b) Explicit administrator authorisation — fallback

A versioned adoption record: chain, table, scope, backend, signature, the
identity of the authorising operator, and a timestamp. Adoption is a deliberate
act with a record, not an inference from a name.

### (c) Verified ownership metadata — not currently available

Would require writing a marker into the live host chains. **Prohibited this
phase** ("do not retrofit ownership markers into the live host during this
phase"). Recorded as the Phase 4 migration path.

### Refusal rule

If none of (a) or (b) applies, the chain is **ambiguous** and is treated exactly
as a foreign resource: never rewritten, never deleted, excluded from snapshots
except as a reference, and its presence reported. A snapshot may record that
`SKYLA-FWD` exists and what it contains *as evidence*, but marking it "owned"
requires adoption first.

### Why not simply snapshot the whole filter table

`iptables-save`/`iptables-restore` operate per table. Restoring a whole `filter`
table replaces every chain in it, including chains owned by other software — the
failure the previous session hit. The recovery engine therefore restores
**per-chain content and per-hook jumps**, never a whole table.

---

## 3. Snapshot design

### What is in scope

Per snapshot: one **scope** (host, or a specific namespace identified by inode),
one **backend**, and a set of tables. Per chain: name, table, classification,
ordered rules, and the built-in hooks it is referenced from. Per hook: the
parent chain, its policy, and the exact jump rules that reference the chain.

### Deliberate exclusions

* Foreign chains — recorded only as references, never as restorable content.
* `nat`/`mangle` beyond what SKYLA owns — recorded per chain, not per table.
* Packet counters — non-deterministic (`-S -v` changes every second).
* Built-in chain policy, **unless** SKYLA has established ownership of it. Host
  `-P FORWARD DROP` is classed *shared*: recorded as an observed fact, never
  restored automatically, because flipping it is a host-wide change.

### Identity fields (all required, all verified on restore)

`format_version`, `policy_version`, `scope` (`host` | `netns`), `namespace_inode`,
`namespace_name`, `backend` (`nf_tables` | `legacy`), `iptables_version`,
`kernel_release`, `captured_at`, `chains[]`, `hooks[]`.

A restore refuses on any mismatch: wrong scope, wrong inode, wrong backend,
unknown format version.

### Integrity model — three different threats

| Threat | Mechanism | Detects |
|---|---|---|
| Accident | SHA-256 over canonical content | truncated file, bit rot, partial write |
| Tampering | **HMAC-SHA256** with a key held outside the snapshot directory | deliberate edit by a non-root actor who can write the snapshot |
| Root compromise | **nothing** | root can rewrite snapshot *and* key |

The distinction is the point. A bare digest proves only that the bytes match
what was written; an attacker who can write both the snapshot and its digest
recomputes it trivially. An HMAC raises the bar to "attacker cannot read the
key", and requires the key to live outside the data directory with mode 0600.
Against root on the same host **neither mechanism helps**, and the design says so
rather than implying that a checksum is tamper-proof.

Where no key is configured, snapshots are written with a digest only and
**flagged `integrity: digest-only`**, so a restore can decide whether that is
acceptable rather than being silently downgraded.

### Atomic write

`tempfile` in the same directory → write → `flush` → `os.fsync` → `os.chmod(0600)`
→ `os.replace` (atomic on POSIX) → `fsync` the directory → re-read and verify the
digest before declaring success. A partially written file is never observable
under the final name, and a file that fails verification is renamed to
`.rejected` rather than deleted, so the failure can be examined.

---

## 4. Restore design

### Staged generation

1. Create `SKYLA2-GW-FWD@gen<N>` — a **new** chain, not the live one.
2. Populate it.
3. Verify every rule against the snapshot, by canonical comparison.
4. Verify ordering and that the chain terminates in `DROP`.
5. Switch the hook: insert the jump to `gen<N>` at position 1, **then** remove the
   jump to the old generation. Between those two commands both generations are
   reachable; the new one is first, so it decides, and it is already verified.
6. Retire `gen<N-1>` only after a post-switch verification passes.

The intermediate state after step 5 is *safe*: two jumps exist, the first is the
verified new generation, and a packet that falls through it reaches the old
generation rather than the built-in policy. There is no window in which neither
is reachable.

**If the backend cannot do this atomically — it cannot — the design states the
intermediate states and their properties rather than pretending otherwise.**

### What restore never does

* Never `iptables-restore` a whole table.
* Never `-F` a chain that is not positively owned.
* Never delete a rule it did not create.
* Never set a built-in policy ACCEPT.
* Never report success from exit codes; every claim is re-read.

### Failure matrix

| Failure | Behaviour |
|---|---|
| Snapshot missing | refuse, no change |
| Digest mismatch | refuse, rename to `.rejected`, no change |
| HMAC mismatch | refuse, no change, report possible tampering |
| Unknown `format_version` | refuse |
| Wrong scope / inode / backend | refuse |
| Missing owned chain | create under restrictive baseline |
| Missing jump | reinstall jump at position 1 |
| Partial restoration | verify fails → roll back to previous generation, report |
| Unexpected ACCEPT in hook | refuse; foreign rule preserved and reported |
| Duplicate resources | collapse only positively identified duplicates |
| Foreign chain collision | refuse |

Every path leaves either the verified policy or a restrictive state. None
introduces ACCEPT.

---

## 5. Transaction and dead-man design

States: `pending → applied → confirmed`, with `failed` and `rolled-back` as
terminal alternatives. Persisted to disk with a transaction ID, the snapshot the
change was based on, a deadline, and an append-only action log.

A transaction is **not** "deployed" because `apply()` returned. It is confirmed
only by an explicit confirmation, and the recovery timer treats *absence of
confirmation* as failure — the same principle as Phase 2's "a rule is not active
because a command returned 0".

Dead-man: a separate command entry point that finds `pending` transactions past
their deadline and restores their snapshot. Injectable clock and timer so
expiry, clock adjustment and restart-while-pending are testable deterministically.

**Limitation, stated up front:** without systemd (Phase 4, disposable VM) nothing
restarts the watchdog after a reboot or a kill. If the watchdog is not running,
rollback is **not** guaranteed, and the API must report that rather than implying
protection it does not have.

---

## 6. What this phase will not do

* Not deploy the Phase 2 policy to the live gateway.
* Not adopt or modify host chains.
* Not restore anything against the live host.
* No systemd units, no reboot recovery.
* No counters in snapshots; no whole-table restores.

Production remains **NO-GO**.

---

# Implementation notes (added with 046dd7d)

## Snapshot schema as built

`format_version`, `policy_version`, `scope`, `namespace`, `namespace_inode`,
`backend`, `iptables_version`, `kernel_release`, `captured_at`, `chains[]`,
`builtin_policies{}`, `integrity`, `digest`, `mac`.

Each chain carries `name`, `table`, `classification`, ordered `rules`, and
`hooks[]` (`parent` + the exact jump rule). Classification is decided once at
capture and recorded; restore never re-infers it.

`seal()` validates before computing a digest. Sealing is what makes a snapshot
look authoritative, so an object that recorded a permissive built-in policy must
never acquire a valid digest — including in memory.

## Restore as built

Order of operations, each re-reading the kernel rather than trusting the previous
command:

1. Verify digest/HMAC, then scope + inode + backend.
2. **Scan every hook for unaccounted rules that permit traffic.** An `ACCEPT` or
   `REJECT` in the parent chain is evaluated before the owned chain, so restoring
   underneath it yields a firewall that verifies clean and enforces nothing.
   Refuse.
3. **Scan for references to our chains the snapshot did not record.** Refuse.
4. Only then converge: restrict the baseline, rebuild owned chain content, then
   converge each hook to exactly the recorded jump.

Steps 2 and 3 refuse all-or-nothing before any mutation, so a refusal leaves the
firewall exactly as it was.

## Transaction lifecycle

`pending → confirmed`, with `failed` / `rolled-back` / `expired` terminal.
`apply()` records that a change was made and leaves the transaction **pending** —
applied is not deployed. `confirm()` is refused after the deadline; accepting a
late confirmation would defeat the deadline's entire purpose.

## Dead-man

`Watchdog.run()` finds expired pending transactions and restores their snapshot.
It is honest about its limits, in the code and in `status()`:

* It only runs when something runs it. Without a supervisor, a reboot or a kill
  means **rollback is not guaranteed**, and `status()` returns
  `rollback_guaranteed: False` with that reason rather than implying protection.
* A missing snapshot is reported as a failure needing manual intervention, never
  as "nothing to do".
* Duplicate runs do not double-roll-back (state transition is the gate), which is
  tested.

## Defects found during implementation

| # | Defect | Found by |
|---|---|---|
| 1 | Rules re-added from a snapshot embedded literal `"` into comments, so every restored rule differed from its source while a listing looked correct | kernel test |
| 2 | A hook `ACCEPT` before the owned chain was invisible to restore, which reported success with the bypass in place | kernel test |
| 3 | Hook convergence broke out after inserting a jump instead of re-checking, leaving duplicates | kernel test |
| 4 | `_locked()` built the lock path before validating the transaction id, so a traversal id reached the filesystem | unit test |
| 5 | `seal()` computed a digest without validating | unit test |
| 6 | `save()` chmod'd any directory it was given; one snapshot to `/tmp` made `/tmp` 0700 root-only and broke every unprivileged process, including the suite | host breakage |

Defect 6 is the most instructive: a security-hardening step ("restrict the
snapshot directory") applied to a directory that was not ours, and the damage
appeared as an unrelated permissions failure elsewhere. The module now only
tightens directories it created.

## Not verified

* Reboot survival, watchdog supervision, timer persistence — **Phase 4**.
* Restore against the live host or live gateway — **out of scope by design**;
  `Restorer` refuses a live `skyla-egress*` namespace.
* Snapshot substitution by an actor who already has root — **not mitigated**,
  and the design says so instead of implying the HMAC covers it.

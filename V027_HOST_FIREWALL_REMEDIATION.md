# v0.2.7 Host Firewall Remediation — Preparation

**Nothing on the live host has been changed.** This document and the tooling
beside it are a *candidate* remediation awaiting explicit authorisation.
Phase 4B remains **NOT VERIFIED**; production remains **NO-GO**.

---

## 1. Verified starting state

| Check | Result |
|---|---|
| HEAD | `82481e8` |
| Branch | `arena/2a497c0e-skyla-prime` |
| Working tree | clean |
| `dc71b1a`, `8f1d3bc`, `82481e8` | all present as ancestors |
| Checkpoint `/home/user/v027-firewall-writer-fix/` | 6 files, all checksums OK, tree `18e4bfe6…` |

### Complete SHA-256 of the artefacts in scope

```
ad760df53c485102dabc79116b82fdc500652acdf494307cf21045ac318e3584  /etc/systemd/system/skyla-firewall.service
2f43ad45015151be59cc721bcfaaa8a217981cb66db76a090629099609752c4a  /etc/skyla-firewall.v4
b307b743a91c9c2665c095f5b6e0f251dc571a12ed1b281a72d40df35906667c  /etc/skyla-firewall.v6
0b8dadb558a35af0f88e8935da0313aeeba4811194f7f1678a6168c0c4b6ac4d  live host IPv4 filter
0c0e67952ee910098f471a1c1ab6098cf87a61ab258e75c28e651711263c458d  live gateway-ns IPv4 filter
53f4db0c…  live host IPv4 nat        668ed759…  live host IPv6 filter
```

### Enablement: filesystem evidence vs runtime state

These are different claims and are recorded separately.

**Filesystem (verifiable without the bus):**

```
/etc/systemd/system/multi-user.target.wants/skyla-firewall.service
  -> /etc/systemd/system/skyla-firewall.service      (symlink, 42 bytes)
```

That symlink is the whole of "enabled". No drop-ins exist in any of
`/etc/systemd/system/<unit>.d`, `/run/systemd/system/<unit>.d`,
`/usr/lib/systemd/system/<unit>.d`.

**Runtime (requires the bus):**

An earlier note in this project said the systemd bus was unavailable. That was
**wrong as a general statement** — it described the *unprivileged* session. As
root the bus is reachable, so runtime state is verifiable and is recorded here
rather than assumed:

```
systemctl is-system-running      degraded
LoadState=loaded  ActiveState=inactive  SubState=dead  UnitFileState=enabled
ActiveEnterTimestamp=            (empty)
InactiveEnterTimestamp=          (empty)
journalctl -b -u skyla-firewall.service   -- No entries --
```

So: **enabled on disk, never started this boot** (boot id
`7b0855bc-f0a8-4d24-b70a-1151226e8045`). It would become `active (exited)` had it
run, because of `Type=oneshot` + `RemainAfterExit=yes` — which is why "it looks
inactive" is not evidence that it is harmless.

---

## 2. The exact boot-time hazard

### Provenance

The unit and its payload are written by `scripts/skyla-host-firewall.sh` at line
187 (`install_persistence`), which snapshots *whatever the ruleset happened to be
at that moment*:

```sh
"$IPT_SAVE" > /etc/skyla-firewall.v4
```

On 2026-11-22 22:37 that snapshot captured an early generation: `SKYLA-EGRESS`
only, `FORWARD ACCEPT`. The later forwarding boundary (`SKYLA-FWD`,
`SKYLA-GW-IN`, `SKYLA-GW-NAT`) was created afterwards and was never re-snapshotted.

### Effect

`iptables-restore` replaces the entire table unless `--noflush` is passed; the
unit passes none. Measured two ways:

| Method | Result |
|---|---|
| `iptables-restore --test` | payload parses; host fingerprints identical before/after (proves `--test` is non-committing) |
| Applied inside a throwaway netns shaped like the live ruleset | `FORWARD` DROP→**ACCEPT**; `SKYLA-FWD` deleted (55 rules); `SKYLA-GW-IN` deleted (4); `SKYLA-EGRESS` 15→12 |

### Rule-level accounting

| Class | Count | Detail |
|---|---|---|
| **Required, missing from persistence** | **60** | the 3 `SKYLA-FWD`/`SKYLA-GW-IN`/`OUTPUT` hooks, 53 `SKYLA-FWD` rules, 3 approved egress destinations (`20.29.134.24`, `20.29.134.17`, `172.194.218.192`) |
| Obsolete (in payload, not live) | 0 | — |
| Present only in stale payload | 0 | — |
| Foreign / other-owner rules | **0** | `mangle`, `raw`, `security` hold policies only; no non-SKYLA chains anywhere |
| Ambiguous | see §3 | the host chains remain unadopted; only their *content* is characterised here |

The three missing egress destinations are the platform's own management
endpoints. Losing them at boot would silently break management access while
leaving the machine "up".

---

## 3. Ownership boundaries (not assuming the whole ruleset is ours)

| Chain | Owner | Evidence |
|---|---|---|
| `SKYLA-EGRESS` | SKYLA — `scripts/skyla-host-firewall.sh` | script defines `CHAIN="SKYLA-EGRESS"` and its persistence |
| `SKYLA-FWD` | SKYLA — `skyla/egress_gateway.py` (`CHAIN_FWD`) | `HostForwardPolicy.apply()` builds it |
| `SKYLA-GW-IN` | SKYLA — `skyla/egress_gateway.py` (`CHAIN_IN`) | same |
| `SKYLA-GW-NAT` | SKYLA — `skyla/egress_gateway.py` (`CHAIN_NAT`), nat table | same |
| builtin policies `INPUT`/`OUTPUT` | **host / provider** | we never set these |
| builtin policy `FORWARD` | **SKYLA sets DROP** (egress_gateway `apply()`) | but it is a *builtin*, shared with anything else on the host |

The four chains are SKYLA's. The **builtin `FORWARD` policy is not exclusively
ours** — it is a host-wide setting that other software can also change, which is
why the candidate treats it as a separate, explicit step rather than something
smuggled inside a restore payload.

---

## 4. Why `--noflush` alone is not the fix — measured

This is the finding that shapes both options.

```
payload with `:FORWARD ACCEPT` + --noflush   ->  FORWARD became ACCEPT
payload with no builtin lines   + --noflush  ->  FORWARD stayed DROP, foreign chain preserved
same payload WITHOUT --noflush               ->  foreign chain destroyed
```

`--noflush` prevents *flushing*; it does **not** prevent applying builtin policy
declarations. A policy-only payload (`*filter` / `:FORWARD ACCEPT` / `COMMIT`)
flipped FORWARD under `--noflush` in a clean namespace, reproduced twice.

So the safe combination is **both**:

1. a payload that declares **no** builtin chain policies, and
2. `--noflush`, so unrelated chains, rules and policies survive.

Either half alone is unsafe or destructive. This is why the recommendation is not
"add `--noflush`".

---

## 5. Two remediation alternatives

### Option A — retire the unit, manage policy through the existing managers

**Files/symlinks affected:** remove
`/etc/systemd/system/multi-user.target.wants/skyla-firewall.service`; move
`/etc/systemd/system/skyla-firewall.service`, `/etc/skyla-firewall.v4`,
`/etc/skyla-firewall.v6` aside (never delete).

**Tables/chains:** none directly. Boot-time persistence of *any* host firewall
policy ceases. `SKYLA-EGRESS`/`FWD`/`GW-IN`/`GW-NAT` would have to be rebuilt at
boot by something else — today, nothing does.

**Startup ordering:** removes the `Before=network-pre.target` early write
entirely. Whatever replaces it must establish `FORWARD DROP` before any workload
starts.

**SSH / maintenance risk:** **High.** With no persistence, the host boots with
the kernel defaults (`FORWARD ACCEPT`, `OUTPUT ACCEPT`) — the egress allowlist
and forwarding boundary are simply absent until someone re-applies them. If the
only access is over that boundary, a reboot can lock you out in the *other*
direction: wide open rather than closed.

**Rollback:** move the three files back and re-enable.
**Verification:** `systemctl is-enabled skyla-firewall` → not-found;
`iptables -S` shows no SKYLA chains after reboot.

**Verdict:** correct destination, insufficient on its own. It removes the defect
and also removes the protection.

### Option B — replace the payload with a reviewed, ownership-scoped one

**Files/symlinks affected:** add `/etc/skyla/hostfw/rules.v4`,
`/etc/skyla/hostfw/skyla-hostfw.service` and its enablement symlink; the old unit
and payloads are moved to the backup directory.

**Tables/chains:** `filter` (`SKYLA-EGRESS`, `SKYLA-FWD`, `SKYLA-GW-IN` plus one
hook each) and `nat` (`SKYLA-GW-NAT` plus its hook). **Builtin policies are not
in the payload at all**; `FORWARD DROP` is a separate `ExecStartPre`.

**Startup ordering:** `After=network-pre.target` (not `Before`), because the
payload references interface names that must resolve. `FORWARD DROP` is set
before the payload loads, so there is no window where permits exist under an
ACCEPT policy. `ExecStartPost` asserts each hook is present, so a payload whose
chains are inert fails the unit loudly instead of silently doing nothing.

**SSH / maintenance risk:** **Low, but not zero.** The payload only replaces
chains it owns and never touches `INPUT`/`OUTPUT` policies, so it cannot lock out
SSH by itself. The residual risk is that `SKYLA-EGRESS`'s allowlist must include
the operator's access path — it currently contains `--dport 22` and the three
management endpoints, and those are preserved verbatim.

**Rollback:** `deploy/hostfw/rollback.sh --backup <dir> --apply`, which restores
the unit, payloads and both rulesets from the pre-migration snapshot.

**Verification:** `packet_test.sh` (real packets, isolated namespace),
`apply.py verify` (read-back, hook uniqueness), and a post-boot check that a
fresh boot reproduces byte-identical rules from `gen_rules.py --check`.

**Verdict: recommended.**

### Recommendation

**Option A + B together** — `deploy/hostfw/migrate.sh` performs both in one
procedure, because either alone is wrong: retiring without replacing leaves the
host unprotected at boot, and replacing without retiring leaves two units racing
for the same ruleset.

---

## 6. Candidate design and why it is safe

| Property | Mechanism |
|---|---|
| No table-wide replacement | payload declares only owned `:CHAIN -` lines; `--noflush` preserves everything else |
| Cannot change `FORWARD` | payload contains no builtin policy line; asserted by `apply.py` before loading *and* by a test |
| Ownership proven first | every chain must be absent or match a recorded signature; otherwise abort before the first command |
| Backup first | `iptables-save` of filter, nat and v6 plus the unit and payloads, before any change |
| Idempotent | hooks installed with `-C` before `-I`; chain contents replaced by the `:CHAIN -` declaration |
| Deterministic | `gen_rules.py` emits live order, so regeneration is byte-comparable and diffable |
| Fail-closed rollback | snapshot restore verified by re-reading the policy and chain contents |

---

## 7. Candidate test results

All in throwaway namespaces. The host ruleset was never touched.

| Test | Result |
|---|---|
| `packet_test.sh` with the candidate payload | **18 passed, 0 failed** |
| `packet_test.sh` with the *stale* payload (falsification) | **15 passed, 3 failed** — FORWARD→ACCEPT, not idempotent, rollback cannot restore |
| Generator + apply guards + kernel semantics (as root) | **21 passed** |
| Same, unprivileged | 15 passed, **6 explicit skips** (no netns), never counted as passes |
| Full suite | see §10 |

Packet-level evidence, not rule listings: a real connection attempt from a peer
namespace through the firewall is blocked, **and the `SKYLA-FWD` DROP rule's
counter increments (1 packet, 60 bytes)**, which is what distinguishes a
meaningful test from a vacuous one.

### Three defects found by testing, not by inspection

1. **Hooks duplicated.** `iptables-restore --noflush` *appends* jump rules, so a
   hook in the payload went 1 → 2 → 3 across three loads. Fixed by installing
   hooks in `apply.py` behind a `-C` check; the payload carries them only as
   comments. A kernel test pins the duplication so nobody reintroduces it.
2. **Packet tests were vacuous.** With no route to the destination the peer
   reports "Network is unreachable" *before emitting a packet*, so every
   "blocked" assertion passed while nothing was tested. Caught because the DROP
   counter stayed at 0. Routes are now mandatory and their absence fails the run.
3. **A falsification run silently tested the wrong file.** `sudo` strips
   `PAYLOAD` from the environment, so a run intended to prove the test *fails* on
   the broken payload actually re-tested the good one and "passed". The script now
   prints the payload path and SHA-256 it is really using.

A fourth, in `migrate.sh`: when the conflict detector failed to import, the
script printed "no other firewall writers" — the same output as success. Exit
codes are now distinguished (`3` = could not check) and the dry run aborts.

---

## 8. Rollback procedure

```
deploy/hostfw/rollback.sh --backup /var/backups/skyla-hostfw-<stamp> --apply
```

Restores, in order: the original unit and enablement, the original
`/etc/skyla-firewall.v4`/`.v6`, then the recorded IPv4 filter, IPv4 nat and IPv6
rulesets with plain `iptables-restore`. Then re-reads `FORWARD` and the four
chains and reports them.

The backup directory is created by `migrate.sh` before the first change and
contains: both rulesets, nat, v6, the unit file, both payloads, and the previous
enablement target.

---

## 9. Pre-deployment checklist

Do not run `migrate.sh --apply` until every line is confirmed.

- [ ] Explicit authorisation from the repository owner to change host firewall configuration.
- [ ] A **second, independent** access path exists (console or out-of-band), proven working — not assumed.
- [ ] `migrate.sh` dry run reviewed line by line; the backup path it prints is on persistent storage with space.
- [ ] `sha256sum` of the unit still `ad760df5…`; if it differs, re-audit before proceeding (§1).
- [ ] `gen_rules.py --out` payload inspected: **no** `:INPUT`/`:FORWARD`/`:OUTPUT` lines.
- [ ] The three management endpoints (`20.29.134.24`, `20.29.134.17`, `172.194.218.192`) and `--dport 22` are present in the generated `SKYLA-EGRESS`.
- [ ] `packet_test.sh` passes 18/18 against the exact payload to be installed.
- [ ] A test reboot of a **disposable** VM with this payload has been completed (Phase 4B work — currently NOT VERIFIED).
- [ ] `deploy/hostfw/rollback.sh` dry run verified against the backup it will produce.
- [ ] Someone is available to use the console if the session drops.
- [ ] The change is performed outside any window where the egress destinations are actively needed.

---

## 10. Test and commit record

| Item | Value |
|---|---|
| Generator/apply/kernel tests | 21 passed as root; 15 passed + 6 skipped unprivileged |
| `packet_test.sh` candidate | 18/18 |
| `packet_test.sh` falsification | 15 passed / 3 failed (expected) |
| Full suite, unprivileged (the baseline) | **635 passed, 85 skipped** |
| Full suite as root | 662 passed, 25 skipped, **33 failed** — all pre-existing (see below) |
| Root failures on the *pre-task* commit `82481e8` | **32 failed** in the same modules — unchanged by this work |
| `bash -n` on all scripts | clean |
| `py_compile` | clean |

Commits: `8f05fdb` (tooling + tests), and the commit carrying this document.

### Root-run failures are pre-existing and unrelated

Running the *whole* suite as root fails 33 tests in four modules
(`test_host_containment`, `test_execution_isolation`, `test_mutation_harness`,
`test_api_egress`). These are deliberate guards, not regressions: the code
refuses to run execution tests under a setuid/root supervisor —

```
Execution refused: containment unavailable
(refusing to run: supervisor must not be setuid/root)
```

Checked against the untouched pre-task commit `82481e8`: **32 of the same
failures**, same causes. The package's baseline is therefore the unprivileged run
(**635 passed, 85 skipped**), and the 6 kernel tests skip explicitly there rather
than passing falsely. Running as root was used only to exercise those 6 kernel
tests, which pass.

### Host non-interference

| Check | Result |
|---|---|
| host IPv4 filter | `0b8dadb5…b6ac4d` — identical |
| gateway filter | `0c0e6795…3c458d` — identical |
| unit / v4 / v6 | `ad760df5…` / `2f43ad45…` / `b307b743…` — identical |
| `/etc/skyla/hostfw` | not created |
| backup directories | none created |
| namespaces | only the two live ones |
| services | none started, stopped, enabled or disabled; no `daemon-reload` |
| reboot | none |

---

## 11. Outstanding risks

1. **Not applied, not validated on a real host.** Everything here is measured in
   throwaway namespaces. A boot with the replacement unit has never been
   observed. Phase 4B remains NOT VERIFIED, so **the reboot behaviour of the
   replacement is unproven** — which is precisely the property that matters.
2. **`SKYLA-EGRESS`'s allowlist is reproduced verbatim from live state, including
   `--dport 22`.** If that rule is what protects or exposes SSH is not something
   this exercise determines; it was preserved rather than judged.
3. **The three management endpoints are hardcoded in generated output.** If the
   platform changes them, a regenerated payload will follow live state only if
   live state was itself updated.
4. **Builtin `FORWARD` remains host-wide.** The candidate sets it to DROP but
   cannot prevent another component from changing it later; nothing in the unit
   re-asserts it except at boot.
5. **`gen_rules.py` reads live state.** Generating a payload from an already
   damaged ruleset would faithfully persist the damage. The generator makes
   absence visible (`# WARNING: expected hook not present`) but cannot restore
   what is gone.
6. **Signature file is not yet recorded** for these chains, so `apply.py`
   currently refuses (correctly). Recording must be a deliberate act
   (`deploy/record-host-chains.py`), reviewed against this document.
7. **No live restore was performed**, so the interaction between the replacement
   payload and the *provider's* own firewall management is unknown. The
   `mangle`/`raw`/`security` tables are empty today; that may not be true after
   a provider-side change.

---

## 12. Stop point

I have not modified, disabled, masked or restarted the live service, edited the
restore file, run a live restore, changed any live policy, rebooted, restarted
systemd, deployed SKYLA, or opened any temporary exception.

**Awaiting explicit authorisation before any host-level change.**

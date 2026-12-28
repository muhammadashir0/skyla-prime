# v0.2.7 Phase 4B — BLOCKED: No Qualified Disposable VM

**`PHASE 4B BLOCKED — NO QUALIFIED DISPOSABLE VM`**

Phase 4B was **not started**. No systemd unit was installed, enabled, started or
stopped. No reboot was attempted. No SKYLA service was activated. The Arena host
is unchanged and its firewall is bit-identical to the Phase 3 baseline.

---

## 1. Starting conditions — verified

| Check | Result |
|---|---|
| HEAD | `576016748bdad94d508d4ea99de532ef955f4280` (`5760167`) |
| Branch | `arena/2a497c0e-skyla-prime` |
| Working tree | **clean** |
| Phase 4A commits present as ancestors | `7ee8c58`, `782fd90`, `0a60776`, `5760167` — all present |
| Phase 0–4A history | present back to `cb4cfce` |
| Phase 4A durable export | `/home/user/v027-phase4-durable/` — 7 files, `sha256sum -c` **7/7 OK** |
| Patch application reproduces tree hash | **yes** — reconstructed `09620753ca770a0c77909defeca6be79b1454b99`, identical to recorded HEAD tree |
| Test baseline | **575 passed, 79 skipped** — matches the Phase 4A report |
| Branches created/switched | none |
| History rewritten | none |

One incidental finding: `deploy-tree.tar.gz` in the durable export contains a
stray `deploy/bin/__pycache__/skyla-nsentrycpython-311.pyc` (31 entries instead
of the ~28 source entries). The archive checksum is valid, so this is an
untidy artefact rather than corruption; it does not affect the patch-based
restore, which reproduces the tree exactly. Recorded here rather than silently
fixed, because the export is the reference artefact.

---

## 2. Environment discovery — six sources, all negative

Per the directive I inspected every category before concluding.

### 2.1 Local virtualization tooling

All absent:

```
virsh, virt-install, qemu-system-x86_64, qemu-kvm, kvm,
vboxmanage/VBoxManage, multipass, vagrant,
docker, podman, lxc, lxd, incus,
firecracker, microvm, cloud-hypervisor, systemd-nspawn
```

`/dev/kvm` **does not exist**. `/var/lib/machines` does not exist.

### 2.2 The Arena host is itself a KVM guest

```
systemd-detect-virt  -> kvm
kernel               -> 6.1.158+
hostname             -> e2b.local
PID 1                -> systemd 252 (252.39-1~deb12u2)
boot_id              -> 7b0855bc-f0a8-4d24-b70a-1151226e8045
```

The host is already virtualised and exposes no nested-virtualisation device.
Nested virtualization is explicitly prohibited by the directive and is
impossible here regardless.

### 2.3 Container runtimes

No runtime binary, and no control socket:

```
/var/run/docker.sock          absent
/run/podman/podman.sock       absent
/run/containerd/containerd.sock absent
```

The repo's `docker-compose.yml` is a single application container (no
`privileged: true`, no systemd, no cgroup delegation), so even with a runtime it
would not qualify.

### 2.4 Authorized cloud credentials

No CLI (`aws`, `gcloud`, `az`, `doctl`, `hcloud`, `linode-cli`, `vultr`, `oci`,
`ibmcloud`, `scaleway`, `exoscale`, `flyctl`, `terraform`, `packer`, `ansible`)
and no credential stores (`~/.aws`, `~/.config/gcloud`, `~/.azure`, `~/.oci`,
`~/.terraform.d`, `~/.netrc`, `~/.ssh` all absent). The only credential in the
environment is `GITHUB_TOKEN`, which has no VM-provisioning capability.

### 2.5 Network policy forbids provider APIs anyway

Even if credentials existed, outbound access is restricted to the allowlisted
hosts:

```
DNS resolves:  ec2.amazonaws.com, compute.googleapis.com, api.hetzner.cloud,
               api.digitalocean.com, api.linode.com, management.azure.com
TCP 443:       api.github.com  reachable
               pypi.org       BLOCKED
               api.hetzner.cloud BLOCKED
```

DNS resolves because resolution is permitted, but the provider control planes are
**not reachable**. No VM could be created from this environment.

### 2.6 Existing CI / remote-development infrastructure

* Repository has **no workflows** (`gh api .../actions/workflows` → `total_count: 0`).
* Self-hosted runner query → **HTTP 403, "Resource not accessible by integration"**.
* No `Vagrantfile`, `*.tf`, `.devcontainer`, `multipass` or `cloud-init` config.
* The user has connected **no** apps to this conversation (no cloud/sandbox
  connector available to request a machine from).

### 2.7 Why a container would not qualify even if one existed

The directive requires a real kernel, systemd as PID 1, an independent console
or recovery channel, and a **genuine reboot**. A container shares the host kernel
and rebooting inside it does not restart a kernel; the host is already a KVM
guest. A namespace or container is not a substitute, and the directive is
explicit that mocked or partial environments must not stand in for runtime
qualification.

---

## 3. Why I did not spend money

Provisioning a billable VM requires explicit user authorization, and the
directive requires the provider, size, storage, cost and duration to be presented
for approval first. I have **not** created any resource and have not incurred any
cost. See §7 for what I need from you.

---

## 4. State of the Arena host — unchanged

Every operation this session was read-only (`git`, `pytest`, directory listings,
`iptables -S`, `ip netns add/del` on a temporary probe namespace that was
removed).

```
host v4 filter : 0b8dadb558a35af0f88e8935da0313aeeba4811194f7f1678a6168c0c4b6ac4d
                 -> UNCHANGED from Phase 3 baseline
```

No unit installed, no service started, no sysctl changed, no firewall rule
written, no reboot. `git status` is clean.

The pre-existing `skyla-firewall.service` described in §5 was **read only**: I did
not disable it, edit it, or run `systemctl daemon-reload`. It remains enabled and
inactive, exactly as found.

---

## 5. Latent defect found while checking for conflicting units

The directive requires noticing conflicting units. Doing so uncovered a
**pre-existing, unmanaged unit on this host that is enabled but inactive**:

```
/etc/systemd/system/skyla-firewall.service        (344 bytes, root:root, 0644)
Description=SKYLA PRIME host egress firewall (default deny)
ExecStart=/usr/sbin/iptables-restore /etc/skyla-firewall.v4
ExecStart=/usr/sbin/ip6tables-restore /etc/skyla-firewall.v6
WantedBy=multi-user.target
enabled   (systemd reports: enabled)
inactive  (has not run since boot)
```

It loads a saved ruleset generated on **2026-11-22 22:37:21**, which is an
**older generation** than the live state.

### What it would do on the next boot

`iptables-restore` **replaces the entire table** unless `--noflush` is passed, and
this unit passes no `--noflush`. Its payload declares `INPUT`, `FORWARD` and
`OUTPUT` all with policy `ACCEPT`, and defines only `SKYLA-EGRESS`.

| Live state now | After that unit runs |
|---|---|
| `FORWARD` policy **DROP** | `FORWARD` policy **ACCEPT** — **fail-open** |
| `SKYLA-EGRESS` 14 rules | `SKYLA-EGRESS` 11 rules (older, drops the 3 approved egress destinations) |
| `SKYLA-FWD` **54 rules** | **deleted** (absent from the payload) |
| `SKYLA-GW-IN` **3 rules** | **deleted** |
| `SKYLA-GW-NAT` **2 rules** (nat) | **deleted**; nat table untouched by the payload |

So the single act of rebooting this host would destroy the forwarding boundary and
the gateway ingress/nat chains, and open the host's forward path to `ACCEPT`.

**This is exactly the class of failure Phase 4B exists to catch**, and it is why
"a service that appears active is not enough" is in the directive. It has not
manifested because the unit has never run — the host has not rebooted since it
was written.

### Why the installer would not have caught it

`deploy/install.py` refuses pre-existing units **whose names match its own**
(`check_no_conflicting_units` scans its `UNITS` list). `skyla-firewall.service`
is not in that list, so the check reports "no unmanaged units with our names" and
proceeds. The names genuinely differ; the *ownership claim* does not.

That is a real gap: a host can carry an older, unmanaged SKYLA firewall unit that
silently overwrites the ruleset the new deployment depends on, and every existing
detection path passes.

### Classification

* **FAIL** — for the host's own claim that its firewall is managed and durable.
  The live ruleset is correct, but the persisted boot unit contradicts it and
  would fail open on reboot.
* **NOT VERIFIED** — for Phase 4B, because the destructive effect is deduced from
  the payload and documented `iptables-restore` behaviour, not observed. I will
  not reboot this host to observe it.

### Not acted upon, deliberately

I did **not** disable, edit or remove that unit, and did not run
`systemctl daemon-reload`. It belongs to the existing host configuration, the
directive forbids changing host firewall configuration, and disabling an enabled
unit is a host-wide change that needs your decision. It is also possibly load
bearing for whatever set the ruleset up.

**Recommended correction** (separate change, needs your approval):

1. Do not reboot this host until the unit is reconciled — a reboot is currently
   destructive to the firewall state.
2. Either remove `skyla-firewall.service` and `Wants=` it from nothing, or
   regenerate `/etc/skyla-firewall.v4`/`.v6` from the *current* live ruleset with
   `iptables-save`, and add `--noflush` so it cannot replace unrelated tables and
   chains.
3. Extend `check_no_conflicting_units` to refuse any pre-existing unit whose name
   or `ExecStart` references SKYLA firewall state, not just exact name matches.


---

## 6. PASS / FAIL / NOT VERIFIED matrix

Every Phase 4B item is **NOT VERIFIED**. None is a pass, and no static check is
being counted as runtime evidence.

| # | Item | Status | Reason |
|---|---|---|---|
| 1 | Disposable VM provisioned | **NOT VERIFIED** | no VM source available (§2) |
| 2 | VM recovery mechanism proven before any reboot | **NOT VERIFIED** | no VM |
| 3 | Fresh installation on clean VM | **NOT VERIFIED** | no VM |
| 4 | Installer refusal cases (12 scenarios) | **NOT VERIFIED** | no VM |
| 5 | systemd startup ordering under real systemd | **NOT VERIFIED** | no VM |
| 6 | Recovery-vs-policy convergence, Case A | **NOT VERIFIED** | no VM |
| 7 | Recovery-vs-policy convergence, Case B | **NOT VERIFIED** | no VM |
| 8 | Failure injection (9 scenarios) | **NOT VERIFIED** | no VM |
| 9 | Lock directory and service identity qualification | **NOT VERIFIED** | no VM |
| 10 | HMAC and snapshot qualification | **NOT VERIFIED** | no VM |
| 11 | Process and cgroup qualification | **NOT VERIFIED** | no VM |
| 12 | Dead-man watchdog under real timer | **NOT VERIFIED** | no VM |
| 13 | Genuine reboot | **NOT VERIFIED** | not attempted; no VM |
| 14 | Boot ID change independently verified | **NOT VERIFIED** | no reboot |
| 15 | Post-reboot packet enforcement | **NOT VERIFIED** | no reboot |
| 16 | Rollback and cleanup demonstrated | **NOT VERIFIED** | no VM |
| 17 | Durable evidence export for 4B | **NOT VERIFIED** | no test evidence exists |

Additional finding (see §5): a pre-existing enabled `skyla-firewall.service`
would replace the whole filter table on next boot and set `FORWARD` to `ACCEPT`.
Classified **FAIL** against the host's durability claim, **NOT VERIFIED** as a
reboot effect (not observed, and not observed deliberately).

Deliberately **not** claimed:

* `systemd-analyze verify` is static analysis, not runtime verification.
* Phase 4A's 575 passing tests are unit/static tests, not kernel integration.
* The Phase 3 recovery tests (82 as root) exercise the recovery code directly,
  not under systemd supervision, and not across a reboot.
* An attempted reboot is not a successful reboot — I did not attempt one.

---

## 7. What I need to proceed

Any **one** of the following unblocks Phase 4B:

1. **An authorized cloud account**, with the provider, region, size, storage,
   cost ceiling and duration approved first. I would not create anything until
   you approve the specific plan.
2. **A directly reachable VM** (SSH endpoint or console) that you provision, with
   a snapshot/rollback point and an independent recovery channel. I would then
   run §5–§15 inside it.
3. **A self-hosted GitHub Actions runner** registered on a machine that is itself
   disposable, with the token permission to trigger it. Note that Actions
   runners are not a good fit: they are ephemeral in a way that makes a *genuine
   reboot with verified boot-ID change* impossible, which is a gating requirement.
4. **Removal of the network restriction** plus a provisioned credential, if the
   intent is for me to provision directly.

Because the two most release-critical requirements — a **genuine reboot** with an
independently verified boot-ID change, and **post-reboot packet enforcement** —
cannot be satisfied by any environment that is not a real, rebootable machine,
options 1 and 2 are the only ones that can complete Phase 4B.

---

## 8. Release status

* **Phase 4A:** accepted, verified, checkpoint intact.
* **Phase 4B:** **BLOCKED — NOT VERIFIED.**
* **Production: NO-GO.** Unchanged. The remaining blockers are the Phase 4B
  runtime qualification, the second-host requirement, live-connector
  authorization and independent review.
* No Phase 5 work started.

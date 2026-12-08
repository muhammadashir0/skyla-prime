# v0.2.7 Phase 3 — Follow-up Audit (prerequisite for Phase 4)

Three items the Phase 4 directive required resolving before deployment work.
All findings verified against the running kernel and filesystem, not re-read from
the previous reports.

---

## A. Lock-file permissions — a third defect, fixed

The lock has now been wrong in three distinct ways. Recording all three because
the pattern matters more than any single fix: each correction addressed the
symptom in front of it and introduced the next problem.

| Version | Design | Defect |
|---|---|---|
| v1 | `/tmp/skyla-fwpol-<ns>-<euid>.lock` | per-uid: two users held **different** locks for one namespace; no serialisation at all |
| v2 | `/tmp/skyla-locks/ns-<inode>.lock`, mode 0666, dir 1777 | serialised, but **any local user could hold the lock and deny the service** |
| v3 | `/run/skyla/locks/`, root-owned, dir 0750, file 0640, group `skyla` | — |

### v2's failure, demonstrated

```
uid 1001 HOLDS the service lock
  --- now the root service tries to run ---
PermissionError: [Errno 13] Permission denied:
  '/tmp/skyla-locks/ns-inode:4026532084.lock'
```

Two failures in one run. The unprivileged user acquired the service's lock
(a denial of service against every policy operation), and then the **root**
service could not even open the file — because the unprivileged user's umask had
left it `0644 user:user`. The service was locked out of its own lock.

### v3 design and why each part

* **Location `/run/skyla/locks`** — lock identity must not live on a temporary
  filesystem. v2 used `/tmp`, which is cleared on reboot and is world-writable by
  convention. Locks are runtime state, so `/run` is correct.
* **Directory `0750`, owner `root:skyla`** — only members of the SKYLA group can
  create or open a lock. An unrelated local user is refused by the filesystem,
  before any advisory locking is involved. Advisory locks (`flock`) only bind
  cooperative processes; the directory permissions are what actually exclude
  everyone else.
* **Files `0640` group-writable** — every authorised process shares one lock
  identity, and no one else can open it. Files are *not* re-chmod'd on open: if
  the mode is wrong, that is a provisioning fault to report, not to paper over
  by widening permissions.
* **Race-safe creation** — `os.open(O_CREAT)` with an explicit umask 0027, then
  optionally `fchown` to the group. `O_CREAT` is atomic; two processes racing to
  create the same path both succeed and both end up with the same inode, so
  `flock` then arbitrates correctly.
* **Stale files carry no ownership** — the lock file's existence is not evidence
  of anything. `flock` is released by the kernel when the holder exits, so a
  leftover file after a crash denotes a *free* lock, not a held one. Nothing in
  the code treats file presence as "someone is working".

### Verified

| Check | Result |
|---|---|
| root acquires the lock normally | yes |
| unrelated uid is refused | `PermissionError` at the filesystem — correct |
| same-uid multiprocess serialises | blocked, tested |
| different namespace is unaffected | acquired, tested |
| file mode | `0640 root:root` (group ownership applied when the `skyla` group exists) |

`SKYLA_LOCK_DIR` allows tests and non-systemd runs to use a private directory.
It is not a security boundary — whoever controls a service's environment can run
its code — and it is documented as such.

The same world-writable pattern existed in `firewall_recovery.TransactionStore`;
it is corrected to 0640 under umask 0027 in the same commit.

---

## B. Snapshot authentication

### Gap found

Phase 3 permitted digest-only snapshots everywhere, including the unattended
watchdog path. A digest proves only that the bytes have not changed *by accident*.
Anyone who can write the snapshot can recompute the digest. Allowing that at boot
is exactly the "silent downgrade" the directive prohibits.

A second gap: a wrong key and a tampered snapshot produced the same error, which
makes key rotation impossible to diagnose and gives an operator no way to tell a
configuration mistake from an attack.

### Corrections

1. **`require_authenticated()`** — production entry point. Raises unless
   `integrity == "hmac-sha256"` and a key is supplied and valid. `load(...,
   require_hmac=True)` routes through it.
2. **`Watchdog` defaults to `require_hmac=True`.** A digest-only snapshot is
   reported as a failure requiring intervention, never silently accepted.
3. **`key_id`** — a truncated SHA-256 of the key material, stored with the
   snapshot. Distinguishes `wrong key: snapshot was signed with key 'X',
   supplied key is 'Y'` from `MAC mismatch: the snapshot was modified after
   signing`. It is a label, not a secret; it cannot be reversed into the key.
4. **The key is a file path, never key material in argv or the environment.**
   `/proc/<pid>/cmdline` is world-readable, and environment variables leak into
   core dumps and crash reporters. `watchdog_main` takes `--key-file`.

### Key storage, permissions, backup, rotation

| Concern | Decision |
|---|---|
| Location | `/etc/skyla/secrets/snapshot.key`, **outside** `/var/lib/skyla/firewall-snapshots` |
| Permissions | `0600`, owner `root:skyla`, parent directory `0700` |
| Length | 32 bytes minimum, enforced by `load_key()` |
| Backup | Must be backed up **separately** from snapshots. A snapshot restored without its key cannot be authenticated and is therefore not restorable — by design |
| Rotation | Generate a new key, re-seal current snapshots with it, keep the old key until all pre-rotation snapshots are superseded. `key_id` identifies which key a snapshot needs |
| Logging | The key is never written to a snapshot, a transaction record, a log line, or stdout. `key_id` is the only key-derived value that may appear |

### Honest limitation

HMAC does **not** protect against an actor who is already root: root can read the
key, rewrite the snapshot and re-seal it. The mechanism raises the bar from "any
local user who can write the file" to "root or key theft". Neither the code nor
this document claims more.

---

## C. Phase 2 evidence closure — re-verified

| Item | State |
|---|---|
| IPv6 fingerprints | 7 full 64-hex digests; the only 16-hex string in the document is the quoted *example* of the old abbreviation being corrected |
| IPv4-mapped IPv6 | recorded as a **measured non-bypass on same-host namespaces**, with cross-host and dual-stack explicitly **NOT VERIFIED** — not upgraded |
| nftables vs legacy | distinguished throughout; legacy confirmed to hold its own live, separate tables |

No NOT VERIFIED finding was upgraded without new measurement, and none was
downgraded to make a summary read better.

---

## Net effect

| Phase 2/3 claim | Before | After |
|---|---|---|
| Lock excludes unauthorised users | **false** — DoS demonstrated | refused at the filesystem |
| Lock survives reboot semantics | **false** — in `/tmp` | `/run/skyla/locks` |
| Production restore requires authentication | **false** — digest-only accepted | refused |
| Wrong key vs tampering distinguishable | **false** | distinguished via `key_id` |
| Key exposure surface | env var | file path, 0600, outside snapshot dir |

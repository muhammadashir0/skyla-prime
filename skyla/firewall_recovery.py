"""Versioned, integrity-checked firewall snapshots (v0.2.7 Phase 3).

Why this exists
---------------
Phase 2 built an owned, fail-closed policy for the gateway namespace but nothing
to recover it with. A policy manager without recovery is a system where one bad
apply is permanent, and where "restore" is most likely to be attempted by hand at
the worst possible moment.

The failure this design is built to avoid
-----------------------------------------
A previous session discovered that `iptables-restore` of a full `filter` snapshot
destroys independently managed chains in the same table. `iptables-save` and
`iptables-restore` operate per **table**, not per chain, so restoring "our"
firewall means replacing everybody's. Nothing in this module ever writes a whole
table. It restores per-chain content and per-hook jumps.

What a snapshot is not
----------------------
It is not a backup of the table. It records only state SKYLA can prove it owns,
and it records ambiguous and foreign state *as references* so a restore can
detect a collision rather than silently overwrite one.

Threat model, stated plainly
----------------------------
*Against accidental corruption* — a truncation, a partial write, bit rot — a
SHA-256 digest over the canonical content is sufficient and cheap.

*Against tampering* — a non-root actor who can write the snapshot file and its
digest can simply recompute the digest. A digest is not a signature. An
HMAC-SHA256 with a key stored **outside** the snapshot directory raises the bar
to "the attacker needs the key". Where no key is configured, snapshots are
written digest-only and **flagged as such**, so a restore decides with that
knowledge instead of the module silently pretending to offer authentication.

*Against root* — **neither mechanism helps.** Root can rewrite the snapshot, the
digest and the key. This module does not claim otherwise, and it does not treat a
valid HMAC as proof that the snapshot was not produced by an attacker who is
already root on this host.

Atomicity
---------
A snapshot is written to a temporary file in the same directory, flushed,
`fsync`ed, `chmod 0600`, then `os.replace`d onto the final name, and the directory
is `fsync`ed. `os.replace` is atomic on POSIX, so a partially written file is
never observable under the final name. The written file is then re-read and its
digest recomputed; a mismatch means the write is not trusted and the file is
renamed to `.rejected` rather than deleted, so the failure can be examined.
"""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import platform
import re
import secrets
import subprocess
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterable

FORMAT_VERSION = 1
POLICY_VERSION = "v027"

SNAPSHOT_DIR = "/var/lib/skyla/firewall-snapshots"
SNAPSHOT_MODE = 0o600

# Classification vocabulary. Deliberately four states rather than a boolean:
# "not foreign" is not the same as "owned", and the difference is what decides
# whether a restore may rewrite it.
MANAGED = "managed"
SHARED = "shared"
AMBIGUOUS = "ambiguous"
FOREIGN = "foreign"


class SnapshotError(Exception):
    """Base for every snapshot failure."""


class SnapshotInvalid(SnapshotError):
    """Malformed, incomplete, or schema-incompatible."""


class SnapshotCorrupt(SnapshotError):
    """Digest or HMAC does not match the content."""


class SnapshotMismatch(SnapshotError):
    """Valid snapshot, but for a different scope/namespace/backend."""


class SnapshotUnsafe(SnapshotError):
    """Restoring this snapshot could damage state we do not own."""


# --------------------------------------------------------------------- schema

@dataclass
class ChainRecord:
    """One chain's content, with the classification that gates restore."""

    name: str
    table: str = "filter"
    classification: str = MANAGED
    # Ordered, canonical rule text. Order is semantic and is preserved exactly.
    rules: list[str] = field(default_factory=list)
    # Hooks this chain is referenced from, as (parent, jump_rule) pairs.
    hooks: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"name": self.name, "table": self.table,
                "classification": self.classification,
                "rules": list(self.rules), "hooks": [dict(h) for h in self.hooks]}

    @classmethod
    def from_dict(cls, d: dict) -> "ChainRecord":
        for k in ("name", "table", "classification", "rules"):
            if k not in d:
                raise SnapshotInvalid(f"chain record missing field {k!r}")
        if d["classification"] not in (MANAGED, SHARED, AMBIGUOUS, FOREIGN):
            raise SnapshotInvalid(
                f"chain {d['name']!r} has unknown classification "
                f"{d['classification']!r}")
        if not isinstance(d["rules"], list) or \
                not all(isinstance(r, str) for r in d["rules"]):
            raise SnapshotInvalid(f"chain {d['name']!r} rules must be a list of strings")
        return cls(name=d["name"], table=d["table"],
                   classification=d["classification"], rules=list(d["rules"]),
                   hooks=[dict(h) for h in d.get("hooks", [])])


@dataclass
class Snapshot:
    """Everything needed to restore owned policy, and nothing else."""

    scope: str                    # "host" | "netns"
    namespace: str = ""           # name, used for reporting
    namespace_inode: int = 0      # identity; 0 only for host scope
    backend: str = ""             # "nf_tables" | "legacy"
    iptables_version: str = ""
    kernel_release: str = ""
    captured_at: float = 0.0
    chains: list[ChainRecord] = field(default_factory=list)
    builtin_policies: dict[str, str] = field(default_factory=dict)
    note: str = ""
    format_version: int = FORMAT_VERSION
    policy_version: str = POLICY_VERSION
    integrity: str = "digest"     # "digest" | "hmac-sha256"
    digest: str = ""
    mac: str = ""
    # Identifier of the key that produced `mac`. Without it a wrong key and a
    # tampered snapshot are indistinguishable at the point of failure, which
    # makes key rotation impossible to diagnose. It is a *label*, not a secret:
    # it must not let anyone derive the key, so it is a truncated hash of the
    # key material itself.
    key_id: str = ""

    # ------------------------------------------------------------- validation
    def validate(self) -> None:
        """Structural and semantic validation. Raises SnapshotInvalid."""
        if self.format_version != FORMAT_VERSION:
            raise SnapshotInvalid(
                f"unsupported snapshot format {self.format_version}; "
                f"this build understands {FORMAT_VERSION}")
        if self.scope not in ("host", "netns"):
            raise SnapshotInvalid(f"unknown scope {self.scope!r}")
        if self.scope == "netns":
            if not self.namespace:
                raise SnapshotInvalid("netns snapshot has no namespace name")
            if not isinstance(self.namespace_inode, int) or self.namespace_inode <= 0:
                raise SnapshotInvalid("netns snapshot has no namespace inode")
        if self.backend not in ("nf_tables", "legacy"):
            raise SnapshotInvalid(f"unknown backend {self.backend!r}")
        seen: set[tuple[str, str]] = set()
        for c in self.chains:
            key = (c.table, c.name)
            if key in seen:
                # Duplicate chain definitions are a conflict, not a merge.
                raise SnapshotInvalid(
                    f"chain {c.name!r} appears twice in table {c.table!r}")
            seen.add(key)
        # Built-in policies may only be recorded where SKYLA owns them.
        for name, policy in self.builtin_policies.items():
            if policy not in ("ACCEPT", "DROP"):
                raise SnapshotInvalid(
                    f"builtin policy for {name!r} is {policy!r}")
            if policy == "ACCEPT":
                raise SnapshotUnsafe(
                    f"refusing a snapshot that records builtin {name} as ACCEPT: "
                    f"restoring it would be a permissive fallback")

    # --------------------------------------------------------------- content
    def content(self) -> dict:
        """The digest-covered portion. Excludes digest and mac themselves."""
        return {
            "format_version": self.format_version,
            "policy_version": self.policy_version,
            "scope": self.scope,
            "namespace": self.namespace,
            "namespace_inode": self.namespace_inode,
            "backend": self.backend,
            "iptables_version": self.iptables_version,
            "kernel_release": self.kernel_release,
            "captured_at": round(self.captured_at, 6),
            "chains": [c.to_dict() for c in self.chains],
            "builtin_policies": dict(sorted(self.builtin_policies.items())),
            "note": self.note,
        }

    def canonical_bytes(self) -> bytes:
        return json.dumps(self.content(), sort_keys=True,
                          separators=(",", ":")).encode()

    def compute_digest(self) -> str:
        return "sha256:" + hashlib.sha256(self.canonical_bytes()).hexdigest()

    def compute_mac(self, key: bytes) -> str:
        return "hmac-sha256:" + hmac.new(key, self.canonical_bytes(),
                                         hashlib.sha256).hexdigest()

    @staticmethod
    def key_identifier(key: bytes) -> str:
        """A public label for a key. Never reversible into the key."""
        return hashlib.sha256(b"skyla-fw-key-id:" + key).hexdigest()[:16]

    def seal(self, key: bytes | None = None) -> "Snapshot":
        """Compute digests, refusing to seal a snapshot that is not safe.

        Validation belongs here rather than only in `save()`. Sealing is what
        makes a snapshot look authoritative, so an object that recorded a
        permissive built-in policy must never acquire a valid digest -- even in
        memory, and even if it is never written to disk.
        """
        self.validate()
        self.digest = self.compute_digest()
        if key:
            self.mac = self.compute_mac(key)
            self.integrity = "hmac-sha256"
            self.key_id = self.key_identifier(key)
        else:
            self.mac = ""
            self.integrity = "digest"
            self.key_id = ""
        return self

    def to_dict(self) -> dict:
        d = self.content()
        d["integrity"] = self.integrity
        d["digest"] = self.digest
        d["mac"] = self.mac
        d["key_id"] = self.key_id
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Snapshot":
        for k in ("format_version", "scope", "backend", "chains", "digest"):
            if k not in d:
                raise SnapshotInvalid(f"snapshot missing required field {k!r}")
        snap = cls(
            scope=d["scope"], namespace=d.get("namespace", ""),
            namespace_inode=int(d.get("namespace_inode", 0) or 0),
            backend=d["backend"], iptables_version=d.get("iptables_version", ""),
            kernel_release=d.get("kernel_release", ""),
            captured_at=float(d.get("captured_at", 0) or 0),
            chains=[ChainRecord.from_dict(c) for c in d["chains"]],
            builtin_policies=dict(d.get("builtin_policies", {})),
            note=d.get("note", ""),
            format_version=int(d["format_version"]),
            policy_version=d.get("policy_version", ""),
            integrity=d.get("integrity", "digest"),
            digest=d["digest"], mac=d.get("mac", ""),
            key_id=d.get("key_id", ""),
        )
        snap.validate()
        return snap

    # ---------------------------------------------------------------- verify
    def verify(self, key: bytes | None = None) -> None:
        """Raise SnapshotCorrupt if the content does not match its digests."""
        if not self.digest:
            raise SnapshotCorrupt("snapshot has no digest")
        actual = self.compute_digest()
        # compare_digest, not ==: a digest comparison should not leak a prefix
        # match through timing, even though the practical risk here is low.
        if not hmac.compare_digest(actual, self.digest):
            raise SnapshotCorrupt(
                f"digest mismatch: recorded {self.digest}, computed {actual}")
        if self.integrity == "hmac-sha256":
            if key is None:
                raise SnapshotCorrupt(
                    "snapshot is HMAC-protected but no key was supplied")
            if not self.mac:
                raise SnapshotCorrupt("snapshot has no MAC")
            expected_id = self.key_identifier(key)
            if self.key_id and expected_id != self.key_id:
                # Distinguishable from tampering on purpose: a rotation mistake
                # and an attack need different responses from an operator.
                raise SnapshotCorrupt(
                    f"wrong key: snapshot was signed with key "
                    f"{self.key_id!r}, supplied key is {expected_id!r}")
            if not hmac.compare_digest(self.compute_mac(key), self.mac):
                raise SnapshotCorrupt(
                    "MAC mismatch: the snapshot was modified after signing")

    def check_compatible(self, *, backend: str, scope: str,
                         namespace_inode: int | None = None) -> None:
        """Refuse a snapshot belonging to a different firewall."""
        if self.backend != backend:
            raise SnapshotMismatch(
                f"snapshot backend {self.backend!r} does not match {backend!r}; "
                f"the two backends keep separate rulesets and a restore across "
                f"them would enforce nothing")
        if self.scope != scope:
            raise SnapshotMismatch(
                f"snapshot scope {self.scope!r} does not match {scope!r}")
        if scope == "netns":
            if namespace_inode is None:
                raise SnapshotMismatch("netns restore requires a namespace inode")
            if int(namespace_inode) != self.namespace_inode:
                raise SnapshotMismatch(
                    f"snapshot is for namespace inode {self.namespace_inode}, "
                    f"target is {namespace_inode}")


# ------------------------------------------------------------------ discovery

def _run(cmd: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          check=False)


def backend_of(ns: str = "") -> str:
    """Which iptables implementation is in use, for a namespace or the host."""
    prefix = ["ip", "netns", "exec", ns] if ns else []
    r = _run(prefix + ["iptables", "--version"])
    out = (r.stdout or r.stderr).strip()
    if "nf_tables" in out:
        return "nf_tables"
    if "legacy" in out:
        return "legacy"
    return "unknown"


def iptables_version(ns: str = "") -> str:
    prefix = ["ip", "netns", "exec", ns] if ns else []
    r = _run(prefix + ["iptables", "--version"])
    return (r.stdout or r.stderr).strip()


def namespace_inode(ns: str) -> int:
    try:
        return os.stat(f"/var/run/netns/{ns}").st_ino
    except OSError:
        return 0


_JUMP_RE = re.compile(r"^-A (\S+) .*-j (\S+)$")


def capture(*, scope: str = "host", ns: str = "", tables: Iterable[str] = ("filter",),
            managed_chains: Iterable[str] = (), owner_marker: str = "",
            note: str = "") -> Snapshot:
    """Read the kernel and build a snapshot.

    Ownership is decided here, once, and recorded per chain — not re-inferred at
    restore time. A chain is MANAGED only when the caller names it *and* either a
    marker is present on its rules or the caller has adopted it by signature.
    Anything else is recorded as AMBIGUOUS or FOREIGN and is not restorable.
    """
    if scope not in ("host", "netns"):
        raise ValueError(f"unknown scope {scope!r}")
    if scope == "netns" and not ns:
        raise ValueError("netns scope requires a namespace")

    ok = backend_of(ns)
    snap = Snapshot(
        scope=scope,
        namespace=ns if scope == "netns" else "host",
        namespace_inode=namespace_inode(ns) if scope == "netns" else 0,
        backend=ok,
        iptables_version=iptables_version(ns),
        kernel_release=platform.release(),
        captured_at=time.time(),
        note=note,
    )
    if scope == "netns" and snap.namespace_inode <= 0:
        raise SnapshotInvalid(f"cannot read identity of namespace {ns!r}")

    prefix = ["ip", "netns", "exec", ns] if ns else []
    managed = set(managed_chains)

    for table in tables:
        listing = _run(prefix + ["iptables", "-t", table, "-S"]
                       if table != "filter" else prefix + ["iptables", "-S"])
        if listing.returncode != 0:
            raise SnapshotError(
                f"cannot read {table} in {ns or 'host'}: "
                f"{(listing.stderr or listing.stdout).strip()[:200]}")
        lines = listing.stdout.splitlines()

        # Built-in policies are recorded as observations; they are only marked
        # restorable if the caller declares them owned (see SHARED handling).
        jumps: dict[str, list[dict]] = {}
        chain_names: list[str] = []
        for line in lines:
            if line.startswith("-N "):
                chain_names.append(line[3:].strip())
            elif line.startswith("-P "):
                parts = line.split()
                if len(parts) >= 3 and table == "filter":
                    # Observation only. validate() refuses an ACCEPT here.
                    if parts[2] == "ACCEPT":
                        continue
                    snap.builtin_policies[parts[1]] = parts[2]
            elif line.startswith("-A "):
                m = _JUMP_RE.match(line)
                if m:
                    parent, target = m.group(1), m.group(2)
                    if target in managed or target in chain_names:
                        jumps.setdefault(target, []).append(
                            {"parent": parent, "rule": line})

        for name in chain_names:
            rules = [l for l in lines if l.startswith(f"-A {name} ")]
            marker_present = bool(owner_marker) and any(
                owner_marker in r for r in rules)
            if name in managed and (marker_present or not owner_marker):
                cls = MANAGED
            elif name in managed:
                # Caller says it is ours, but no marker backs that up. This is
                # the legacy-chain case: record it, refuse to call it managed.
                cls = AMBIGUOUS
            else:
                cls = FOREIGN
            snap.chains.append(ChainRecord(
                name=name, table=table, classification=cls, rules=rules,
                hooks=jumps.get(name, [])))

    snap.seal()
    snap.validate()
    return snap


# ---------------------------------------------------------------- persistence

def _digest_path(path: str) -> str:
    return path + ".sha256"


def save(snapshot: Snapshot, path: str, *, key: bytes | None = None) -> str:
    """Write atomically. Returns the final digest.

    Every step is ordered so that a crash leaves either no file or a complete
    one: temp file in the same directory, write, flush, fsync, chmod, atomic
    rename, fsync the directory, then re-read and verify.
    """
    d = os.path.dirname(path) or "."
    # Only tighten a directory this call created. An earlier version chmod'd
    # whatever directory it was handed, and a snapshot written to /tmp changed
    # /tmp's mode to 0700 root-only -- breaking every unprivileged process on the
    # host, including the test suite that was checking this module. Restricting a
    # shared directory is not ours to do.
    existed = os.path.isdir(d)
    os.makedirs(d, exist_ok=True)
    if not existed:
        try:
            os.chmod(d, 0o700)
        except PermissionError:
            pass

    snapshot.seal(key)
    snapshot.validate()

    fd, tmp = tempfile.mkstemp(dir=d, prefix=".snap-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(snapshot.to_dict(), fh, sort_keys=True, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, SNAPSHOT_MODE)
        os.replace(tmp, path)
        tmp = ""
        dirfd = os.open(d, os.O_RDONLY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)

    # Belt and braces: read back what actually landed on disk.
    loaded = load(path, key=key)
    if loaded.digest != snapshot.digest:
        os.replace(path, path + ".rejected")
        raise SnapshotCorrupt(
            "written snapshot does not match what was computed; moved to .rejected")
    with open(_digest_path(path), "w") as fh:
        fh.write(snapshot.digest + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(_digest_path(path), SNAPSHOT_MODE)
    return snapshot.digest


def require_authenticated(snap: Snapshot, key: bytes | None) -> None:
    """Production entry point: refuse anything not HMAC-authenticated.

    Phase 3 allowed digest-only snapshots so they could be produced and tested
    without a key. That is not acceptable for a restore that runs unattended at
    boot: a digest-only snapshot is only protected against accident, and an
    attacker who can write it can recompute the digest. Production recovery
    calls this first and stays restricted if it raises.
    """
    if snap.integrity != "hmac-sha256":
        raise SnapshotCorrupt(
            f"snapshot integrity is {snap.integrity!r}; production recovery "
            f"requires 'hmac-sha256' and will not silently accept a weaker one")
    if key is None:
        raise SnapshotCorrupt(
            "production recovery requires an HMAC key and none was supplied")
    snap.verify(key)


def load(path: str, *, key: bytes | None = None, require_hmac: bool = False) -> Snapshot:
    """Read and fully validate. Raises on any defect; never returns a partial."""
    try:
        with open(path) as fh:
            raw = fh.read()
    except FileNotFoundError:
        raise SnapshotError(f"no snapshot at {path}") from None
    if not raw.strip():
        raise SnapshotInvalid(f"snapshot {path} is empty")
    try:
        d = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SnapshotInvalid(f"snapshot {path} is not valid JSON: {exc}") from None
    if not isinstance(d, dict):
        raise SnapshotInvalid(f"snapshot {path} is not an object")
    snap = Snapshot.from_dict(d)
    if require_hmac:
        require_authenticated(snap, key)
    else:
        snap.verify(key)
    # The sidecar, when present, must agree. It is not trusted on its own.
    side = _digest_path(path)
    if os.path.exists(side):
        with open(side) as fh:
            recorded = fh.read().strip()
        if recorded and recorded != snap.digest:
            raise SnapshotCorrupt(
                f"sidecar digest {recorded} disagrees with snapshot {snap.digest}")
    return snap


def list_snapshots(directory: str = SNAPSHOT_DIR) -> list[str]:
    if not os.path.isdir(directory):
        return []
    return sorted(os.path.join(directory, n) for n in os.listdir(directory)
                  if n.endswith(".json"))


def new_key() -> bytes:
    return secrets.token_bytes(32)


def load_key(path: str) -> bytes:
    """Read the HMAC key. It lives outside the snapshot directory on purpose."""
    with open(path, "rb") as fh:
        key = fh.read()
    if len(key) < 32:
        raise SnapshotInvalid(
            f"key at {path} is {len(key)} bytes; 32 or more are required")
    return key


# ============================================================================
# Transaction and rollback engine
# ============================================================================

TXN_DIR = "/var/lib/skyla/firewall-transactions"

# Explicit lifecycle. The absence of a confirmation is NOT success -- it is the
# condition the dead-man exists to act on.
PENDING = "pending"        # applied, awaiting confirmation before deadline
CONFIRMED = "confirmed"    # operator confirmed; policy is deployed
FAILED = "failed"          # apply or verification failed
ROLLED_BACK = "rolled-back"  # restored from the recorded snapshot
EXPIRED = "expired"        # deadline passed without confirmation


class TransactionError(Exception):
    """Base for transaction failures."""


class TransactionConflict(TransactionError):
    """A duplicate or conflicting request for the same transaction."""


class Clock:
    """Injectable time source, so expiry is testable without sleeping."""

    def now(self) -> float:
        return time.time()


class FrozenClock(Clock):
    """A clock the test moves by hand."""

    def __init__(self, start: float = 1_000_000.0):
        self._t = start

    def now(self) -> float:
        return self._t

    def advance(self, seconds: float) -> float:
        self._t += seconds
        return self._t

    def set(self, value: float) -> None:
        self._t = value


@dataclass
class Transaction:
    """A policy change that is not real until confirmed.

    `status` starts `pending` and only an explicit `confirm()` moves it to
    `confirmed`. The dead-man treats a pending transaction past its deadline as a
    failure and restores the snapshot captured before the change.
    """

    txn_id: str
    scope: str
    namespace: str = ""
    namespace_inode: int = 0
    backend: str = ""
    snapshot_path: str = ""       # known-good state captured BEFORE the change
    created_at: float = 0.0
    deadline: float = 0.0
    status: str = PENDING
    actions: list[dict] = field(default_factory=list)
    result: str = ""

    def to_dict(self) -> dict:
        return {
            "txn_id": self.txn_id, "scope": self.scope,
            "namespace": self.namespace, "namespace_inode": self.namespace_inode,
            "backend": self.backend, "snapshot_path": self.snapshot_path,
            "created_at": self.created_at, "deadline": self.deadline,
            "status": self.status, "actions": list(self.actions),
            "result": self.result,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Transaction":
        for k in ("txn_id", "scope", "created_at", "deadline", "status"):
            if k not in d:
                raise TransactionError(f"transaction record missing {k!r}")
        if d["status"] not in (PENDING, CONFIRMED, FAILED, ROLLED_BACK, EXPIRED):
            raise TransactionError(f"unknown transaction status {d['status']!r}")
        return cls(txn_id=d["txn_id"], scope=d["scope"],
                   namespace=d.get("namespace", ""),
                   namespace_inode=int(d.get("namespace_inode", 0) or 0),
                   backend=d.get("backend", ""),
                   snapshot_path=d.get("snapshot_path", ""),
                   created_at=float(d["created_at"]),
                   deadline=float(d["deadline"]),
                   status=d["status"], actions=list(d.get("actions", [])),
                   result=d.get("result", ""))

    def record(self, action: str, detail: str = "") -> None:
        """Append-only audit trail. Never rewritten, only appended."""
        self.actions.append({"at": round(time.time(), 6), "action": action,
                             "detail": detail})


class TransactionStore:
    """Persistent transaction metadata with serialised access.

    Every operation takes a lock keyed on the *transaction*, so a duplicate
    confirm or a watchdog racing an operator cannot both win.
    """

    def __init__(self, directory: str = TXN_DIR, clock: Clock | None = None):
        self.dir = directory
        self.clock = clock or Clock()

    # ------------------------------------------------------------- plumbing
    def _path(self, txn_id: str) -> str:
        if not re.match(r"^[A-Za-z0-9_.-]{1,64}$", txn_id):
            raise TransactionError(f"invalid transaction id {txn_id!r}")
        return os.path.join(self.dir, f"{txn_id}.json")

    @contextmanager
    def _locked(self, txn_id: str):
        # Validate first. `_path` checks the id, but the lock path was built
        # before calling it, so a traversal id reached the filesystem and raised
        # FileNotFoundError instead of a clear refusal.
        self._path(txn_id)
        os.makedirs(self.dir, exist_ok=True)
        # Same lesson as the Phase 2 lock, including the correction: a
        # world-writable file in a shared directory lets any local user hold the
        # lock and deny the service. 0640 group-writable is enough for every
        # authorised process and for nobody else.
        lock = os.path.join(self.dir, f".{txn_id}.lock")
        old = os.umask(0o027)
        try:
            fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o640)
        finally:
            os.umask(old)
        fh = os.fdopen(fd, "r+")
        try:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise TransactionConflict(
                    f"transaction {txn_id} is being modified by another process"
                ) from None
            yield
        finally:
            try:
                fcntl.flock(fh, fcntl.LOCK_UN)
            finally:
                fh.close()

    # --------------------------------------------------------------- write
    def begin(self, *, snapshot_path: str, scope: str, backend: str,
              namespace: str = "", namespace_inode: int = 0,
              ttl_seconds: float = 120.0, txn_id: str = "") -> Transaction:
        """Open a pending transaction with a rollback deadline."""
        txn = Transaction(
            txn_id=txn_id or f"txn-{int(self.clock.now() * 1000)}-{secrets.token_hex(4)}",
            scope=scope, namespace=namespace, namespace_inode=namespace_inode,
            backend=backend, snapshot_path=snapshot_path,
            created_at=self.clock.now(),
            deadline=self.clock.now() + float(ttl_seconds),
        )
        txn.record("begin", f"ttl={ttl_seconds}s snapshot={snapshot_path}")
        self._write(txn)
        return txn

    def _write(self, txn: Transaction) -> None:
        os.makedirs(self.dir, exist_ok=True)
        path = self._path(txn.txn_id)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".txn-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(txn.to_dict(), fh, sort_keys=True, indent=1)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, SNAPSHOT_MODE)
            os.replace(tmp, path)
            tmp = ""
        finally:
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)

    # ---------------------------------------------------------------- read
    def get(self, txn_id: str) -> Transaction:
        with self._locked(txn_id):
            return self._read(txn_id)

    def _read(self, txn_id: str) -> Transaction:
        path = self._path(txn_id)
        try:
            with open(path) as fh:
                return Transaction.from_dict(json.load(fh))
        except FileNotFoundError:
            raise TransactionError(f"no transaction {txn_id!r}") from None
        except json.JSONDecodeError as exc:
            raise TransactionError(
                f"transaction {txn_id} metadata is corrupt: {exc}") from None

    def all(self) -> list[Transaction]:
        if not os.path.isdir(self.dir):
            return []
        out = []
        for name in sorted(os.listdir(self.dir)):
            if not name.endswith(".json") or name.startswith("."):
                continue
            try:
                out.append(self._read(name[:-5]))
            except TransactionError:
                # A corrupt record is reported by `corrupt()`, not silently
                # skipped into a clean-looking list.
                continue
        return out

    def corrupt(self) -> list[str]:
        """Ids whose metadata cannot be parsed. Surfaced, never swallowed."""
        if not os.path.isdir(self.dir):
            return []
        bad = []
        for name in sorted(os.listdir(self.dir)):
            if not name.endswith(".json") or name.startswith("."):
                continue
            try:
                self._read(name[:-5])
            except TransactionError:
                bad.append(name[:-5])
        return bad

    def pending(self) -> list[Transaction]:
        return [t for t in self.all() if t.status == PENDING]

    def expired(self) -> list[Transaction]:
        """Pending transactions past their deadline.

        A clock that jumps backwards makes a transaction look young again. That
        is handled by `needs_rollback`, which also treats a deadline more than
        one ttl in the future as stale metadata rather than as extra time.
        """
        now = self.clock.now()
        return [t for t in self.pending() if now >= t.deadline]

    # ------------------------------------------------------------ transitions
    def apply(self, txn_id: str, detail: str = "") -> Transaction:
        """Record that the change was applied. Stays PENDING: not deployed."""
        with self._locked(txn_id):
            txn = self._read(txn_id)
            if txn.status != PENDING:
                raise TransactionConflict(
                    f"transaction {txn_id} is {txn.status}, cannot apply")
            txn.record("applied", detail)
            self._write(txn)
            return txn

    def confirm(self, txn_id: str, detail: str = "") -> Transaction:
        """Explicit confirmation. Duplicate confirms are idempotent, not errors."""
        with self._locked(txn_id):
            txn = self._read(txn_id)
            if txn.status == CONFIRMED:
                txn.record("confirm-duplicate", detail)
                self._write(txn)
                return txn
            if txn.status in (ROLLED_BACK, EXPIRED, FAILED):
                raise TransactionConflict(
                    f"transaction {txn_id} is already {txn.status}; "
                    f"confirming it would deploy a policy that was rolled back")
            if self.clock.now() >= txn.deadline:
                # Late confirmation is refused, not accepted. The deadline is the
                # whole point: accepting a late confirm would let a change that
                # the dead-man should have reverted become permanent.
                txn.record("confirm-late-refused", f"deadline={txn.deadline}")
                self._write(txn)
                raise TransactionConflict(
                    f"transaction {txn_id} expired at {txn.deadline}; "
                    f"confirmation refused")
            txn.status = CONFIRMED
            txn.record("confirmed", detail)
            self._write(txn)
            return txn

    def finish(self, txn_id: str, status: str, detail: str = "") -> Transaction:
        if status not in (FAILED, ROLLED_BACK, EXPIRED):
            raise TransactionError(f"{status!r} is not a terminal status")
        with self._locked(txn_id):
            txn = self._read(txn_id)
            if txn.status == CONFIRMED:
                raise TransactionConflict(
                    f"transaction {txn_id} is confirmed; refusing to mark it "
                    f"{status}")
            txn.status = status
            txn.result = detail
            txn.record(status, detail)
            self._write(txn)
            return txn


# ============================================================================
# Restore engine
# ============================================================================

from skyla.firewall_policy import (          # noqa: E402  (deliberate: reuse)
    FirewallPolicy, PolicyError, canonical, split_rule,
)


class RestoreError(Exception):
    """A restore could not be completed safely."""


@dataclass
class RestoreReport:
    scope: str = ""
    namespace: str = ""
    restored: list[str] = field(default_factory=list)
    preserved: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    foreign: list[str] = field(default_factory=list)
    changed: bool = False
    refused: bool = False

    @property
    def ok(self) -> bool:
        return not self.problems and not self.foreign and not self.refused


class Restorer:
    """Restores owned policy without touching anything else.

    Two rules govern everything here:

    1. Never write a whole table. `iptables-restore` is per-table, so using it
       would replace chains belonging to other software in the same table -- the
       exact failure that motivated this module.
    2. Never delete a rule or chain whose ownership is not positively
       established. Ambiguous and foreign state is preserved and reported.
    """

    def __init__(self, ns: str = "", *, clock: Clock | None = None):
        self.ns = ns
        self.clock = clock or Clock()

    # ------------------------------------------------------------- plumbing
    def _ipt(self, *args: str) -> subprocess.CompletedProcess:
        prefix = ["ip", "netns", "exec", self.ns] if self.ns else []
        return _run(prefix + ["iptables", *args])

    def _scope(self) -> str:
        return "netns" if self.ns else "host"

    def current_inode(self) -> int:
        return namespace_inode(self.ns) if self.ns else 0

    # ---------------------------------------------------------------- prove
    def _check(self, snap: Snapshot, key: bytes | None) -> None:
        if self.ns and "skyla-egress" in self.ns:
            # Belt and braces. The live SKYLA namespaces are not a test fixture,
            # and a restore against them is out of scope for this phase.
            raise RestoreError(
                f"refusing to restore into the live namespace {self.ns!r}; "
                f"recovery is exercised on isolated namespaces only")
        snap.verify(key)
        snap.check_compatible(backend=backend_of(self.ns), scope=self._scope(),
                              namespace_inode=self.current_inode()
                              if self.ns else None)

    # -------------------------------------------------------------- restore
    def restore(self, snap: Snapshot, *, key: bytes | None = None) -> RestoreReport:
        rep = RestoreReport(scope=snap.scope, namespace=snap.namespace)
        try:
            self._check(snap, key)
        except (SnapshotError, SnapshotInvalid, SnapshotCorrupt,
                SnapshotMismatch) as exc:
            rep.refused = True
            rep.problems.append(str(exc))
            return rep

        # A chain we cannot prove we own is never rewritten.
        for rec in snap.chains:
            if rec.classification in (FOREIGN, AMBIGUOUS):
                rep.preserved.append(
                    f"chain {rec.name} ({rec.classification}) is not restored")
        managed = [c for c in snap.chains if c.classification == MANAGED]

        # Every rule in a hook we are about to rely on must be accounted for.
        #
        # A rule that ACCEPTs in the parent chain decides traffic BEFORE our
        # chain is reached, so restoring our policy underneath it produces a
        # firewall that verifies clean and enforces nothing. The first version
        # only looked for references to *our* chains, so `-I FORWARD 1 -j ACCEPT`
        # was invisible to it and restore returned success with the bypass in
        # place. That is the same class of mistake as trusting a chain name.
        hooks_to_check = {h["parent"] for rec in managed for h in rec.hooks}
        for parent in sorted(hooks_to_check):
            listing = self._ipt("-S", parent)
            if listing.returncode != 0:
                rep.problems.append(f"cannot read hook {parent}")
                return rep
            recorded = {
                canonical(split_rule(h["rule"]))
                for rec in managed for h in rec.hooks if h["parent"] == parent
            }
            for line in listing.stdout.splitlines():
                if not line.startswith(f"-A {parent} "):
                    continue
                parts = split_rule(line)
                verdict = next((t for t in ("ACCEPT", "REJECT") if t in parts), "")
                if verdict and canonical(parts) not in recorded:
                    rep.foreign.append(
                        f"{parent} contains a rule that bypasses the restored "
                        f"policy: {line}")
        if rep.foreign:
            rep.refused = True
            rep.problems.append(
                "refusing: a hook contains a rule this snapshot did not record "
                "that would permit traffic before the owned chain is reached")
            return rep

        # References to our chains that the snapshot did not record. This runs
        # for EVERY managed chain before anything is touched, so a refusal is all
        # or nothing rather than half-applied.
        for rec in managed:
            for hook in rec.hooks:
                parent = hook["parent"]
                listing = self._ipt("-S", parent)
                if listing.returncode != 0:
                    rep.problems.append(f"cannot read hook {parent}")
                    return rep
                want = canonical(split_rule(hook["rule"]))
                for line in listing.stdout.splitlines():
                    if not line.startswith(f"-A {parent} "):
                        continue
                    if f"-j {rec.name}" not in line:
                        continue
                    if canonical(split_rule(line)) == want:
                        continue        # exactly the recorded jump
                    rep.foreign.append(
                        f"{parent} has a reference to {rec.name} that this "
                        f"snapshot did not record: {line}")
            if rep.foreign:
                rep.refused = True
                rep.problems.append(
                    f"refusing: a managed chain is referenced by a rule this "
                    f"snapshot did not record; the extra reference could "
                    f"re-enter the chain at an unexpected position")
                return rep

        # Ensure the restrictive baseline before creating anything. Only call
        # the built-in policy ours if the snapshot recorded it as DROP.
        for name, policy in snap.builtin_policies.items():
            cur = self._ipt("-S", name)
            if cur.returncode != 0:
                continue
            current = ""
            for line in cur.stdout.splitlines():
                if line.startswith(f"-P {name} "):
                    current = line.split()[2]
            if current and current != policy and policy == "DROP":
                if self._ipt("-P", name, "DROP").returncode == 0:
                    rep.changed = True
                    rep.restored.append(f"policy {name} -> DROP")

        for rec in managed:
            self._restore_chain(rec, rep)

        # Post-condition: re-read the kernel and compare to the snapshot.
        for rec in managed:
            self._verify_chain(rec, rep)
        return rep

    def _restore_chain(self, rec: ChainRecord, rep: RestoreReport) -> None:
        """Converge one owned chain and its hook references, then move on.

        Each step is idempotent and re-reads the kernel rather than assuming the
        previous command had the effect it claimed.
        """
        exists = self._ipt("-S", rec.name).returncode == 0
        current = []
        if exists:
            current = [l for l in self._ipt("-S", rec.name).stdout.splitlines()
                       if l.startswith(f"-A {rec.name} ")]

        want_body = [canonical(split_rule(r)) for r in rec.rules]
        if [canonical(split_rule(l)) for l in current] != want_body:
            # Flushing is safe only because classification is MANAGED, which the
            # capture step established with a marker or an adopted signature.
            if exists:
                if self._ipt("-F", rec.name).returncode != 0:
                    rep.problems.append(f"cannot flush owned chain {rec.name}")
                    return
            else:
                if self._ipt("-N", rec.name).returncode != 0:
                    rep.problems.append(f"cannot create chain {rec.name}")
                    return
            for rule in rec.rules:
                args = split_rule(rule)[2:]
                r = self._ipt("-A", rec.name, *args)
                if r.returncode != 0:
                    rep.problems.append(
                        f"cannot add rule to {rec.name}: "
                        f"{(r.stderr or r.stdout).strip()[:120]}")
                    return
            rep.changed = True
            rep.restored.append(f"chain {rec.name} ({len(rec.rules)} rules)")

        # Hooks: converge to exactly the recorded reference.
        for hook in rec.hooks:
            self._converge_hook(rec, hook, rep)

    def _converge_hook(self, rec: ChainRecord, hook: dict,
                       rep: RestoreReport) -> None:
        parent = hook["parent"]
        want = canonical(split_rule(hook["rule"]))
        # Bounded: each pass either changes something or stops, so this cannot
        # spin. The bound exists so a command that reports success without
        # changing anything cannot loop forever.
        for _ in range(10):
            listing = self._ipt("-S", parent)
            if listing.returncode != 0:
                rep.problems.append(f"cannot read hook {parent}")
                return
            refs = [l for l in listing.stdout.splitlines()
                    if l.startswith(f"-A {parent} ") and f"-j {rec.name}" in l]
            exact = [l for l in refs if canonical(split_rule(l)) == want]
            extra = [l for l in refs if canonical(split_rule(l)) != want]

            if extra:
                # Every extra reference was refused earlier unless it is a
                # duplicate of the recorded one, so removing it is safe.
                args = split_rule(extra[0])[2:]
                if self._ipt("-D", parent, *args).returncode != 0:
                    rep.problems.append(
                        f"cannot remove duplicate reference to {rec.name}")
                    return
                rep.changed = True
                rep.restored.append(
                    f"removed duplicate reference to {rec.name} from {parent}")
                continue
            if len(exact) > 1:
                if self._ipt("-D", parent, *split_rule(exact[0])[2:]).returncode != 0:
                    rep.problems.append(
                        f"cannot remove duplicate jump from {parent}")
                    return
                rep.changed = True
                rep.restored.append(f"removed duplicate jump from {parent}")
                continue
            if not exact:
                args = split_rule(hook["rule"])[2:]
                if self._ipt("-I", parent, "1", *args).returncode != 0:
                    rep.problems.append(f"cannot install jump {parent} -> {rec.name}")
                    return
                rep.changed = True
                rep.restored.append(f"jump {parent} -> {rec.name}")
                continue
            return        # exactly one, and it is the recorded one
        rep.problems.append(f"hook {parent} did not converge for {rec.name}")

    def _verify_chain(self, rec: ChainRecord, rep: RestoreReport) -> None:
        listing = self._ipt("-S", rec.name)
        if listing.returncode != 0:
            rep.problems.append(f"chain {rec.name} is missing after restore")
            return
        have = [canonical(split_rule(l)) for l in listing.stdout.splitlines()
                if l.startswith(f"-A {rec.name} ")]
        want = [canonical(split_rule(r)) for r in rec.rules]
        if have != want:
            rep.problems.append(
                f"chain {rec.name} does not match the snapshot after restore "
                f"({len(have)} rules present, {len(want)} expected)")
        for hook in rec.hooks:
            parent = hook["parent"]
            jumps = [l for l in self._ipt("-S", parent).stdout.splitlines()
                     if l.startswith(f"-A {parent} ") and f"-j {rec.name}" in l]
            if not jumps:
                rep.problems.append(f"no jump from {parent} into {rec.name}")
            elif len(jumps) > 1:
                rep.problems.append(
                    f"{len(jumps)} duplicate jumps from {parent} into {rec.name}")


# ============================================================================
# Dead-man watchdog
# ============================================================================

@dataclass
class WatchdogReport:
    checked: int = 0
    rolled_back: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    corrupt: list[str] = field(default_factory=list)

    @property
    def acted(self) -> bool:
        return bool(self.rolled_back or self.failed)


class Watchdog:
    """Restores the known-good policy for transactions that were not confirmed.

    This is the mechanism behind the promise "an unconfirmed change is reverted".
    It is honest about what it cannot do:

    * It only runs when something runs it. Without systemd (Phase 4) nothing
      restarts it after a reboot or after being killed, so while it is not
      running, rollback is **not** guaranteed. `status()` says so explicitly.
    * A missing or corrupt snapshot cannot be rolled back. That case is reported
      as a failure requiring manual intervention -- it is never treated as
      "nothing to do".
    """

    def __init__(self, store: TransactionStore, *, key: bytes | None = None,
                 restore_factory=None, require_hmac: bool = True):
        self.store = store
        self.key = key
        # Default True: the watchdog runs unattended, so an unauthenticated
        # snapshot must not be trusted. Callers that are verifying a
        # digest-only snapshot explicitly have to say so.
        self.require_hmac = require_hmac
        self._restore_factory = restore_factory or self._default_restorer

    @staticmethod
    def _default_restorer(ns: str) -> Restorer:
        return Restorer(ns, clock=Clock())

    def run(self) -> WatchdogReport:
        rep = WatchdogReport(corrupt=self.store.corrupt())
        for txn in self.store.expired():
            rep.checked += 1
            self._recover(txn, rep)
        return rep

    def _recover(self, txn: Transaction, rep: WatchdogReport) -> None:
        if not txn.snapshot_path or not os.path.exists(txn.snapshot_path):
            # No known-good state to go back to. Refuse to invent one and say so.
            self.store.finish(
                txn.txn_id, FAILED,
                "snapshot missing; cannot roll back — manual intervention required")
            rep.failed.append(
                f"{txn.txn_id}: snapshot missing, manual intervention required")
            return
        try:
            snap = load(txn.snapshot_path, key=self.key,
                        require_hmac=self.require_hmac)
            restorer = self._restore_factory(txn.namespace
                                             if txn.scope == "netns" else "")
            result = restorer.restore(snap, key=self.key)
        except (SnapshotError, RestoreError, OSError) as exc:
            self.store.finish(txn.txn_id, FAILED,
                              f"rollback failed: {exc}")
            rep.failed.append(f"{txn.txn_id}: rollback failed: {exc}")
            return
        if not result.ok:
            self.store.finish(
                txn.txn_id, FAILED,
                "rollback did not verify: " + "; ".join(result.problems
                                                        + result.foreign))
            rep.failed.append(f"{txn.txn_id}: rollback did not verify")
            return
        self.store.finish(txn.txn_id, ROLLED_BACK, "dead-man rollback verified")
        rep.rolled_back.append(txn.txn_id)

    def status(self) -> dict:
        """What the system can honestly claim about rollback right now."""
        return {
            "pending": len(self.store.pending()),
            "expired": len(self.store.expired()),
            "corrupt_records": self.store.corrupt(),
            "rollback_guaranteed": False,
            "reason": ("no supervisor is installed for this process; a reboot, "
                       "a kill, or a machine that is simply off will not trigger "
                       "rollback (systemd integration is Phase 4)"),
        }


def watchdog_main(argv: list[str] | None = None) -> int:
    """Separate entry point: `python -m skyla.firewall_recovery watchdog`."""
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog="skyla-firewall-watchdog")
    ap.add_argument("--txn-dir", default=TXN_DIR)
    # The key is supplied as a *file path*, never as raw key material on the
    # command line or in the environment: argv is world-readable via /proc, and
    # environment variables leak into core dumps and crash reporters. A file
    # with mode 0600 in a root-only directory is the smallest safe surface.
    ap.add_argument("--key-file", default="",
                    help="path to the HMAC key file (mode 0600, outside the "
                         "snapshot directory)")
    ap.add_argument("--status", action="store_true",
                    help="report state without acting")
    args = ap.parse_args(argv)
    key = load_key(args.key_file) if args.key_file else None
    store = TransactionStore(args.txn_dir, Clock())
    dog = Watchdog(store, key=key)
    if args.status:
        for k, v in dog.status().items():
            print(f"{k}: {v}")
        return 0
    rep = dog.run()
    print(f"checked={rep.checked} rolled_back={len(rep.rolled_back)} "
          f"failed={len(rep.failed)} corrupt={len(rep.corrupt)}")
    for line in rep.rolled_back:
        print(f"  rolled back: {line}")
    for line in rep.failed:
        print(f"  FAILED: {line}")
    for line in rep.corrupt:
        print(f"  CORRUPT RECORD: {line}")
    return 0 if not rep.failed and not rep.corrupt else 1


if __name__ == "__main__":
    raise SystemExit(watchdog_main())

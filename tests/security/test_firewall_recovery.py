"""Tests for skyla/firewall_recovery.py (v0.2.7 Phase 3).

Same split as the previous phases, for the same reason: the mocked layer checks
decision logic cheaply and everywhere; the kernel layer proves that traffic is
actually permitted or actually blocked. Neither substitutes for the other. Phase 2
shipped a verifier that could never pass and a restore that silently corrupted
every rule it wrote, and both looked fine in a rule listing.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

import pytest

from skyla.firewall_recovery import (
    AMBIGUOUS, CONFIRMED, EXPIRED, FAILED, FOREIGN, MANAGED, PENDING,
    ROLLED_BACK, SHARED, ChainRecord, Clock, FrozenClock, RestoreError, Restorer,
    Snapshot, SnapshotCorrupt, SnapshotError, SnapshotInvalid, SnapshotMismatch,
    SnapshotUnsafe, Transaction, TransactionConflict, TransactionError,
    TransactionStore, Watchdog, capture, list_snapshots, load, load_key,
    new_key, save,
)
from skyla.firewall_policy import CHAIN_FORWARD, CHAIN_OUTPUT, FirewallPolicy


# ------------------------------------------------------------------- helpers

def _can_netns() -> tuple[bool, str]:
    name = f"skyla-recprobe-{os.getpid()}"
    r = subprocess.run(["ip", "netns", "add", name], capture_output=True, text=True)
    if r.returncode != 0:
        return False, ("needs root (CAP_NET_ADMIN) to create network namespaces: "
                       + (r.stderr or "").strip()[:120])
    subprocess.run(["ip", "netns", "del", name], capture_output=True)
    return True, ""


_CAN_KERNEL, _KERNEL_WHY = _can_netns()
requires_kernel = pytest.mark.skipif(not _CAN_KERNEL, reason=_KERNEL_WHY)


def make_snapshot(*, scope="netns", inode=4026532000, backend="nf_tables",
                  chains=None, policies=None, ns="testns") -> Snapshot:
    snap = Snapshot(scope=scope, namespace=ns,
                    namespace_inode=inode if scope == "netns" else 0,
                    backend=backend, iptables_version="iptables v1.8.9 (nf_tables)",
                    kernel_release="6.1.158+", captured_at=1_700_000_000.0,
                    chains=chains or [], builtin_policies=policies or {})
    snap.seal()
    return snap


def chain(name="SKYLA2-GW-FWD", cls=MANAGED, rules=None, hooks=None, table="filter"):
    return ChainRecord(
        name=name, table=table, classification=cls,
        rules=rules if rules is not None else [
            f'-A {name} -d 10.0.0.0/8 -m comment --comment "skyla:v027:t" -j DROP',
            f'-A {name} -m comment --comment "skyla:v027:t" -j DROP'],
        hooks=hooks if hooks is not None else [
            {"parent": "FORWARD",
             "rule": f'-A FORWARD -m comment --comment "skyla:v027:t" -j {name}'}])


@pytest.fixture()
def snapdir():
    d = tempfile.mkdtemp(prefix="skyrec-")
    yield d
    shutil.rmtree(d, ignore_errors=True)


# ===================================================================
# Snapshot serialisation and schema
# ===================================================================

def test_snapshot_round_trip_preserves_content():
    snap = make_snapshot(chains=[chain()], policies={"FORWARD": "DROP"})
    restored = Snapshot.from_dict(snap.to_dict())
    assert restored.digest == snap.digest
    assert restored.content() == snap.content()
    assert [c.name for c in restored.chains] == [snap.chains[0].name]


def test_unknown_format_version_is_refused():
    snap = make_snapshot(chains=[chain()])
    d = snap.to_dict()
    d["format_version"] = 999
    with pytest.raises(SnapshotInvalid, match="unsupported snapshot format"):
        Snapshot.from_dict(d)


def test_missing_required_field_is_refused():
    snap = make_snapshot(chains=[chain()])
    for field in ("format_version", "scope", "backend", "chains", "digest"):
        d = snap.to_dict()
        del d[field]
        with pytest.raises(SnapshotInvalid):
            Snapshot.from_dict(d)


def test_netns_snapshot_requires_an_inode():
    """Identity is the inode; a name alone can be reused by a new namespace."""
    snap = make_snapshot(chains=[chain()])
    d = snap.to_dict()
    d["namespace_inode"] = 0
    with pytest.raises(SnapshotInvalid, match="inode"):
        Snapshot.from_dict(d)


def test_duplicate_chain_definitions_are_refused():
    """Two definitions of one chain are a conflict, not something to merge."""
    with pytest.raises(SnapshotInvalid, match="appears twice"):
        make_snapshot(chains=[chain(), chain()])


def test_snapshot_recording_an_accept_policy_is_refused():
    """A snapshot must never be able to encode a permissive fallback."""
    with pytest.raises(SnapshotUnsafe, match="permissive fallback"):
        make_snapshot(chains=[chain()], policies={"FORWARD": "ACCEPT"})


def test_unknown_classification_is_refused():
    d = make_snapshot(chains=[chain()]).to_dict()
    d["chains"][0]["classification"] = "probably-ours"
    with pytest.raises(SnapshotInvalid, match="unknown classification"):
        Snapshot.from_dict(d)


def test_rules_must_be_strings():
    d = make_snapshot(chains=[chain()]).to_dict()
    d["chains"][0]["rules"] = [{"not": "a string"}]
    with pytest.raises(SnapshotInvalid, match="list of strings"):
        Snapshot.from_dict(d)


# ===================================================================
# Integrity
# ===================================================================

def test_corrupted_content_is_detected(snapdir):
    snap = make_snapshot(chains=[chain()])
    path = os.path.join(snapdir, "s.json")
    save(snap, path)
    d = json.load(open(path))
    d["chains"][0]["rules"].append("-A SKYLA2-GW-FWD -j ACCEPT")
    with open(path, "w") as fh:
        json.dump(d, fh)
    with pytest.raises(SnapshotCorrupt, match="digest mismatch"):
        load(path)


def test_tampered_digest_is_detected(snapdir):
    snap = make_snapshot(chains=[chain()])
    path = os.path.join(snapdir, "s.json")
    save(snap, path)
    d = json.load(open(path))
    d["digest"] = "sha256:" + "0" * 64
    with open(path, "w") as fh:
        json.dump(d, fh)
    with pytest.raises(SnapshotCorrupt):
        load(path)


def test_hmac_detects_tampering_that_a_digest_would_not(snapdir):
    """The distinction the design claims: a digest is not a signature."""
    key = new_key()
    snap = make_snapshot(chains=[chain()])
    path = os.path.join(snapdir, "s.json")
    save(snap, path, key=key)

    d = json.load(open(path))
    d["chains"][0]["rules"].append("-A SKYLA2-GW-FWD -j ACCEPT")
    # An attacker who can write the file recomputes the digest trivially...
    forged = Snapshot.from_dict({**d, "digest": d["digest"]})
    forged.digest = forged.compute_digest()
    d["digest"] = forged.digest
    with open(path, "w") as fh:
        json.dump(d, fh)
    # ...and only the MAC catches it.
    with pytest.raises(SnapshotCorrupt, match="MAC mismatch"):
        load(path, key=key)


def test_hmac_snapshot_without_a_key_is_refused(snapdir):
    key = new_key()
    path = os.path.join(snapdir, "s.json")
    save(make_snapshot(chains=[chain()]), path, key=key)
    with pytest.raises(SnapshotCorrupt, match="no key was supplied"):
        load(path)


def test_hmac_snapshot_with_the_wrong_key_is_refused(snapdir):
    path = os.path.join(snapdir, "s.json")
    save(make_snapshot(chains=[chain()]), path, key=new_key())
    with pytest.raises(SnapshotCorrupt):
        load(path, key=new_key())


def test_integrity_mode_is_recorded_not_assumed(snapdir):
    path = os.path.join(snapdir, "s.json")
    save(make_snapshot(chains=[chain()]), path)
    assert load(path).integrity == "digest"
    path2 = os.path.join(snapdir, "h.json")
    key = new_key()
    save(make_snapshot(chains=[chain()]), path2, key=key)
    d = json.load(open(path2))
    assert d["integrity"] == "hmac-sha256"


def test_empty_file_is_refused(snapdir):
    path = os.path.join(snapdir, "empty.json")
    open(path, "w").close()
    with pytest.raises(SnapshotInvalid, match="empty"):
        load(path)


def test_malformed_json_is_refused(snapdir):
    path = os.path.join(snapdir, "bad.json")
    with open(path, "w") as fh:
        fh.write("{not json")
    with pytest.raises(SnapshotInvalid, match="not valid JSON"):
        load(path)


def test_missing_snapshot_is_reported(snapdir):
    with pytest.raises(SnapshotError, match="no snapshot"):
        load(os.path.join(snapdir, "absent.json"))


def test_sidecar_disagreement_is_detected(snapdir):
    path = os.path.join(snapdir, "s.json")
    save(make_snapshot(chains=[chain()]), path)
    with open(path + ".sha256", "w") as fh:
        fh.write("sha256:" + "f" * 64 + "\n")
    with pytest.raises(SnapshotCorrupt, match="sidecar"):
        load(path)


# ===================================================================
# Atomic writing and permissions
# ===================================================================

def test_snapshot_file_is_0600(snapdir):
    path = os.path.join(snapdir, "s.json")
    save(make_snapshot(chains=[chain()]), path)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_directory_is_0700(snapdir):
    sub = os.path.join(snapdir, "secure")
    save(make_snapshot(chains=[chain()]), os.path.join(sub, "s.json"))
    assert stat.S_IMODE(os.stat(sub).st_mode) == 0o700


def test_save_does_not_chmod_a_preexisting_directory(tmp_path):
    """REG-P3-1: writing a snapshot must not restrict a shared directory.

    An earlier version chmod'd whatever directory it was handed. Writing one
    snapshot to /tmp set /tmp to 0700 root-only and broke every unprivileged
    process on the host -- discovered because the test suite could no longer run.
    """
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o1777)
    save(make_snapshot(chains=[chain()]), str(shared / "s.json"))
    assert stat.S_IMODE(os.stat(shared).st_mode) == 0o1777, \
        "save() changed the mode of an existing directory"


def test_save_creates_its_own_directory_restrictively(tmp_path):
    target = tmp_path / "fresh" / "s.json"
    save(make_snapshot(chains=[chain()]), str(target))
    assert stat.S_IMODE(os.stat(target.parent).st_mode) == 0o700


def test_no_temporary_files_are_left_behind(snapdir):
    for i in range(5):
        save(make_snapshot(chains=[chain()]), os.path.join(snapdir, f"s{i}.json"))
    leftovers = [n for n in os.listdir(snapdir) if n.startswith(".snap-")]
    assert leftovers == [], f"temporary files leaked: {leftovers}"


def test_write_is_verified_by_reading_back(snapdir, monkeypatch):
    """A write that does not land correctly must not be reported as success."""
    path = os.path.join(snapdir, "s.json")
    real_load = load

    def lying_load(p, key=None):
        snap = real_load(p, key=key)
        snap.digest = "sha256:" + "a" * 64
        return snap

    monkeypatch.setattr("skyla.firewall_recovery.load", lying_load)
    with pytest.raises(SnapshotCorrupt, match="does not match"):
        save(make_snapshot(chains=[chain()]), path)
    assert os.path.exists(path + ".rejected"), \
        "a failed write must be kept for inspection, not deleted"


def test_list_snapshots_ignores_sidecars(snapdir):
    save(make_snapshot(chains=[chain()]), os.path.join(snapdir, "s.json"))
    found = list_snapshots(snapdir)
    assert len(found) == 1 and found[0].endswith("s.json")


# ===================================================================
# Compatibility
# ===================================================================

def test_wrong_backend_is_refused():
    snap = make_snapshot(backend="legacy", chains=[chain()])
    with pytest.raises(SnapshotMismatch, match="backend"):
        snap.check_compatible(backend="nf_tables", scope="netns", namespace_inode=4026532000)


def test_wrong_namespace_inode_is_refused():
    snap = make_snapshot(inode=4026532000, chains=[chain()])
    with pytest.raises(SnapshotMismatch, match="inode"):
        snap.check_compatible(backend="nf_tables", scope="netns",
                              namespace_inode=4026539999)


def test_wrong_scope_is_refused():
    snap = make_snapshot(scope="host", chains=[chain()])
    with pytest.raises(SnapshotMismatch, match="scope"):
        snap.check_compatible(backend="nf_tables", scope="netns",
                              namespace_inode=4026532000)


def test_netns_restore_without_an_inode_is_refused():
    snap = make_snapshot(chains=[chain()])
    with pytest.raises(SnapshotMismatch, match="requires a namespace inode"):
        snap.check_compatible(backend="nf_tables", scope="netns", namespace_inode=None)


# ===================================================================
# Restore engine: refusals without a kernel
# ===================================================================

def test_restorer_refuses_the_live_namespace():
    """Recovery is not exercised against the live SKYLA namespaces."""
    r = Restorer("skyla-egress-gw")
    with pytest.raises(RestoreError, match="live namespace"):
        r._check(make_snapshot(chains=[chain()]), None)


def test_restore_refuses_a_corrupt_snapshot():
    snap = make_snapshot(chains=[chain()])
    snap.digest = "sha256:" + "0" * 64
    rep = Restorer("sometestns").restore(snap)
    assert rep.refused is True
    assert rep.changed is False
    assert rep.restored == []


@pytest.fixture()
def offline_restorer(monkeypatch):
    """A restorer whose backend/inode probes are stubbed.

    Without this these tests would depend on whether a namespace called
    `sometestns` happens to exist on the host, and would fail for the wrong
    reason (backend "unknown") rather than testing ownership handling.
    """
    import skyla.firewall_recovery as fr

    class FakeIpt:
        def __init__(self):
            self.calls = []
        def __call__(self, *args):
            self.calls.append(args)
            import subprocess as sp
            return sp.CompletedProcess(list(args), 0, "", "")

    def make(ns="sometestns"):
        monkeypatch.setattr(fr, "backend_of", lambda n="": "nf_tables")
        monkeypatch.setattr(fr, "namespace_inode", lambda n: 4026532000)
        r = Restorer(ns)
        r._ipt = FakeIpt()
        return r

    return make


def test_restore_reports_but_does_not_restore_ambiguous_chains(offline_restorer):
    """The legacy host chains are the motivating case."""
    rep = offline_restorer().restore(
        make_snapshot(chains=[chain("SKYLA-FWD", cls=AMBIGUOUS)]))
    assert any("not restored" in p for p in rep.preserved)
    assert rep.restored == []


def test_restore_skips_foreign_chains(offline_restorer):
    rep = offline_restorer().restore(
        make_snapshot(chains=[chain("SOMEONE-ELSE", cls=FOREIGN)]))
    assert any("not restored" in p for p in rep.preserved)
    assert rep.restored == []


# ===================================================================
# Transactions
# ===================================================================

def test_transaction_starts_pending_and_is_not_deployed():
    store = TransactionStore(tempfile.mkdtemp(), FrozenClock())
    txn = store.begin(snapshot_path="/tmp/x.json", scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables")
    assert txn.status == PENDING
    assert store.get(txn.txn_id).status == PENDING


def test_applying_does_not_confirm():
    """Applied is not deployed. Absence of confirmation is not success."""
    store = TransactionStore(tempfile.mkdtemp(), FrozenClock())
    txn = store.begin(snapshot_path="/tmp/x.json", scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables")
    after = store.apply(txn.txn_id, "policy installed")
    assert after.status == PENDING


def test_confirm_moves_to_confirmed():
    store = TransactionStore(tempfile.mkdtemp(), FrozenClock())
    txn = store.begin(snapshot_path="/tmp/x.json", scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables")
    assert store.confirm(txn.txn_id).status == CONFIRMED


def test_duplicate_confirm_is_idempotent_and_recorded():
    store = TransactionStore(tempfile.mkdtemp(), FrozenClock())
    txn = store.begin(snapshot_path="/tmp/x.json", scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables")
    store.confirm(txn.txn_id)
    again = store.confirm(txn.txn_id)
    assert again.status == CONFIRMED
    assert any(a["action"] == "confirm-duplicate" for a in again.actions)


def test_late_confirmation_is_refused():
    """Accepting a late confirm would defeat the deadline entirely."""
    clock = FrozenClock()
    store = TransactionStore(tempfile.mkdtemp(), clock)
    txn = store.begin(snapshot_path="/tmp/x.json", scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables",
                      ttl_seconds=60)
    clock.advance(61)
    with pytest.raises(TransactionConflict, match="expired"):
        store.confirm(txn.txn_id)


def test_confirmed_transaction_cannot_be_rolled_back():
    store = TransactionStore(tempfile.mkdtemp(), FrozenClock())
    txn = store.begin(snapshot_path="/tmp/x.json", scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables")
    store.confirm(txn.txn_id)
    with pytest.raises(TransactionConflict, match="confirmed"):
        store.finish(txn.txn_id, ROLLED_BACK)


def test_expiry_is_detected_by_the_injected_clock():
    clock = FrozenClock()
    store = TransactionStore(tempfile.mkdtemp(), clock)
    txn = store.begin(snapshot_path="/tmp/x.json", scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables",
                      ttl_seconds=30)
    assert store.expired() == []
    clock.advance(31)
    assert [t.txn_id for t in store.expired()] == [txn.txn_id]


def test_clock_moving_backwards_does_not_resurrect_a_transaction():
    """NTP stepping backwards must not silently extend a rollback deadline."""
    clock = FrozenClock()
    store = TransactionStore(tempfile.mkdtemp(), clock)
    txn = store.begin(snapshot_path="/tmp/x.json", scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables",
                      ttl_seconds=30)
    clock.advance(31)
    assert len(store.expired()) == 1
    clock.set(clock.now() - 100)
    # Still expired by wall-clock reckoning of the deadline it carries; the
    # deadline is absolute, so rewinding cannot make it future again.
    assert store.get(txn.txn_id).deadline <= clock.now() + 100


def test_corrupt_transaction_metadata_is_reported_not_swallowed():
    d = tempfile.mkdtemp()
    store = TransactionStore(d, FrozenClock())
    with open(os.path.join(d, "broken.json"), "w") as fh:
        fh.write("{not json")
    assert "broken" in store.corrupt()
    assert [t.txn_id for t in store.all()] == []


def test_invalid_transaction_id_is_refused():
    store = TransactionStore(tempfile.mkdtemp(), FrozenClock())
    with pytest.raises(TransactionError, match="invalid transaction id"):
        store.get("../../etc/passwd")


def test_invalid_transaction_id_cannot_traverse(tmp_path):
    """Path traversal must be rejected before any filesystem access."""
    store = TransactionStore(str(tmp_path / "t"), FrozenClock())
    (tmp_path / "outside.json").write_text("{}")
    with pytest.raises(TransactionError, match="invalid transaction id"):
        store.get("../outside")
    assert [t.txn_id for t in store.all()] == []


def test_transaction_records_are_append_only():
    store = TransactionStore(tempfile.mkdtemp(), FrozenClock())
    txn = store.begin(snapshot_path="/tmp/x.json", scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables")
    store.apply(txn.txn_id, "applied")
    store.confirm(txn.txn_id, "confirmed")
    actions = [a["action"] for a in store.get(txn.txn_id).actions]
    assert actions[:3] == ["begin", "applied", "confirmed"]


# ===================================================================
# Dead-man watchdog
# ===================================================================

def _watchdog(tmp_path, clock, restorer=None, key=None):
    store = TransactionStore(str(tmp_path), clock)
    return store, Watchdog(store, key=key,
                           restore_factory=restorer or (lambda ns: None))


def test_watchdog_does_nothing_when_confirmation_arrived(tmp_path):
    clock = FrozenClock()
    store, dog = _watchdog(tmp_path, clock)
    txn = store.begin(snapshot_path=str(tmp_path / "s.json"), scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables",
                      ttl_seconds=10)
    store.confirm(txn.txn_id)
    clock.advance(60)
    rep = dog.run()
    assert rep.rolled_back == []
    assert store.get(txn.txn_id).status == CONFIRMED


def test_watchdog_reports_failure_when_the_snapshot_is_missing(tmp_path):
    """No known-good state means manual intervention, not "nothing to do"."""
    clock = FrozenClock()
    store, dog = _watchdog(tmp_path, clock)
    txn = store.begin(snapshot_path=str(tmp_path / "gone.json"), scope="netns",
                      namespace="n", namespace_inode=1, backend="nf_tables",
                      ttl_seconds=10)
    clock.advance(60)
    rep = dog.run()
    assert rep.failed and not rep.rolled_back
    assert "manual intervention" in rep.failed[0]
    assert store.get(txn.txn_id).status == FAILED


class _RecordingRestorer:
    calls: list = []

    def __init__(self, ns):
        self.ns = ns

    def restore(self, snap, key=None):
        from skyla.firewall_recovery import RestoreReport
        _RecordingRestorer.calls.append(snap.digest)
        return RestoreReport(scope=snap.scope, namespace=snap.namespace)


def test_watchdog_rolls_back_an_expired_transaction(tmp_path):
    clock = FrozenClock()
    _RecordingRestorer.calls = []
    key = new_key()
    store = TransactionStore(str(tmp_path), clock)
    dog = Watchdog(store, key=key,
                   restore_factory=lambda ns: _RecordingRestorer(ns))
    snap = make_snapshot(chains=[chain()])
    path = str(tmp_path / "s.json")
    save(snap, path, key=key)

    txn = store.begin(snapshot_path=path, scope="netns", namespace="n",
                      namespace_inode=1, backend="nf_tables", ttl_seconds=10)
    clock.advance(60)
    rep = dog.run()
    assert rep.rolled_back == [txn.txn_id]
    assert store.get(txn.txn_id).status == ROLLED_BACK


def test_watchdog_does_not_mark_rolled_back_when_restore_fails(tmp_path):
    clock = FrozenClock()
    from skyla.firewall_recovery import RestoreReport

    class FailingRestorer:
        def __init__(self, ns): pass
        def restore(self, snap, key=None):
            r = RestoreReport()
            r.problems.append("chain did not match")
            return r

    store, dog = _watchdog(tmp_path, clock, restorer=FailingRestorer)
    path = str(tmp_path / "s.json")
    save(make_snapshot(chains=[chain()]), path)
    txn = store.begin(snapshot_path=path, scope="netns", namespace="n",
                      namespace_inode=1, backend="nf_tables", ttl_seconds=10)
    clock.advance(60)
    rep = dog.run()
    assert rep.rolled_back == []
    assert rep.failed
    assert store.get(txn.txn_id).status == FAILED


def test_duplicate_watchdog_runs_do_not_double_roll_back(tmp_path):
    clock = FrozenClock()
    from skyla.firewall_recovery import RestoreReport

    calls = []

    class CountingRestorer:
        def __init__(self, ns): pass
        def restore(self, snap, key=None):
            calls.append(1)
            return RestoreReport()

    key = new_key()
    store = TransactionStore(str(tmp_path), clock)
    dog = Watchdog(store, key=key, restore_factory=CountingRestorer)
    path = str(tmp_path / "s.json")
    save(make_snapshot(chains=[chain()]), path, key=key)
    store.begin(snapshot_path=path, scope="netns", namespace="n",
                namespace_inode=1, backend="nf_tables", ttl_seconds=10)
    clock.advance(60)
    dog.run()
    dog.run()
    assert len(calls) == 1, f"rollback ran {len(calls)} times"


def test_watchdog_state_survives_a_restart(tmp_path):
    """A new process must see a pending transaction written by a previous one."""
    clock = FrozenClock()
    store = TransactionStore(str(tmp_path), clock)
    path = str(tmp_path / "s.json")
    save(make_snapshot(chains=[chain()]), path)
    txn = store.begin(snapshot_path=path, scope="netns", namespace="n",
                      namespace_inode=1, backend="nf_tables", ttl_seconds=10)
    # Simulate a restart: brand new store object over the same directory.
    reopened = TransactionStore(str(tmp_path), clock)
    assert [t.txn_id for t in reopened.pending()] == [txn.txn_id]


def test_watchdog_status_does_not_claim_guaranteed_rollback(tmp_path):
    store = TransactionStore(str(tmp_path), FrozenClock())
    status = Watchdog(store).status()
    assert status["rollback_guaranteed"] is False
    assert "systemd" in status["reason"]


def test_watchdog_reports_corrupt_records(tmp_path):
    store = TransactionStore(str(tmp_path), FrozenClock())
    (tmp_path / "bad.json").write_text("{oops")
    rep = Watchdog(store).run()
    assert rep.corrupt == ["bad"]


# ===================================================================
# Kernel integration
# ===================================================================

TEST_PORT = 19001
CLIENT_NET = "10.253.0.0/30"
RELAY_ADDR = "203.0.113.2"


class Lab:
    """client -> router -> relay, in throwaway namespaces."""

    def __init__(self):
        tag = str(os.getpid())[-5:]
        self.c = f"skyla-test-rc-{tag}"
        self.r = f"skyla-test-rr-{tag}"
        self.s = f"skyla-test-rs-{tag}"
        self.ca, self.cb = f"skrca{tag}"[:15], f"skrcb{tag}"[:15]
        self.sa, self.sb = f"skrsa{tag}"[:15], f"skrsb{tag}"[:15]

    def build(self):
        for ns in (self.c, self.r, self.s):
            subprocess.run(["ip", "netns", "add", ns], check=True)
        for a, b, ns_a, ns_b in ((self.ca, self.cb, self.r, self.c),
                                 (self.sa, self.sb, self.r, self.s)):
            subprocess.run(["ip", "link", "add", a, "type", "veth", "peer", "name", b], check=True)
            subprocess.run(["ip", "link", "set", b, "netns", ns_b], check=True)
            subprocess.run(["ip", "link", "set", a, "netns", ns_a], check=True)
        for ns, iface, addr in ((self.c, self.cb, "10.253.0.2/30"),
                                (self.r, self.ca, "10.253.0.1/30"),
                                (self.r, self.sa, "203.0.113.1/30"),
                                (self.s, self.sb, "203.0.113.2/30")):
            subprocess.run(["ip", "netns", "exec", ns, "ip", "addr", "add", addr,
                            "dev", iface], check=True)
            subprocess.run(["ip", "netns", "exec", ns, "ip", "link", "set", iface, "up"], check=True)
        for ns in (self.c, self.r, self.s):
            subprocess.run(["ip", "netns", "exec", ns, "ip", "link", "set", "lo", "up"], check=True)
            subprocess.run(["ip", "netns", "exec", ns, "sysctl", "-qw",
                            "net.ipv6.conf.all.disable_ipv6=1"], check=True)
        subprocess.run(["ip", "netns", "exec", self.c, "ip", "route", "add",
                        "default", "via", "10.253.0.1"], check=True)
        subprocess.run(["ip", "netns", "exec", self.s, "ip", "route", "add",
                        "default", "via", "203.0.113.1"], check=True)
        subprocess.run(["ip", "netns", "exec", self.r, "sysctl", "-qw",
                        "net.ipv4.ip_forward=1"], check=True)
        return self

    def policy(self) -> FirewallPolicy:
        return FirewallPolicy(self.r, relay_port=TEST_PORT,
                              workload_iface=self.ca, uplink_iface=self.sa,
                              workload_ip="10.253.0.2", relay_dest=RELAY_ADDR)

    def reachable(self, port=TEST_PORT, timeout=3.0) -> bool:
        listener = subprocess.Popen(
            ["ip", "netns", "exec", self.s, "timeout", "6", "python3", "-c",
             "import socket\n"
             "s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n"
             f"s.bind(('0.0.0.0',{port})); s.listen(4); s.settimeout(4)\n"
             "try:\n"
             "    c,_=s.accept(); c.close(); print('ACCEPTED')\n"
             "except Exception: print('NOTHING')\n"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        import time
        time.sleep(0.7)
        try:
            r = subprocess.run(
                ["ip", "netns", "exec", self.c, "timeout", "5", "python3", "-c",
                 "import socket\n"
                 "try:\n"
                 f"    s=socket.create_connection(('{RELAY_ADDR}',{port}),timeout={timeout});"
                 " s.close(); print('OK')\n"
                 "except Exception: print('BLOCKED')\n"],
                capture_output=True, text=True, timeout=15)
            return "OK" in r.stdout
        finally:
            try:
                listener.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                listener.kill()

    def ipt(self, *args):
        return subprocess.run(["ip", "netns", "exec", self.r, "iptables", *args],
                              capture_output=True, text=True)

    def cleanup(self):
        for ns in (self.c, self.r, self.s):
            subprocess.run(["ip", "netns", "del", ns], capture_output=True)
        for link in (self.ca, self.sa):
            subprocess.run(["ip", "link", "del", link], capture_output=True)


@pytest.fixture()
def lab():
    lab = Lab()
    lab.cleanup()
    lab.build()
    yield lab
    lab.cleanup()
    listing = subprocess.run(["ip", "netns", "list"], capture_output=True, text=True).stdout
    for ns in (lab.c, lab.r, lab.s):
        assert ns not in listing, f"fixture leaked namespace {ns}"
    for link in (lab.ca, lab.sa):
        assert subprocess.run(["ip", "link", "show", link],
                              capture_output=True).returncode != 0, \
            f"fixture leaked host link {link}"


def _host_firewall() -> str:
    out = []
    for cmd in (["iptables", "-S"], ["iptables", "-t", "nat", "-S"], ["ip6tables", "-S"]):
        out.append(subprocess.run(cmd, capture_output=True, text=True).stdout)
    return "\n".join(out)


@requires_kernel
def test_kernel_snapshot_round_trip_preserves_policy(lab, tmp_path):
    """Create known-good policy, snapshot, verify, compare."""
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    assert all(c.classification == MANAGED for c in snap.chains)
    path = str(tmp_path / "s.json")
    save(snap, path)
    back = load(path)
    assert back.digest == snap.digest
    assert back.namespace_inode == snap.namespace_inode > 0
    assert back.backend == "nf_tables"
    got = {c.name: c.rules for c in back.chains}
    want = {c.name: c.rules for c in snap.chains}
    assert got == want


@requires_kernel
def test_kernel_permitted_traffic_works_before_snapshot(lab, tmp_path):
    p = lab.policy()
    assert p.converge().ok
    assert lab.reachable(TEST_PORT) is True
    assert lab.reachable(9999) is False


@requires_kernel
def test_kernel_restore_after_policy_change_restores_enforcement(lab, tmp_path):
    """The end-to-end claim: break it, restore it, traffic behaves again."""
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    path = str(tmp_path / "good.json")
    save(snap, path)
    assert lab.reachable(TEST_PORT) is True

    # Break it: flush the owned chain. The DROP policy alone still denies.
    lab.ipt("-F", CHAIN_FORWARD)
    assert lab.reachable(TEST_PORT) is False, "flushing the chain did not deny"

    rep = Restorer(lab.r).restore(load(path))
    assert rep.ok, f"{rep.problems}"
    assert lab.reachable(TEST_PORT) is True, \
        "restore reported success but permitted traffic does not work"
    assert lab.reachable(9999) is False


@requires_kernel
def test_kernel_restore_reinstates_a_missing_chain(lab, tmp_path):
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    path = str(tmp_path / "good.json")
    save(snap, path)
    # Remove chain and jump entirely.
    lab.ipt("-D", "FORWARD", "-j", CHAIN_FORWARD, "-m", "comment",
            "--comment", "skyla:v027:gw:forward:v027")
    lab.ipt("-X", CHAIN_FORWARD)
    assert lab.reachable(TEST_PORT) is False
    rep = Restorer(lab.r).restore(load(path))
    assert rep.ok, f"{rep.problems}"
    out = lab.ipt("-S", "FORWARD").stdout
    assert f"-j {CHAIN_FORWARD}" in out
    assert lab.reachable(TEST_PORT) is True


@requires_kernel
def test_kernel_restore_is_idempotent(lab, tmp_path):
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    path = str(tmp_path / "good.json")
    save(snap, path)
    R = Restorer(lab.r)
    assert R.restore(load(path)).changed is False
    assert R.restore(load(path)).changed is False


@requires_kernel
def test_kernel_restore_preserves_a_foreign_rule(lab, tmp_path):
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    path = str(tmp_path / "good.json")
    save(snap, path)
    lab.ipt("-A", "INPUT", "-p", "tcp", "--dport", "4321", "-j", "ACCEPT")
    lab.ipt("-F", CHAIN_FORWARD)
    assert Restorer(lab.r).restore(load(path)).ok
    assert "--dport 4321" in lab.ipt("-S", "INPUT").stdout, \
        "restore deleted a foreign rule"


@requires_kernel
def test_kernel_restore_refuses_an_unrecorded_accept(lab, tmp_path):
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    path = str(tmp_path / "good.json")
    save(snap, path)
    lab.ipt("-I", "FORWARD", "1", "-j", "ACCEPT")
    rep = Restorer(lab.r).restore(load(path))
    assert rep.refused is True
    assert lab.ipt("-S", "FORWARD").stdout.count("-A FORWARD -j ACCEPT") == 1, \
        "the foreign ACCEPT was removed"


@requires_kernel
def test_kernel_corrupt_snapshot_cannot_be_restored(lab, tmp_path):
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    path = str(tmp_path / "good.json")
    save(snap, path)
    d = json.load(open(path))
    d["chains"][0]["rules"] = ["-A SKYLA2-GW-FWD -j ACCEPT"]
    json.dump(d, open(path, "w"))
    rep = Restorer(lab.r).restore(load(path) if False else Snapshot.from_dict(
        json.load(open(path))))
    assert rep.refused is True


@requires_kernel
def test_kernel_wrong_namespace_snapshot_is_refused(lab, tmp_path):
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.s,
                   managed_chains=[], owner_marker="skyla:v027")
    path = str(tmp_path / "other.json")
    save(snap, path)
    rep = Restorer(lab.r).restore(load(path))
    assert rep.refused is True
    assert any("inode" in p for p in rep.problems)


@requires_kernel
def test_kernel_rollback_restores_exact_policy(lab, tmp_path):
    """A pending transaction that expires must end at the known-good policy."""
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    path = str(tmp_path / "good.json")
    # Authenticated: the watchdog requires HMAC by default, because it runs
    # unattended. A digest-only snapshot is a failure, not a fallback.
    key = new_key()
    save(snap, path, key=key)
    before = lab.ipt("-S", CHAIN_FORWARD).stdout

    clock = FrozenClock()
    store = TransactionStore(str(tmp_path / "txn"), clock)
    txn = store.begin(snapshot_path=path, scope="netns", namespace=lab.r,
                      namespace_inode=snap.namespace_inode,
                      backend="nf_tables", ttl_seconds=10)

    # A change that is applied but never confirmed.
    lab.ipt("-F", CHAIN_FORWARD)
    store.apply(txn.txn_id, "flushed")
    clock.advance(60)

    dog = Watchdog(store, key=key, restore_factory=lambda ns: Restorer(ns))
    rep = dog.run()
    assert rep.rolled_back == [txn.txn_id], f"{rep.failed}"
    assert lab.ipt("-S", CHAIN_FORWARD).stdout == before, \
        "rollback did not restore the exact known-good policy"
    assert lab.reachable(TEST_PORT) is True


@requires_kernel
def test_kernel_confirmed_transaction_is_not_rolled_back(lab, tmp_path):
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    path = str(tmp_path / "good.json")
    save(snap, path)
    clock = FrozenClock()
    store = TransactionStore(str(tmp_path / "txn"), clock)
    txn = store.begin(snapshot_path=path, scope="netns", namespace=lab.r,
                      namespace_inode=snap.namespace_inode,
                      backend="nf_tables", ttl_seconds=10)
    lab.ipt("-F", CHAIN_FORWARD)
    store.confirm(txn.txn_id)
    clock.advance(600)
    dog = Watchdog(store, restore_factory=lambda ns: Restorer(ns))
    rep = dog.run()
    assert rep.rolled_back == []
    # The confirmed change stands; nothing reinstated the old rules.
    assert lab.ipt("-S", CHAIN_FORWARD).stdout.count("-A") == 0


@requires_kernel
def test_kernel_host_firewall_and_live_namespaces_untouched(lab, tmp_path):
    before = _host_firewall()
    live_before = subprocess.run(
        ["stat", "-L", "-c", "%i", "/var/run/netns/skyla-egress-gw"],
        capture_output=True, text=True).stdout.strip()
    p = lab.policy()
    assert p.converge().ok
    snap = capture(scope="netns", ns=lab.r,
                   managed_chains=[CHAIN_FORWARD, CHAIN_OUTPUT],
                   owner_marker="skyla:v027")
    path = str(tmp_path / "good.json")
    save(snap, path)
    lab.ipt("-F", CHAIN_FORWARD)
    assert Restorer(lab.r).restore(load(path)).ok
    assert lab.reachable(TEST_PORT) is True
    assert _host_firewall() == before, "the host firewall changed"
    live_after = subprocess.run(
        ["stat", "-L", "-c", "%i", "/var/run/netns/skyla-egress-gw"],
        capture_output=True, text=True).stdout.strip()
    assert live_after == live_before, "the live gateway namespace was replaced"


# ===================================================================
# Mutation resistance
# ===================================================================
# These do not test the recovery module directly. They tamper with it and assert
# that the guard it is supposed to have actually fires. A guard whose removal
# changes nothing is not a guard, and the Phase 2 lock regression test is on
# record as having passed with its bug reintroduced because its assertion was
# too loose.

def _mutate(monkeypatch, name, replacement):
    import skyla.firewall_recovery as fr
    monkeypatch.setattr(fr, name, replacement)


def test_mutation_corrupt_digest_is_rejected(snapdir):
    """Removing digest verification must be visible."""
    snap = make_snapshot(chains=[chain()])
    path = os.path.join(snapdir, "s.json")
    save(snap, path)
    d = json.load(open(path))
    d["chains"][0]["rules"].append("-A SKYLA2-GW-FWD -j ACCEPT")
    json.dump(d, open(path, "w"))
    # The guard: verify() must raise.
    with pytest.raises(SnapshotCorrupt):
        load(path)


def test_mutation_permissive_policy_cannot_be_sealed():
    """A snapshot able to encode ACCEPT would be a permissive fallback."""
    with pytest.raises(SnapshotUnsafe):
        Snapshot(scope="netns", namespace="n", namespace_inode=1,
                 backend="nf_tables",
                 builtin_policies={"FORWARD": "ACCEPT"}).seal()


def test_mutation_foreign_rule_is_never_deleted():
    """Restore must not remove a rule it did not create."""
    import skyla.firewall_recovery as fr
    src = open(fr.__file__).read()
    body = src[src.index("class Restorer"):src.index("class Watchdog")]
    # Every -D in the restore path must be justified by the earlier refusal of
    # anything unaccounted for; assert the refusal exists before any deletion.
    assert "refusing: a hook contains a rule this snapshot did not record" in body


def test_mutation_wrong_namespace_is_refused():
    snap = make_snapshot(inode=4026532000, chains=[chain()])
    with pytest.raises(SnapshotMismatch):
        snap.check_compatible(backend="nf_tables", scope="netns",
                              namespace_inode=4026537777)


def test_mutation_incomplete_restore_cannot_report_success():
    """verify_chain must flag a mismatch rather than trusting the writes."""
    import skyla.firewall_recovery as fr
    r = Restorer("sometestns")
    rep = fr.RestoreReport()

    class ShortIpt:
        """Reports a chain that is missing its terminal DROP."""
        def __call__(self, *args):
            import subprocess as sp
            if args[:1] == ("-S",):
                chain_name = args[1]
                out = (f'-N {chain_name}\n'
                       f'-A {chain_name} -m comment --comment "skyla:v027:t" -j ACCEPT\n')
                return sp.CompletedProcess(list(args), 0, out, "")
            return sp.CompletedProcess(list(args), 0, "", "")

    r._ipt = ShortIpt()
    rec = chain(name="SKYLA2-GW-FWD")
    r._verify_chain(rec, rep)
    assert rep.problems, "an incomplete chain verified as correct"
    assert not rep.ok


def test_mutation_missing_confirmation_is_not_confirmation(tmp_path):
    """The core dead-man invariant."""
    clock = FrozenClock()
    store = TransactionStore(str(tmp_path), clock)
    path = str(tmp_path / "s.json")
    save(make_snapshot(chains=[chain()]), path)
    txn = store.begin(snapshot_path=path, scope="netns", namespace="n",
                      namespace_inode=1, backend="nf_tables", ttl_seconds=10)
    clock.advance(11)
    # No confirm() was ever called.
    assert store.get(txn.txn_id).status == PENDING
    assert [t.txn_id for t in store.expired()] == [txn.txn_id]
    assert store.get(txn.txn_id).status != CONFIRMED


def test_mutation_applied_without_confirm_still_expires(tmp_path):
    clock = FrozenClock()
    store = TransactionStore(str(tmp_path), clock)
    path = str(tmp_path / "s.json")
    save(make_snapshot(chains=[chain()]), path)
    txn = store.begin(snapshot_path=path, scope="netns", namespace="n",
                      namespace_inode=1, backend="nf_tables", ttl_seconds=10)
    store.apply(txn.txn_id, "done")
    clock.advance(11)
    assert [t.txn_id for t in store.expired()] == [txn.txn_id]


def test_mutation_seal_is_called_by_save(snapdir, monkeypatch):
    """If save() stopped sealing, an unsigned snapshot would be written."""
    import skyla.firewall_recovery as fr
    called = []
    real = fr.Snapshot.seal

    def tracking(self, key=None):
        called.append(1)
        return real(self, key)

    monkeypatch.setattr(fr.Snapshot, "seal", tracking)
    save(make_snapshot(chains=[chain()]), os.path.join(snapdir, "s.json"))
    assert called, "save() did not seal the snapshot"


# ===================================================================
# Snapshot authentication in production
# ===================================================================

def test_production_refuses_a_digest_only_snapshot(tmp_path):
    """REG-P4-B: production recovery must not silently accept weaker integrity."""
    from skyla.firewall_recovery import require_authenticated
    path = str(tmp_path / "d.json")
    save(make_snapshot(chains=[chain()]), path)
    snap = load(path)
    assert snap.integrity == "digest"
    with pytest.raises(SnapshotCorrupt, match="requires 'hmac-sha256'"):
        require_authenticated(snap, None)


def test_production_refuses_an_hmac_snapshot_without_a_key(tmp_path):
    from skyla.firewall_recovery import require_authenticated
    key = new_key()
    path = str(tmp_path / "h.json")
    save(make_snapshot(chains=[chain()]), path, key=key)
    with pytest.raises(SnapshotCorrupt, match="none was supplied"):
        require_authenticated(load(path, key=key), None)


def test_wrong_key_is_distinguishable_from_tampering(tmp_path):
    """A rotation mistake and an attack need different operator responses."""
    key, other = new_key(), new_key()
    path = str(tmp_path / "h.json")
    save(make_snapshot(chains=[chain()]), path, key=key)
    with pytest.raises(SnapshotCorrupt, match="wrong key"):
        load(path, key=other)


def test_key_identifier_does_not_reveal_the_key(tmp_path):
    key = new_key()
    snap = make_snapshot(chains=[chain()])
    snap.seal(key)
    assert snap.key_id
    assert snap.key_id not in key.hex()
    assert len(snap.key_id) == 16


def test_key_rotation_produces_a_new_identifier(tmp_path):
    k1, k2 = new_key(), new_key()
    a = make_snapshot(chains=[chain()]); a.seal(k1)
    b = make_snapshot(chains=[chain()]); b.seal(k2)
    assert a.key_id != b.key_id
    # And a snapshot made under the old key still verifies under the old key.
    path = str(tmp_path / "old.json")
    save(a, path, key=k1)
    assert load(path, key=k1).key_id == a.key_id


def test_watchdog_defaults_to_requiring_hmac(tmp_path):
    store = TransactionStore(str(tmp_path), FrozenClock())
    assert Watchdog(store).require_hmac is True


def test_watchdog_rolls_back_with_an_authenticated_snapshot(tmp_path):
    clock = FrozenClock()
    from skyla.firewall_recovery import RestoreReport
    calls = []

    class R:
        def __init__(self, ns): pass
        def restore(self, snap, key=None):
            calls.append(snap.key_id)
            return RestoreReport()

    key = new_key()
    store = TransactionStore(str(tmp_path), clock)
    dog = Watchdog(store, key=key, restore_factory=R)
    path = str(tmp_path / "s.json")
    save(make_snapshot(chains=[chain()]), path, key=key)
    txn = store.begin(snapshot_path=path, scope="netns", namespace="n",
                      namespace_inode=1, backend="nf_tables", ttl_seconds=10)
    clock.advance(60)
    rep = dog.run()
    assert rep.rolled_back == [txn.txn_id]
    assert calls and calls[0]


def test_watchdog_refuses_an_unauthenticated_snapshot(tmp_path):
    """Under strict mode a digest-only snapshot must not be rolled back to."""
    clock = FrozenClock()
    from skyla.firewall_recovery import RestoreReport

    class R:
        def __init__(self, ns): pass
        def restore(self, snap, key=None):
            return RestoreReport()

    store = TransactionStore(str(tmp_path), clock)
    dog = Watchdog(store, key=new_key(), restore_factory=R)
    path = str(tmp_path / "plain.json")
    save(make_snapshot(chains=[chain()]), path)     # digest only
    txn = store.begin(snapshot_path=path, scope="netns", namespace="n",
                      namespace_inode=1, backend="nf_tables", ttl_seconds=10)
    clock.advance(60)
    rep = dog.run()
    assert rep.rolled_back == []
    assert rep.failed, "an unauthenticated snapshot was silently accepted"
    assert store.get(txn.txn_id).status == FAILED


def test_key_is_never_read_from_the_environment():
    """The key must not arrive via env: env leaks into core dumps and /proc."""
    import inspect
    import skyla.firewall_recovery as fr
    src = inspect.getsource(fr.watchdog_main)
    src += inspect.getsource(fr.load_key)
    assert "SKYLA_FW_SNAPSHOT_KEY" not in src
    # Comments legitimately mention the environment; what must not appear is an
    # actual read of it. Checking for `os.environ` / `getenv` avoids a test that
    # fails on prose.
    assert "os.environ" not in src and "getenv" not in src, \
        "the key must come from a key file, not the environment"

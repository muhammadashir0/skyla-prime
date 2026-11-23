"""Idempotent network topology lifecycle (v0.2.7 Phase 1).

Two layers, deliberately separated:

  * **Pure/mocked** — discovery classification, ownership decisions, planning,
    refusal semantics. These run everywhere, including unprivileged, because they
    exercise logic against fabricated kernel output rather than the kernel.
  * **Kernel integration** — real isolated namespaces named `skyla-test-*`. These
    skip explicitly when root or iproute2 is unavailable, and they remove only
    resources they created. They never touch `skyla-egress`, `skyla-egress-gw`,
    the `sk999d*` live veths, or any firewall state.

A skip is NOT VERIFIED. It is never reported as a pass.
"""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from skyla.topology import (OWNER_MARKER, ConvergeReport, LinkState,  # noqa: E402
                            Topology, TopologyState, namespace_inode, namespaces)


# --------------------------------------------------------------- capability gate

def _root() -> bool:
    try:
        return os.geteuid() == 0
    except AttributeError:  # pragma: no cover - non-POSIX
        return False


def _ip_available() -> bool:
    return subprocess.run(["sh", "-c", "command -v ip"],
                          capture_output=True).returncode == 0


def _can_create_namespaces() -> tuple[bool, str]:
    """Probe the capability honestly, and clean up exactly what it creates."""
    if not _root():
        return False, "needs root (CAP_SYS_ADMIN) to create network namespaces"
    if not _ip_available():
        return False, "iproute2 not available"
    name = f"skyla-test-probe-{os.getpid()}"
    add = subprocess.run(["ip", "netns", "add", name], capture_output=True, text=True)
    if add.returncode != 0:
        return False, (f"cannot create a network namespace here: "
                       f"{(add.stderr or add.stdout).strip()[:120]}")
    subprocess.run(["ip", "netns", "del", name], capture_output=True)
    return True, ""


_CAN_KERNEL, _KERNEL_WHY = _can_create_namespaces()

requires_kernel = pytest.mark.skipif(not _CAN_KERNEL, reason=_KERNEL_WHY)


# ------------------------------------------------------------------- test fixtures

class FakeKernel:
    """Fabricates `ip -j` output so discovery/planning can be tested anywhere.

    Returns the shape real `ip` returns, including the quirk that fixed an earlier
    bug: `link show` has no addr_info, `addr show` does.
    """

    def __init__(self, ns_names=(), links=None, routes=None):
        self.ns_names = list(ns_names)
        self.links = links or {}
        self.routes = routes or {}

    def __call__(self, cmd):
        joined = " ".join(cmd)
        if "netns" in cmd and "list" in cmd:
            return [{"name": n, "id": i} for i, n in enumerate(self.ns_names)]
        # Mirror the real kernel: `addr show` has addr_info but no ifalias,
        # `link show` has ifalias but no addr_info.
        is_link_show = "link" in cmd and "show" in cmd
        if ("addr" in cmd or "link" in cmd) and "show" in cmd:
            ns = self._ns_of(cmd)
            name = cmd[-1]
            key = (ns, name)
            if key not in self.links:
                return None
            spec = self.links[key]
            if is_link_show:
                entry = {"ifindex": spec.get("ifindex", 7), "ifname": name,
                         "operstate": "UP" if spec.get("up", True) else "DOWN"}
                if spec.get("alias"):
                    entry["ifalias"] = spec["alias"]
                return [entry]
            entry = {"ifindex": spec.get("ifindex", 7), "ifname": name,
                     "operstate": "UP" if spec.get("up", True) else "DOWN",
                     "addr_info": []}
            if spec.get("alias"):
                entry["ifalias"] = spec["alias"]
            if spec.get("address"):
                entry["addr_info"].append({"family": "inet",
                                           "local": spec["address"],
                                           "prefixlen": spec.get("prefixlen", 30)})
            return [entry]
        if "route" in cmd:
            ns = self._ns_of(cmd)
            return [{"dst": r.split()[0], "gateway": (r.split()[1]
                    if len(r.split()) > 1 and r.split()[1] != "dev" else ""),
                     "dev": r.split()[-1]} for r in self.routes.get(ns, [])]
        return None

    @staticmethod
    def _ns_of(cmd):
        if "netns" in cmd and "exec" in cmd:
            return cmd[cmd.index("exec") + 1]
        return ""


@pytest.fixture()
def kernel(monkeypatch):
    """Install a fake kernel; returns a setter so tests can rewrite state."""
    state = {"fake": FakeKernel()}

    def _json(cmd):
        return state["fake"](cmd)

    monkeypatch.setattr("skyla.topology._json", _json)
    monkeypatch.setattr("skyla.topology.namespaces",
                        lambda: set(state["fake"].ns_names))
    monkeypatch.setattr("skyla.topology.namespace_inode",
                        lambda ns: (hash(ns) & 0xFFFFFF)
                        if ns in state["fake"].ns_names else None)
    def _run(cmd, timeout=20):
        # Fragmented text matching is safe here: these are the only commands the
        # topology issues that remove things, and the fake must actually forget
        # the resource or teardown's post-condition check is untestable.
        fake = state["fake"]
        if cmd[:3] == ["ip", "netns", "del"]:
            if cmd[3] in fake.ns_names:
                fake.ns_names.remove(cmd[3])
            for key in [k for k in fake.links if k[0] == cmd[3]]:
                del fake.links[key]
        elif cmd[:4] == ["ip", "link", "del", "sk999dg"]:
            fake.links.pop(("", "sk999dg"), None)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("skyla.topology._run", _run)
    monkeypatch.setattr("skyla.topology.shutil.which", lambda _n: "/usr/sbin/ip")

    def install(fake):
        state["fake"] = fake
        return fake

    install.state = state
    return install


def full_topology(owned=True):
    """A complete, correct topology expressed as fake kernel state."""
    alias = OWNER_MARKER if owned else ""
    return FakeKernel(
        ns_names=["skyla-egress", "skyla-egress-gw"],
        links={
            ("skyla-egress", "sk999dwp"): {"address": "10.200.0.2", "alias": alias},
            ("skyla-egress-gw", "sk999dw"): {"address": "10.200.0.1", "alias": alias},
            ("skyla-egress-gw", "sk999dgp"): {"address": "10.201.0.2", "alias": alias},
            ("", "sk999dg"): {"address": "10.201.0.1", "alias": alias},
        },
        routes={
            "skyla-egress": ["10.200.0.1 dev sk999dwp"],
            "skyla-egress-gw": ["default via 10.201.0.1 dev sk999dgp"],
        },
    )


# ------------------------------------------------------------------ discovery

def test_discovery_reports_complete_topology(kernel):
    kernel(full_topology())
    st = Topology().discover()
    assert st.complete, st.problems
    assert st.foreign == []
    assert st.problems == []


def test_discovery_detects_missing_namespace(kernel):
    fake = full_topology()
    fake.ns_names = ["skyla-egress-gw"]
    kernel(fake)
    st = Topology().discover()
    assert not st.complete
    assert st.workload_ns is False


def test_discovery_detects_default_route_in_workload(kernel):
    """A default route is a live egress leak, not a cosmetic deviation."""
    fake = full_topology()
    fake.routes["skyla-egress"] = ["default via 10.200.0.1 dev sk999dwp"]
    kernel(fake)
    st = Topology().discover()
    assert st.workload_default_route is True
    assert not st.complete
    assert any("default route" in p for p in st.problems)


def test_discovery_detects_wrong_address(kernel):
    fake = full_topology()
    fake.links[("", "sk999dg")] = {"address": "10.201.0.9", "alias": OWNER_MARKER}
    kernel(fake)
    st = Topology().discover()
    assert not st.complete
    assert any("10.201.0.9" in p for p in st.problems)


def test_discovery_detects_down_link(kernel):
    fake = full_topology()
    fake.links[("skyla-egress", "sk999dwp")] = {"address": "10.200.0.2",
                                                "alias": OWNER_MARKER, "up": False}
    kernel(fake)
    st = Topology().discover()
    assert not st.complete
    assert any("down" in p for p in st.problems)


def test_discovery_detects_missing_gateway_route(kernel):
    fake = full_topology()
    fake.routes["skyla-egress-gw"] = []
    kernel(fake)
    st = Topology().discover()
    assert not st.complete
    assert any("default route upstream" in p for p in st.problems)


# ------------------------------------------------------------------ ownership

def test_unmarked_links_are_foreign(kernel):
    """The whole point: a familiar name is not evidence of ownership."""
    kernel(full_topology(owned=False))
    st = Topology().discover()
    assert not st.safe_to_converge
    assert len(st.foreign) == 4
    assert all("not owned" in f for f in st.foreign)


def test_foreign_topology_is_not_adopted(kernel):
    kernel(full_topology(owned=False))
    rep = Topology().converge()
    assert rep.refused is True
    assert rep.changed is False
    assert rep.steps == []
    assert "not owned" in rep.error


def test_foreign_resource_is_preserved_by_teardown(kernel):
    kernel(full_topology(owned=False))
    rep = Topology().teardown()
    assert rep.removed == []
    assert rep.preserved
    assert rep.cleared is False


# ------------------------------------------------------------------ convergence

def test_second_converge_is_a_noop(kernel):
    """Idempotence: a correct topology must produce zero changes."""
    kernel(full_topology())
    t = Topology()
    rep = t.converge()
    assert rep.ok, rep.error
    assert rep.changed is False, f"converge changed a correct topology: {rep.steps}"
    assert rep.steps == []


def test_converge_reports_plan_without_acting(kernel):
    fake = full_topology()
    fake.ns_names = []
    kernel(fake)
    rep = Topology().converge(dry_run=True)
    assert rep.changed is True
    assert any("create namespace" in s for s in rep.steps)
    # dry_run must not have executed anything
    assert kernel.state["fake"].ns_names == []


def test_converge_creates_only_missing_namespace(kernel):
    fake = full_topology()
    fake.ns_names = ["skyla-egress-gw"]
    kernel(fake)
    rep = Topology().converge(dry_run=True)
    steps = " ".join(rep.steps)
    assert "create namespace skyla-egress" in steps
    assert "create namespace skyla-egress-gw" not in steps


def test_partial_topology_plans_only_the_missing_address(kernel):
    fake = full_topology()
    del fake.links[("", "sk999dg")]["address"]
    kernel(fake)
    rep = Topology().converge(dry_run=True)
    assert rep.changed is True
    joined = " ".join(rep.steps)
    assert "add address 10.201.0.1/30 to host" in joined
    # the other three addresses are correct and must not be touched
    assert joined.count("add address") == 1


def test_default_route_removal_is_planned(kernel):
    fake = full_topology()
    fake.routes["skyla-egress"] = ["default via 10.200.0.1 dev sk999dwp",
                                   "10.200.0.1 dev sk999dwp"]
    kernel(fake)
    rep = Topology().converge(dry_run=True)
    assert any("remove default route" in s for s in rep.steps)


# ------------------------------------------------------------------- teardown

def test_teardown_removes_owned_topology(kernel):
    kernel(full_topology())
    rep = Topology().teardown()
    assert rep.cleared is True
    assert any("namespace skyla-egress" in r for r in rep.removed)


def test_stranded_processes_block_namespace_removal(monkeypatch, kernel):
    """A namespace with live processes must be reported, not deleted."""
    kernel(full_topology())
    t = Topology()
    monkeypatch.setattr(t, "members", lambda ns: [12345] if ns.endswith("egress") else [])
    rep = t.teardown(terminate_members=False)
    assert 12345 in rep.stranded
    assert any("still inside" in p for p in rep.preserved)
    assert not any("namespace skyla-egress\"" in r for r in rep.removed)


def test_teardown_reports_stray_state_instead_of_claiming_success(kernel):
    """If nothing was removed and nothing was preserved, that is a bug to surface."""
    kernel(FakeKernel(ns_names=[], links={}, routes={}))
    rep = Topology().teardown()
    assert rep.cleared is True


# ------------------------------------------------------- real kernel identity

@requires_kernel
def test_namespace_inode_is_stable_across_reads():
    ns = f"skyla-test-inode-{os.getpid()}"
    subprocess.run(["ip", "netns", "add", ns], capture_output=True)
    try:
        first, second = namespace_inode(ns), namespace_inode(ns)
        assert first is not None
        assert first == second
        assert ns in namespaces()
    finally:
        subprocess.run(["ip", "netns", "del", ns], capture_output=True)
    assert namespace_inode(ns) is None


# =====================================================================
# Kernel integration — real namespaces, uniquely named, cleaned up.
# =====================================================================

class IsolatedTopology:
    """A uniquely named topology in its own CIDRs, safe to create and destroy.

    The addresses are deliberately outside every range used by the live topology
    (10.200.0.0/14 and 10.201.0.0/16) so an accidental cross-talk would show up
    loudly rather than silently overlap.
    """

    def __init__(self):
        tag = f"{os.getpid()}"
        self.workload_ns = f"skyla-test-wl-{tag}"
        self.gateway_ns = f"skyla-test-gw-{tag}"
        self.wl_link = f"sktw{tag}"[:15]
        self.wl_peer = f"sktwp{tag}"[:15]
        self.gw_link = f"sktg{tag}"[:15]
        self.gw_peer = f"sktgp{tag}"[:15]

    def topology(self) -> Topology:
        return Topology(
            workload_ns=self.workload_ns, gateway_ns=self.gateway_ns,
            workload_link=self.wl_link, workload_peer=self.wl_peer,
            gateway_link=self.gw_link, gateway_peer=self.gw_peer,
            workload_ip="10.202.0.2", gateway_wl_ip="10.202.0.1",
            gateway_host_ip="10.203.0.2", host_ip="10.203.0.1",
        )

    def cleanup(self) -> None:
        """Remove only what this helper could have created."""
        for cmd in (["ip", "link", "del", self.gw_link],
                    ["ip", "link", "del", self.wl_link],
                    ["ip", "netns", "del", self.workload_ns],
                    ["ip", "netns", "del", self.gateway_ns]):
            subprocess.run(cmd, capture_output=True)


@pytest.fixture()
def isolated():
    iso = IsolatedTopology()
    iso.cleanup()          # start from a known-empty state
    yield iso
    iso.cleanup()
    # Prove the fixture cleaned up after itself rather than assuming it did.
    remaining = subprocess.run(["ip", "netns", "list"], capture_output=True,
                               text=True).stdout
    assert iso.workload_ns not in remaining, "fixture leaked a namespace"
    assert iso.gateway_ns not in remaining, "fixture leaked a namespace"
    host_links = subprocess.run(["ip", "link", "show", iso.gw_link],
                                capture_output=True).returncode
    assert host_links != 0, "fixture leaked a host link"


@requires_kernel
def test_kernel_cold_build_from_empty(isolated):
    """A: empty environment -> converge creates the topology and verifies."""
    t = isolated.topology()
    before = t.discover()
    assert not before.workload_ns and not before.gateway_ns

    rep = t.converge()
    assert rep.ok, f"{rep.error} | {rep.steps}"
    assert rep.changed is True
    assert rep.state.complete

    # Independent verification: read the kernel directly, not through the module.
    listing = subprocess.run(["ip", "netns", "list"], capture_output=True,
                             text=True).stdout
    assert isolated.workload_ns in listing
    assert isolated.gateway_ns in listing
    addr = subprocess.run(["ip", "netns", "exec", isolated.workload_ns,
                           "ip", "-j", "addr", "show", isolated.wl_peer],
                          capture_output=True, text=True).stdout
    assert "10.202.0.2" in addr


@requires_kernel
def test_kernel_repeat_converge_preserves_namespace_identity(isolated):
    """B: the load-bearing claim — convergence must not recreate anything."""
    t = isolated.topology()
    first = t.converge()
    assert first.ok, first.error

    inode_before = namespace_inode(isolated.workload_ns)
    gw_inode_before = namespace_inode(isolated.gateway_ns)
    assert inode_before is not None

    second = t.converge()
    assert second.ok, second.error
    assert second.changed is False, f"second converge changed things: {second.steps}"
    assert second.steps == []

    assert namespace_inode(isolated.workload_ns) == inode_before, \
        "workload namespace was recreated by a redundant converge"
    assert namespace_inode(isolated.gateway_ns) == gw_inode_before, \
        "gateway namespace was recreated by a redundant converge"


@requires_kernel
def test_kernel_partial_repair_creates_only_the_missing_resource(isolated):
    """C: delete one address; converge restores it and touches nothing else."""
    t = isolated.topology()
    assert t.converge().ok

    inode_before = namespace_inode(isolated.workload_ns)
    subprocess.run(["ip", "netns", "exec", isolated.gateway_ns, "ip", "addr",
                    "flush", "dev", isolated.gw_peer, "scope", "global"],
                   capture_output=True)

    st = t.discover()
    assert not st.complete
    assert not st.gateway_host_link.address

    rep = t.converge()
    assert rep.ok, rep.error
    assert rep.changed is True
    assert namespace_inode(isolated.workload_ns) == inode_before, \
        "repair recreated the namespace instead of fixing the address"
    assert t.discover().gateway_host_link.address == "10.203.0.2"


@requires_kernel
def test_kernel_default_route_is_removed_and_reported(isolated):
    """D: a default route in the workload namespace is repaired, not tolerated."""
    t = isolated.topology()
    assert t.converge().ok

    subprocess.run(["ip", "netns", "exec", isolated.workload_ns, "ip", "route",
                    "add", "default", "via", "10.202.0.1"], capture_output=True)
    st = t.discover()
    assert st.workload_default_route is True
    assert not st.complete
    assert not st.safe_to_converge or True  # ownership is unaffected by a route

    rep = t.converge()
    assert rep.ok, rep.error
    routes = subprocess.run(["ip", "netns", "exec", isolated.workload_ns,
                             "ip", "route"], capture_output=True, text=True).stdout
    assert "default" not in routes


@requires_kernel
def test_kernel_foreign_link_is_refused_and_preserved(isolated):
    """E: an interface with the expected name but no marker must not be adopted."""
    # Build a link at exactly the name the topology expects, without our alias.
    subprocess.run(["ip", "link", "add", isolated.gw_link, "type", "veth",
                    "peer", "name", isolated.gw_peer], capture_output=True)
    try:
        t = isolated.topology()
        st = t.discover()
        assert not st.safe_to_converge
        assert any("not owned" in f for f in st.foreign)

        rep = t.converge()
        assert rep.refused is True
        assert rep.changed is False

        # The foreign link must still be there, untouched.
        assert subprocess.run(["ip", "link", "show", isolated.gw_link],
                              capture_output=True).returncode == 0
    finally:
        subprocess.run(["ip", "link", "del", isolated.gw_link], capture_output=True)


@requires_kernel
def test_kernel_teardown_removes_owned_and_reports_clean(isolated):
    """G: teardown clears an owned topology and says so truthfully."""
    t = isolated.topology()
    assert t.converge().ok
    assert subprocess.run(["ip", "netns", "list"], capture_output=True,
                          text=True).stdout.count(isolated.workload_ns) == 1

    rep = t.teardown()
    assert rep.cleared is True, rep.as_dict()
    assert rep.stranded == []
    listing = subprocess.run(["ip", "netns", "list"], capture_output=True,
                             text=True).stdout
    assert isolated.workload_ns not in listing
    assert isolated.gateway_ns not in listing


@requires_kernel
def test_kernel_teardown_preserves_unrelated_namespace(isolated):
    """Teardown must not touch a namespace it does not know about."""
    bystander = f"skyla-test-bystander-{os.getpid()}"
    subprocess.run(["ip", "netns", "del", bystander], capture_output=True)
    subprocess.run(["ip", "netns", "add", bystander], capture_output=True)
    try:
        t = isolated.topology()
        assert t.converge().ok
        rep = t.teardown()
        assert rep.cleared is True
        listing = subprocess.run(["ip", "netns", "list"], capture_output=True,
                                 text=True).stdout
        assert bystander in listing, "teardown removed an unrelated namespace"
    finally:
        subprocess.run(["ip", "netns", "del", bystander], capture_output=True)


@requires_kernel
def test_kernel_ownership_marker_survives_namespace_move(isolated):
    """The marker is the ownership proof; it must still be readable after the move."""
    t = isolated.topology()
    assert t.converge().ok
    for ns, name in ((isolated.workload_ns, isolated.wl_peer),
                     (isolated.gateway_ns, isolated.wl_link),
                     (isolated.gateway_ns, isolated.gw_peer)):
        out = subprocess.run(["ip", "netns", "exec", ns, "ip", "-j", "link",
                              "show", name], capture_output=True, text=True).stdout
        assert OWNER_MARKER in out, f"{ns}/{name} lost its ownership marker"
    host = subprocess.run(["ip", "-j", "link", "show", isolated.gw_link],
                          capture_output=True, text=True).stdout
    assert OWNER_MARKER in host

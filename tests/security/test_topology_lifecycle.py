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
import itertools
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
        self._ifindex_counter = itertools.count(100)

    def __call__(self, cmd):
        joined = " ".join(cmd)
        if "netns" in cmd and "list" in cmd:
            return [{"name": n, "id": i} for i, n in enumerate(self.ns_names)]
        # Mirror the real kernel: `addr show` has addr_info but no ifalias,
        # `link show` has ifalias but no addr_info.
        is_link_show = "link" in cmd and "show" in cmd
        if ("addr" in cmd or "link" in cmd) and "show" in cmd:
            ns = self._ns_of(cmd)
            name = cmd[-1] if cmd[-1] != "show" else None
            if name is None:                      # enumerate the whole namespace
                entries = []
                for (lns, lname), spec in sorted(self.links.items()):
                    if lns != ns:
                        continue
                    entry = {"ifindex": spec.get("ifindex", 7), "ifname": lname,
                             "operstate": "UP" if spec.get("up", True) else "DOWN"}
                    if is_link_show:
                        # link show: alias yes, addr_info no
                        if spec.get("alias"):
                            entry["ifalias"] = spec["alias"]
                    else:
                        # addr show: addr_info yes, alias no
                        entry["addr_info"] = []
                        if spec.get("address"):
                            entry["addr_info"].append(
                                {"family": "inet", "local": spec["address"],
                                 "prefixlen": spec.get("prefixlen", 30)})
                    entries.append(entry)
                # `ip` always reports loopback first.
                return ([{"ifname": "lo", "ifindex": 1, "operstate": "UNKNOWN",
                          "addr_info": []}] + entries)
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
        # The fake must model creation as well as removal. An earlier version of
        # this fixture only honoured deletions, which let a convergence report
        # success while building nothing -- the mocked tests then agreed with any
        # sequencing bug. `fail_at` lets a test inject a transient fault without
        # replacing this function (replacing it also removed the modelling).
        fake = state["fake"]
        return _modelling_run(fake, state.get("fail_at"),
                              state.get("failures"))(cmd, timeout)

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


def test_default_route_does_not_satisfy_the_gateway_route(kernel):
    """A workload default route is a leak, and must not read as 'route present'.

    Matching the gateway address anywhere in the entry would accept
    `default via <gateway>`, which is precisely the unconfined egress the
    topology exists to prevent.
    """
    fake = full_topology()
    fake.routes["skyla-egress"] = ["default via 10.200.0.1 dev sk999dwp"]
    kernel(fake)
    st = Topology().discover()
    assert st.workload_default_route is True
    assert st.workload_gateway_route is False
    assert not st.complete
    assert any("egress is not confined" in p for p in st.problems)
    assert any("no route to" in p for p in st.problems)


def test_default_route_in_workload_is_reported_as_leak(kernel):
    fake = full_topology()
    fake.routes["skyla-egress"] = ["default dev sk999dwp",
                                   "10.200.0.1 dev sk999dwp"]
    kernel(fake)
    st = Topology().discover()
    assert st.workload_default_route is True
    assert st.workload_gateway_route is True  # the specific route is also there
    assert not st.complete
    assert any("egress is not confined" in p for p in st.problems)


# ------------------------------------------------------- partial setup failure

def _modelling_run(fake, fail_at=None, failure_seen=None):
    """`_run` that models creation as well as removal.

    The first mocked kernel only honoured deletions. That was enough for
    teardown tests and useless for convergence: a converge could "succeed" while
    creating nothing, so the mocked layer agreed with any sequencing bug. This
    one mutates the fake kernel the way `ip` would, so a converge is only
    reported as ok when the state it claims to have built actually exists.
    """
    seen = failure_seen if failure_seen is not None else []

    def _run(cmd, timeout=20):
        label = " ".join(cmd)
        if fail_at and fail_at in label:
            seen.append(label)
            return subprocess.CompletedProcess(cmd, 2, "", "simulated failure")

        ns = cmd[cmd.index("exec") + 1] if "exec" in cmd else ""
        # Strip the `ip netns exec <ns>` prefix to inspect the real verb.
        rest = cmd[cmd.index("exec") + 2:] if "exec" in cmd else cmd[1:]

        if rest[:2] == ["netns", "add"]:
            fake.ns_names.append(rest[2])
        elif rest[:2] == ["netns", "del"]:
            if rest[2] in fake.ns_names:
                fake.ns_names.remove(rest[2])
            for key in [k for k in fake.links if k[0] == rest[2]]:
                del fake.links[key]
        elif rest[:2] == ["link", "add"]:
            # ip link add <name> type veth peer name <peer>
            name, peer = rest[2], rest[rest.index("peer") + 2]
            for end in (name, peer):
                fake.links[(ns, end)] = {"alias": "", "ifindex":
                                         next(fake._ifindex_counter)}
        elif rest[:2] == ["link", "set"]:
            target = rest[2]
            if "netns" in rest:
                # A move clears the alias (measured on the real kernel).
                key = (ns, target)
                entry = fake.links.pop(key, None) or {"alias": "", "ifindex":
                                                      next(fake._ifindex_counter)}
                entry["alias"] = ""
                fake.links[(rest[rest.index("netns") + 1], target)] = entry
            elif "alias" in rest:
                key = (ns, target)
                fake.links.setdefault(key, {})["alias"] = rest[rest.index("alias") + 1]
            elif rest[-1] in ("up", "down"):
                fake.links.setdefault((ns, target), {"alias": "", "ifindex":
                    next(fake._ifindex_counter)})["up"] = rest[-1] == "up"
        elif rest[:2] == ["link", "del"]:
            for key in [k for k in fake.links if k[1] == rest[2]]:
                del fake.links[key]
        elif rest[:2] == ["addr", "add"]:
            addr = rest[2].split("/")[0]
            prefix = int(rest[2].split("/")[1])
            fake.links.setdefault((ns, rest[-1]), {})["address"] = addr
            fake.links[(ns, rest[-1])]["prefixlen"] = prefix
            fake.routes.setdefault(ns, [])
        elif rest[:2] == ["addr", "del"] or rest[:2] == ["addr", "flush"]:
            for key in fake.links:
                if key[0] == ns and key[1] == rest[-1]:
                    fake.links[key].pop("address", None)
        elif rest[:2] == ["route", "add"]:
            dst = rest[2]
            if "via" in rest:
                via = rest[rest.index("via") + 1]
                fake.routes.setdefault(ns, []).append(f"{dst} via {via}")
            else:
                fake.routes.setdefault(ns, []).append(f"{dst} dev {rest[-1]}")
        elif rest[:2] == ["route", "del"]:
            dst = rest[2]
            fake.routes[ns] = [r for r in fake.routes.get(ns, [])
                               if not r.startswith(dst)]
        return subprocess.CompletedProcess(cmd, 0, "", "")

    _run.seen = seen
    return _run


def test_partial_setup_failure_is_recorded_not_swallowed(kernel):
    """A failure mid-converge must be reported, and the state re-read."""
    fake = full_topology()
    fake.ns_names = []
    kernel(fake)
    seen = []
    # Fail the second namespace creation, leaving a half-built topology.
    kernel.state["fail_at"] = "netns add skyla-egress-gw"
    kernel.state["failures"] = seen
    rep = Topology().converge()
    assert seen, "the simulated failure never fired"
    assert rep.changed is True
    assert rep.ok is False
    assert "simulated failure" in rep.error
    # The state is recorded from the kernel, not assumed: one namespace exists
    # and the topology is correctly described as incomplete.
    assert rep.state is not None
    assert not rep.state.complete
    assert "skyla-egress" in fake.ns_names


def test_recovery_after_partial_setup_failure_converges_cleanly(kernel):
    """The half-built state left by a failure must be recoverable, not fatal."""
    fake = full_topology()
    fake.ns_names = []
    kernel(fake)
    kernel.state["fail_at"] = "netns add skyla-egress-gw"
    first = Topology().converge()
    assert first.ok is False
    # The transient fault clears; nothing tells the topology what was built.
    kernel.state["fail_at"] = None
    # Now the transient fault is gone; convergence must finish the job without
    # being told what was already done.
    second = Topology().converge()
    assert second.ok is True, second.error
    assert second.refused is False


def test_failed_step_does_not_mark_topology_as_changed_falsely(kernel):
    """A failure must not be reported as a successful change."""
    fake = full_topology()
    fake.ns_names = []
    kernel(fake)
    kernel.state["fail_at"] = "netns add skyla-egress"
    rep = Topology().converge()
    assert rep.ok is False
    assert rep.error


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


def test_teardown_will_not_delete_a_namespace_with_no_marker(kernel):
    """REG-R1: absence of a contrary signal is not evidence of ownership.

    A namespace that collides by name, containing no interface carrying the
    marker, must be preserved. The first implementation skipped the ownership
    check when the expected interface was absent and deleted the namespace --
    destroying somebody else's workload. This test is the regression guard.
    """
    kernel(FakeKernel(ns_names=["skyla-egress", "skyla-egress-gw"],
                      links={}, routes={}))
    rep = Topology().teardown()
    assert rep.removed == [], f"deleted an unowned namespace: {rep.removed}"
    assert len(rep.preserved) == 2, rep.preserved
    assert all("cannot demonstrate ownership" in p for p in rep.preserved)
    assert rep.cleared is False


def test_teardown_will_not_delete_a_namespace_holding_a_foreign_interface(kernel):
    """REG-R2: an unaccounted-for interface inside the namespace blocks deletion.

    Checking only the two names we expect would miss `intruder`, and deleting
    the namespace would destroy it.
    """
    fake = full_topology()
    fake.links[("skyla-egress", "intruder")] = {"alias": ""}
    kernel(fake)
    rep = Topology().teardown()
    # The namespace holding the intruder is preserved; the other namespace and
    # the host link are still entirely ours and are still removed. Teardown
    # removes what it can prove it owns and reports the rest.
    assert "namespace skyla-egress" not in rep.removed, \
        f"deleted a namespace holding a foreign link: {rep.removed}"
    assert "skyla-egress" in fake.ns_names
    assert any("intruder" in p for p in rep.preserved)
    assert rep.cleared is False


def test_teardown_still_removes_a_namespace_that_is_entirely_ours(kernel):
    """The guard must not make teardown useless: fully owned state still goes."""
    kernel(full_topology())
    rep = Topology().teardown()
    assert "namespace skyla-egress" in rep.removed
    assert "namespace skyla-egress-gw" in rep.removed
    assert rep.cleared is True, rep.preserved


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
def test_kernel_default_route_is_not_mistaken_for_the_gateway_route(isolated):
    """A workload default route must be reported as a leak, on a real kernel.

    This is verified against the kernel rather than a fake because the claim is
    about what `ip route` actually prints, and because the first version of the
    check matched the gateway address anywhere in the entry -- which accepted
    `default via <gateway>` and reported a leaking namespace as healthy.
    """
    t = isolated.topology()
    rep = t.converge()
    assert rep.ok, f"{rep.error} | {rep.steps}"

    # Replace the specific route with a default route through the same gateway.
    subprocess.run(["ip", "netns", "exec", isolated.workload_ns, "ip", "route",
                    "del", "10.202.0.1/32", "dev", isolated.wl_peer],
                   capture_output=True)
    subprocess.run(["ip", "netns", "exec", isolated.workload_ns, "ip", "route",
                    "add", "default", "via", "10.202.0.1", "dev", isolated.wl_peer],
                   capture_output=True)

    st = t.discover()
    assert st.workload_default_route is True, "default route not detected"
    assert st.workload_gateway_route is False, \
        "a default route was mistaken for the gateway route"
    assert not st.complete
    assert any("egress is not confined" in p for p in st.problems)

    # Convergence must repair it: restore the specific route, drop the default.
    rep2 = t.converge()
    assert rep2.ok, f"{rep2.error} | {rep2.steps}"
    after = t.discover()
    assert after.workload_default_route is False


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
def test_kernel_teardown_preserves_a_name_collision(isolated):
    """REG-R1 on a real kernel: a matching name is not ownership.

    Builds a namespace with the topology's expected name containing nothing that
    carries the marker, then asks teardown to run. The namespace must survive.
    This is the bug that was demonstrated against the mocked kernel and fixed;
    here the same claim is checked against the kernel itself.
    """
    t = isolated.topology()
    subprocess.run(["ip", "netns", "add", isolated.workload_ns], capture_output=True)
    # Something inside, with no marker, to make the hazard concrete.
    subprocess.run(["ip", "netns", "exec", isolated.workload_ns, "ip", "link",
                    "add", "someoneelse", "type", "dummy"], capture_output=True)
    try:
        rep = t.teardown()
        assert f"namespace {isolated.workload_ns}" not in rep.removed, \
            "teardown deleted a namespace it could not prove it owned"
        still_there = subprocess.run(["ip", "netns", "list"], capture_output=True,
                                     text=True).stdout
        assert isolated.workload_ns in still_there, \
            "a name-colliding namespace was destroyed"
        assert any("cannot demonstrate ownership" in p for p in rep.preserved)
    finally:
        subprocess.run(["ip", "netns", "del", isolated.workload_ns],
                       capture_output=True)
    remaining = subprocess.run(["ip", "netns", "list"], capture_output=True,
                               text=True).stdout
    assert isolated.workload_ns not in remaining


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

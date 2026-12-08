"""Idempotent network topology lifecycle for the egress perimeter (v0.2.7).

Phase 1 of the v0.2.7 rewrite. This module answers one question — *what does the
kernel actually contain, and what must change so it matches the declared
topology?* — and it answers it without destroying anything that is already
correct.

Relationship to `skyla/perimeter.py`
------------------------------------
`EgressPerimeter.create()` is a *rebuild*: it calls `destroy()` on its first
line, so calling it on a live deployment tears down the namespaces a running
service depends on. That behaviour is correct for a one-time deploy and wrong
for a service that has to survive a restart. This module does not modify
`perimeter.py`; it exists alongside it, and `perimeter.py` remains the
authoritative builder for a cold deployment. Phase 4's systemd unit uses this
module because units converge, they do not rebuild.

Design boundaries (see V027_REWRITE_DESIGN.md):
  * topology only — no firewall rules are created or inspected here. Gateway
    netfilter ownership is Phase 2.
  * discovery reads the kernel every time; nothing is cached between calls.
  * ownership is decided by an in-kernel marker, never by a name.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field

# --------------------------------------------------------------------- topology
# The address plan is deliberately NOT redefined here. It is imported from
# perimeter.py so that there is exactly one statement of it: a second copy in this
# module would drift, and a drifted address plan is a silently different boundary.

from skyla.perimeter import (_GW_SIDE_OF_HOST, _GW_SIDE_OF_WL, _HOST_SIDE_OF_GW,
                             _PREFIX, _WL_IP, _DEFAULT_NS, _GATEWAY_NS)

TOPOLOGY_VERSION = "v027"

# Names of the veth pairs. These match what perimeter.py creates, so a topology
# built by either implementation is recognised by both.
WL_LINK = "sk999dw"      # gateway's end of the workload link
WL_PEER = "sk999dwp"     # workload namespace's end
GW_LINK = "sk999dg"      # host's end of the gateway link
GW_PEER = "sk999dgp"     # gateway namespace's end

# Ownership marker written into each interface's `alias` field. The alias lives in
# the kernel (IFLA_IFALIAS), survives a move into a network namespace, and is
# readable through `ip -j link show`. Measured on this host before relying on it.
OWNER_MARKER = f"skyla-owned:{TOPOLOGY_VERSION}"


class ConvergenceError(RuntimeError):
    """A convergence step failed in a way that leaves the topology unusable."""


class NotOwned(RuntimeError):
    """A resource with the expected name exists but is not ours to modify."""


# ---------------------------------------------------------------- kernel probing

def _run(cmd: list[str], *, timeout: int = 20) -> subprocess.CompletedProcess:
    """Run a command; never raise on a non-zero exit.

    Idempotent operations routinely exit non-zero for "already correct", so the
    caller decides what a failure means. Raising here would turn convergence into
    a crash loop.
    """
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:  # pragma: no cover - env
        return subprocess.CompletedProcess(cmd, 127, "", str(exc))


def _json(cmd: list[str]) -> list | dict | None:
    """Run a command that emits JSON, returning None on any failure.

    `ip -j` is used throughout instead of parsing the human table because the table
    has variable column widths and truncated names; a parser for it eventually
    misreads a row, and a topology check that misreads a row either repairs
    something that was fine or accepts something that was not.
    """
    r = _run(cmd)
    if r.returncode != 0 or not r.stdout.strip():
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:  # pragma: no cover - malformed ip output
        return None


def namespace_inode(ns: str) -> int | None:
    """Inode of the namespace mount point — the kernel identity of the namespace.

    Identity, not name, is what proves a namespace was not replaced: destroying
    and recreating it changes the inode even when the name is identical. This is
    the same measure `perimeter.py` and `egress_client.py` use, so a topology
    verified here agrees with the confinement check there.
    """
    try:
        return os.stat(f"/var/run/netns/{ns}").st_ino
    except OSError:
        return None


def namespaces() -> set[str]:
    data = _json(["ip", "-j", "netns", "list"])
    if not isinstance(data, list):
        return set()
    return {entry.get("name", "") for entry in data if entry.get("name")}


# ------------------------------------------------------------------------ model

@dataclass(frozen=True)
class LinkSpec:
    """One end of a veth pair, as it must appear inside a namespace."""
    ns: str
    name: str
    address: str
    prefixlen: int


@dataclass
class LinkState:
    present: bool = False
    up: bool = False
    address: str = ""
    prefixlen: int = 0
    alias: str = ""
    ifindex: int | None = None

    @property
    def owned(self) -> bool:
        return self.alias == OWNER_MARKER


@dataclass
class TopologyState:
    """A complete snapshot of kernel state relevant to the topology."""
    workload_ns: bool = False
    gateway_ns: bool = False
    workload_inode: int | None = None
    gateway_inode: int | None = None

    workload_link: LinkState = field(default_factory=LinkState)
    gateway_wl_link: LinkState = field(default_factory=LinkState)
    gateway_host_link: LinkState = field(default_factory=LinkState)
    host_link: LinkState = field(default_factory=LinkState)

    workload_routes: list[str] = field(default_factory=list)
    workload_default_route: bool = False
    workload_gateway_route: bool = False
    gateway_default_route: bool = False

    problems: list[str] = field(default_factory=list)
    foreign: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return (self.workload_ns and self.gateway_ns
                and self.workload_link.present and self.workload_link.up
                and self.workload_link.address
                and self.gateway_wl_link.present and self.gateway_wl_link.up
                and self.gateway_wl_link.address
                and self.gateway_host_link.present and self.gateway_host_link.up
                and self.gateway_host_link.address
                and self.host_link.present and self.host_link.up
                and self.host_link.address
                and self.workload_gateway_route
                and not self.workload_default_route
                and self.gateway_default_route
                and not self.problems and not self.foreign)

    @property
    def safe_to_converge(self) -> bool:
        """Convergence may only proceed when no foreign resource is in the way."""
        return not self.foreign

    def as_dict(self) -> dict:
        return {
            "workload_ns": self.workload_ns, "gateway_ns": self.gateway_ns,
            "workload_inode": self.workload_inode, "gateway_inode": self.gateway_inode,
            "links": {
                "workload": vars(self.workload_link),
                "gateway_wl": vars(self.gateway_wl_link),
                "gateway_host": vars(self.gateway_host_link),
                "host": vars(self.host_link),
            },
            "workload_routes": self.workload_routes,
            "workload_default_route": self.workload_default_route,
            "workload_gateway_route": self.workload_gateway_route,
            "gateway_default_route": self.gateway_default_route,
            "problems": self.problems, "foreign": self.foreign,
            "complete": self.complete, "safe_to_converge": self.safe_to_converge,
        }


@dataclass
class ConvergeReport:
    changed: bool = False
    steps: list[str] = field(default_factory=list)
    error: str = ""
    refused: bool = False
    state: TopologyState | None = None

    @property
    def ok(self) -> bool:
        return not self.error and not self.refused and bool(self.state) and self.state.complete

    def as_dict(self) -> dict:
        return {"changed": self.changed, "steps": list(self.steps),
                "error": self.error, "refused": self.refused, "ok": self.ok,
                "state": self.state.as_dict() if self.state else None}


@dataclass
class TeardownReport:
    removed: list[str] = field(default_factory=list)
    preserved: list[str] = field(default_factory=list)
    stranded: list[int] = field(default_factory=list)
    cleared: bool = False

    def as_dict(self) -> dict:
        return {"removed": self.removed, "preserved": self.preserved,
                "stranded": self.stranded, "cleared": self.cleared}


# ---------------------------------------------------------------- the topology

class Topology:
    """The declared SKYLA topology, and operations against it.

    Names are parameters so tests can instantiate a uniquely named topology and
    prove convergence without touching the live one.
    """

    def __init__(self, *, workload_ns: str = _DEFAULT_NS,
                 gateway_ns: str = _GATEWAY_NS,
                 workload_link: str = WL_LINK, workload_peer: str = WL_PEER,
                 gateway_link: str = GW_LINK, gateway_peer: str = GW_PEER,
                 workload_ip: str = _WL_IP,
                 gateway_wl_ip: str = _GW_SIDE_OF_WL,
                 gateway_host_ip: str = _GW_SIDE_OF_HOST,
                 host_ip: str = _HOST_SIDE_OF_GW,
                 prefixlen: int = int(_PREFIX)) -> None:
        self.workload_ns = workload_ns
        self.gateway_ns = gateway_ns
        self.workload_link = workload_link
        self.workload_peer = workload_peer
        self.gateway_link = gateway_link
        self.gateway_peer = gateway_peer
        self.prefixlen = prefixlen

        # Declared resource specs, in one place, so discovery and convergence
        # cannot disagree about what "correct" means.
        self.spec_workload = LinkSpec(workload_ns, workload_peer, workload_ip, prefixlen)
        self.spec_gateway_wl = LinkSpec(gateway_ns, workload_link, gateway_wl_ip, prefixlen)
        self.spec_gateway_host = LinkSpec(gateway_ns, gateway_peer, gateway_host_ip, prefixlen)
        self.spec_host = LinkSpec("", gateway_link, host_ip, prefixlen)

    # -------------------------------------------------------------- discovery
    def _links_in(self, ns: str) -> list[tuple[str, "LinkState"]]:
        """Every interface in `ns`, as (name, state).

        teardown needs this: checking only the names we expect misses an
        interface somebody else put in the namespace, and deleting the namespace
        would destroy it. `lo` is always present and is never a signal.
        """
        link_cmd = ["ip", "-j", "link", "show"]
        addr_cmd = ["ip", "-j", "addr", "show"]
        if ns:
            link_cmd = ["ip", "netns", "exec", ns] + link_cmd
            addr_cmd = ["ip", "netns", "exec", ns] + addr_cmd
        meta = _json(link_cmd)
        data = _json(addr_cmd)
        if not isinstance(data, list):
            return []
        aliases = {}
        if isinstance(meta, list):
            aliases = {e.get("ifname"): e.get("ifalias", "") or "" for e in meta}
        out = []
        for entry in data:
            name = entry.get("ifname", "")
            if not name or name == "lo":
                continue
            st = LinkState(present=True, alias=aliases.get(name, ""),
                           ifindex=entry.get("ifindex"),
                           up=bool(entry.get("operstate") == "UP"
                                   or "UP" in (entry.get("flags") or [])))
            for addr in entry.get("addr_info") or []:
                local = addr.get("local", "")
                if addr.get("family") == "inet" and ":" not in local:
                    st.address, st.prefixlen = local, int(addr.get("prefixlen", 0))
                    break
            out.append((name, st))
        return out

    def _link_in(self, ns: str, name: str) -> LinkState:
        # Two commands are required, and neither alone is sufficient:
        #   `ip -j addr show`  carries addr_info but OMITS ifalias
        #   `ip -j link show`  carries ifalias   but OMITS addr_info
        # Both were measured on this kernel. Using only `addr show` silently lost
        # the ownership alias, so every freshly-created link was classified
        # foreign and convergence could never succeed.
        link_cmd = ["ip", "-j", "link", "show", name]
        addr_cmd = ["ip", "-j", "addr", "show", name]
        if ns:
            link_cmd = ["ip", "netns", "exec", ns] + link_cmd
            addr_cmd = ["ip", "netns", "exec", ns] + addr_cmd
        meta = _json(link_cmd)
        data = _json(addr_cmd)
        if not isinstance(data, list) or not data:
            return LinkState()
        entry = data[0]
        alias, ifindex = "", entry.get("ifindex")
        if isinstance(meta, list) and meta:
            alias = meta[0].get("ifalias", "") or ""
            ifindex = meta[0].get("ifindex", ifindex)
        st = LinkState(present=True, alias=alias, ifindex=ifindex,
                       up=bool(entry.get("operstate") == "UP"
                               or "UP" in (entry.get("flags") or [])))
        # Only IPv4 counts as "the address". The topology is IPv4-only, and a
        # link-local IPv6 address is always present on an up veth. The first
        # version fell back to any family, so an interface with its IPv4 flushed
        # reported `fe80::…` as its address — which made a broken link look
        # configured, and made the repair path unreachable.
        for addr in entry.get("addr_info") or []:
            local = addr.get("local", "")
            if addr.get("family") != "inet" or ":" in local:
                continue
            st.address = local
            st.prefixlen = int(addr.get("prefixlen", 0))
            break
        return st

    def _routes_in(self, ns: str) -> list[str]:
        data = _json(["ip", "netns", "exec", ns, "ip", "-j", "route"]) or []
        out = []
        for r in data if isinstance(data, list) else []:
            out.append(" ".join(str(r.get(k, "")) for k in ("dst", "gateway", "dev")
                                if r.get(k)))
        return out

    def discover(self) -> TopologyState:
        """Read kernel state. Never mutates anything."""
        st = TopologyState()
        present = namespaces()
        st.workload_ns = self.workload_ns in present
        st.gateway_ns = self.gateway_ns in present
        if st.workload_ns:
            st.workload_inode = namespace_inode(self.workload_ns)
        if st.gateway_ns:
            st.gateway_inode = namespace_inode(self.gateway_ns)

        if st.gateway_ns:
            st.gateway_wl_link = self._link_in(self.gateway_ns, self.workload_link)
            st.gateway_host_link = self._link_in(self.gateway_ns, self.gateway_peer)
            st.gateway_default_route = any(
                r.startswith("default") for r in self._routes_in(self.gateway_ns))
        st.host_link = self._link_in("", self.gateway_link)

        if st.workload_ns:
            st.workload_link = self._link_in(self.workload_ns, self.workload_peer)
            st.workload_routes = self._routes_in(self.workload_ns)
            st.workload_default_route = any(r.startswith("default")
                                            for r in st.workload_routes)
            # Only a route whose *next hop* is the gateway counts. Matching on
            # the address anywhere in the entry would accept `default via
            # <gateway>`, which is exactly the confinement the topology exists
            # to enforce -- a default route in the workload namespace sends
            # everything to the gateway, not just the gateway's own subnet.
            st.workload_gateway_route = any(
                r.split()[0].split("/")[0] == self.spec_gateway_wl.address
                and self.spec_gateway_wl.address not in r.split()[1:]
                for r in st.workload_routes)

        self._classify(st)
        return st

    def _classify(self, st: TopologyState) -> None:
        """Separate 'ours but wrong' from 'not ours at all'.

        A link that exists without our alias is foreign. Adoption is refused
        rather than assumed: silently taking over an interface we did not create
        would put SKYLA's addresses and routes on somebody else's resource.
        """
        for label, link in (("workload", st.workload_link),
                            ("gateway-workload", st.gateway_wl_link),
                            ("gateway-host", st.gateway_host_link),
                            ("host", st.host_link)):
            if link.present and not link.owned:
                st.foreign.append(
                    f"{label} link exists with alias {link.alias!r}, expected "
                    f"{OWNER_MARKER!r} — not owned by this topology")

        # A default route in the workload namespace is a live egress leak, not a
        # cosmetic deviation.
        if st.workload_default_route:
            st.problems.append(
                "workload namespace has a default route; egress is not confined "
                "to the gateway")

        if st.workload_ns and not st.workload_gateway_route:
            st.problems.append(
                f"workload namespace has no route to {self.spec_gateway_wl.address}")
        if st.gateway_ns and not st.gateway_default_route:
            st.problems.append("gateway namespace has no default route upstream")

        for label, link, spec in (
                ("workload", st.workload_link, self.spec_workload),
                ("gateway-workload", st.gateway_wl_link, self.spec_gateway_wl),
                ("gateway-host", st.gateway_host_link, self.spec_gateway_host),
                ("host", st.host_link, self.spec_host)):
            if link.present and link.address != spec.address:
                st.problems.append(
                    f"{label} link address is {link.address or 'unset'}, "
                    f"expected {spec.address}/{spec.prefixlen}")
            elif link.present and link.prefixlen != spec.prefixlen:
                st.problems.append(
                    f"{label} link prefix is /{link.prefixlen}, "
                    f"expected /{spec.prefixlen}")
            if link.present and not link.up:
                st.problems.append(f"{label} link is down")

    # -------------------------------------------------------------- convergence
    def converge(self, *, dry_run: bool = False) -> ConvergeReport:
        """Bring the kernel to the declared topology, creating only what is absent.

        Returns a report whose `changed` flag is False when the topology was
        already correct — that is the property a restart depends on.
        """
        rep = ConvergeReport()
        if not shutil.which("ip"):
            rep.error = "iproute2 not available"
            st = TopologyState()
            st.problems.append(rep.error)
            rep.state = st
            return rep

        before = self.discover()
        if not before.safe_to_converge:
            rep.refused = True
            rep.error = ("refusing to converge: resources with the expected names "
                         "are not owned by this topology (see foreign)")
            rep.state = before
            return rep

        try:
            if dry_run:
                rep.steps = self._plan(before)
                rep.changed = bool(rep.steps)
            else:
                self._apply(before, rep)
        except (ConvergenceError, NotOwned) as exc:
            rep.error = str(exc)
            rep.state = self.discover()
            return rep

        rep.state = self.discover()
        if not rep.state.complete and not rep.error:
            rep.error = ("topology incomplete after converge: "
                         + "; ".join(rep.state.problems
                                     + [f"foreign: {f}" for f in rep.state.foreign]))
        return rep

    def _plan(self, st: TopologyState) -> list[str]:
        steps = []
        if not st.workload_ns:
            steps.append(f"create namespace {self.workload_ns}")
        if not st.gateway_ns:
            steps.append(f"create namespace {self.gateway_ns}")
        if not (st.workload_link.present and st.gateway_wl_link.present):
            steps.append(f"create veth pair {self.workload_link}/{self.workload_peer}")
        if not (st.host_link.present and st.gateway_host_link.present):
            steps.append(f"create veth pair {self.gateway_link}/{self.gateway_peer}")
        for label, link, spec in (
                ("workload", st.workload_link, self.spec_workload),
                ("gateway-workload", st.gateway_wl_link, self.spec_gateway_wl),
                ("gateway-host", st.gateway_host_link, self.spec_gateway_host),
                ("host", st.host_link, self.spec_host)):
            if not link.present:
                continue
            if not link.address:
                steps.append(f"add address {spec.address}/{spec.prefixlen} to {label}")
            elif link.address != spec.address or link.prefixlen != spec.prefixlen:
                steps.append(f"replace address on {label}")
            if not link.up:
                steps.append(f"bring {label} link up")
        if st.workload_ns and st.workload_default_route:
            steps.append("remove default route from workload namespace")
        if st.workload_ns and not st.workload_gateway_route:
            steps.append(f"add workload route to {self.spec_gateway_wl.address}")
        if st.gateway_ns and not st.gateway_default_route:
            steps.append("add gateway default route upstream")
        return steps

    def _apply(self, st: TopologyState, rep: ConvergeReport) -> None:
        if not st.workload_ns:
            self._create_ns(self.workload_ns, rep)
        if not st.gateway_ns:
            self._create_ns(self.gateway_ns, rep)

        # Re-read: creating a namespace changes what the link checks see.
        st = self.discover()
        if not (st.workload_link.present and st.gateway_wl_link.present):
            # peer_ns then link_ns: the WORKLOAD end (wl_peer) goes to the
            # workload namespace and the GATEWAY end (wl_link) to the gateway.
            # These were transposed in the first draft, which put each end in the
            # other's namespace — discovery then found neither, and convergence
            # failed at the route step with "Cannot find device". Caught only by
            # the kernel integration tests; the mocked tests agreed with the bug
            # because the fake kernel used the same wrong expectations.
            self._create_veth(self.workload_peer, self.workload_ns,
                              self.workload_link, self.gateway_ns, rep)
        st = self.discover()
        if not (st.host_link.present and st.gateway_host_link.present):
            self._create_veth(self.gateway_peer, self.gateway_ns,
                              self.gateway_link, "", rep)

        st = self.discover()
        for spec, link, label in (
                (self.spec_workload, st.workload_link, "workload"),
                (self.spec_gateway_wl, st.gateway_wl_link, "gateway-workload"),
                (self.spec_gateway_host, st.gateway_host_link, "gateway-host"),
                (self.spec_host, st.host_link, "host")):
            if not link.present:
                continue
            if link.address != spec.address or link.prefixlen != spec.prefixlen:
                self._set_address(spec, label, rep)
            if not link.up:
                self._must(self._ns_cmd(spec.ns, ["ip", "link", "set", spec.name, "up"]),
                           f"bring {label} link up", rep)

        st = self.discover()
        if st.workload_default_route:
            self._must(["ip", "netns", "exec", self.workload_ns, "ip", "route",
                        "del", "default"],
                       "remove default route from workload namespace", rep)
        if not st.workload_gateway_route:
            self._must(["ip", "netns", "exec", self.workload_ns, "ip", "route", "add",
                        f"{self.spec_gateway_wl.address}/32", "dev", self.workload_peer],
                       "add workload route to gateway", rep)
        if not st.gateway_default_route:
            self._must(["ip", "netns", "exec", self.gateway_ns, "ip", "route", "add",
                        "default", "via", self.spec_host.address, "dev", self.gateway_peer],
                       "add gateway default route upstream", rep)

    @staticmethod
    def _ns_cmd(ns: str, cmd: list[str]) -> list[str]:
        return (["ip", "netns", "exec", ns] + cmd) if ns else cmd

    def _create_ns(self, ns: str, rep: ConvergeReport) -> None:
        self._must(["ip", "netns", "add", ns], f"create namespace {ns}", rep)

    def _create_veth(self, peer: str, peer_ns: str, link: str, link_ns: str,
                     rep: ConvergeReport) -> None:
        """Create a veth pair and place each end.

        Argument order is peer-namespace-first so that a call reads as
        "peer into peer_ns, link into link_ns" — the transposable positional
        form (link, peer, ns, ns) is what caused the bug this replaced.
        """
        r = _run(["ip", "link", "add", link, "type", "veth", "peer", "name", peer])
        if r.returncode != 0:
            raise ConvergenceError(
                f"create veth {link}/{peer}: {(r.stderr or r.stdout).strip()[:200]}")
        # Move first, THEN mark. Moving a veth end into a namespace CLEARS its
        # alias — measured directly: setting it on the host side and then moving
        # the peer left the moved end with no alias at all ("GONE"). Setting it
        # after the move persists on both ends. Getting this order wrong is not
        # cosmetic: the marker is the ownership proof, so an unmarked interface
        # would be reported as foreign and the topology could never converge.
        if peer_ns:
            r = _run(["ip", "link", "set", peer, "netns", peer_ns])
            if r.returncode != 0:
                raise ConvergenceError(
                    f"move {peer} into {peer_ns}: {(r.stderr or r.stdout).strip()[:200]}")
        if link_ns:
            r = _run(["ip", "link", "set", link, "netns", link_ns])
            if r.returncode != 0:
                raise ConvergenceError(
                    f"move {link} into {link_ns}: {(r.stderr or r.stdout).strip()[:200]}")

        for name, ns in ((peer, peer_ns), (link, link_ns)):
            r = _run(self._ns_cmd(ns, ["ip", "link", "set", name, "alias", OWNER_MARKER]))
            if r.returncode != 0:
                raise ConvergenceError(
                    f"mark {name} as owned: {(r.stderr or r.stdout).strip()[:200]}")

        rep.changed = True
        rep.steps.append(f"create veth pair {link}/{peer}")

    def _set_address(self, spec: LinkSpec, label: str, rep: ConvergeReport) -> None:
        # Flush then add: an address that merely differs cannot be replaced in
        # place, and the link is already ours, so replacing its address is safe.
        self._must(self._ns_cmd(spec.ns, ["ip", "addr", "flush", "dev", spec.name,
                                          "scope", "global"]),
                   f"clear stale address on {label}", rep, allow_fail=True)
        self._must(self._ns_cmd(spec.ns, ["ip", "addr", "add",
                                          f"{spec.address}/{spec.prefixlen}",
                                          "dev", spec.name]),
                   f"address {spec.address}/{spec.prefixlen} on {label}", rep)

    def _must(self, cmd: list[str], label: str, rep: ConvergeReport,
              *, allow_fail: bool = False) -> None:
        r = _run(cmd)
        if r.returncode != 0 and not allow_fail:
            raise ConvergenceError(f"{label}: {(r.stderr or r.stdout).strip()[:200]}")
        if r.returncode == 0:
            rep.changed = True
            rep.steps.append(label)

    # ------------------------------------------------------------------ teardown
    def members(self, ns: str) -> list[int]:
        """PIDs whose network namespace is `ns`.

        Needed because removing a namespace does not terminate what is inside it:
        a process stays pinned to the *deleted* namespace, keeps running, and
        silently loses every route. That is the worst failure shape — a service
        that looks healthy and can reach nothing.
        """
        want = namespace_inode(ns)
        if want is None:
            return []
        pids: list[int] = []
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                if os.stat(f"/proc/{entry}/ns/net").st_ino == want:
                    pids.append(int(entry))
            except OSError:
                continue
        return pids

    def teardown(self, *, terminate_members: bool = True) -> TeardownReport:
        """Remove only resources this topology owns.

        Foreign resources are reported and preserved. A namespace whose contents
        we do not own is never deleted, because deleting it would take those
        contents with it.
        """
        rep = TeardownReport()

        # Ownership must be POSITIVE evidence, never the absence of a contrary
        # signal. The first version only skipped a namespace when a link with an
        # unexpected alias was found; if the expected interface was absent
        # entirely, the check was skipped and the namespace was deleted. A
        # namespace that merely collides by name -- someone else's, containing
        # someone else's workload -- was destroyed. Demonstrated before fixing.
        for ns in (self.workload_ns, self.gateway_ns):
            if ns not in namespaces():
                continue
            # Every interface in the namespace must be accounted for. Checking
            # only the two names we expect would miss an interface someone else
            # added, and deleting the namespace would destroy it too.
            inside = self._links_in(ns)
            foreign = [(n, l) for n, l in inside if not l.owned]
            if foreign:
                detail = ", ".join(f"{n} (alias {l.alias or '<none>'!r})"
                                   for n, l in sorted(foreign))
                rep.preserved.append(
                    f"namespace {ns}: contains interface(s) not owned by this "
                    f"topology: {detail}; not removing")
                continue
            ours = [l for _n, l in inside if l.owned]
            if not ours:
                rep.preserved.append(
                    f"namespace {ns}: no interface carrying {OWNER_MARKER!r} was "
                    f"found; cannot demonstrate ownership, not removing")
                continue
            members = self.members(ns)
            if members and terminate_members:
                self._terminate(members)
                members = self.members(ns)
            if members:
                rep.stranded.extend(members)
                rep.preserved.append(
                    f"namespace {ns}: {len(members)} process(es) still inside; "
                    f"not removing")
                continue
            r = _run(["ip", "netns", "del", ns])
            if r.returncode == 0:
                rep.removed.append(f"namespace {ns}")

        # The host end of the gateway pair. Deleting it removes its peer too.
        # It is deleted only when it carries the marker; the peer is removed with
        # it, so this is also the only path that touches the gateway end.
        host_link = self._link_in("", self.gateway_link)
        if host_link.present and host_link.owned:
            r = _run(["ip", "link", "del", self.gateway_link])
            if r.returncode == 0:
                rep.removed.append(f"link {self.gateway_link}")
        elif host_link.present:
            rep.preserved.append(
                f"link {self.gateway_link}: alias {host_link.alias!r}, not ours")

        after = self.discover()
        rep.cleared = not (after.workload_ns or after.gateway_ns
                           or after.host_link.present)
        if not rep.cleared and not rep.preserved:
            rep.preserved.append("topology not fully cleared and no foreign resource "
                                 "was recorded — investigate before retrying")
        return rep

    @staticmethod
    def _terminate(pids: list[int]) -> None:
        import signal
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        deadline = time.time() + 5
        while time.time() < deadline:
            if not all(os.path.exists(f"/proc/{p}") for p in pids):
                break
            time.sleep(0.2)
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

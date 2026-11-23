"""Tests for skyla/firewall_policy.py (v0.2.7 Phase 2).

Two layers, and the split matters:

* The mocked layer fabricates `iptables -S` output and checks decision logic —
  ownership classification, planning, refusal, verification. It runs anywhere.
* The kernel layer builds a real three-namespace packet path and checks that
  traffic is actually permitted or actually blocked. A rule listing is not
  evidence of enforcement: Phase 1 ended with a passing mocked suite that agreed
  with a module that could not build a topology at all, and Phase 2's own
  first verification compared un-normalised rule strings and could never pass.
  Both were caught only by running against a real kernel.

Kernel tests need root (CAP_NET_ADMIN) and are skipped with an explicit reason
otherwise. A skip is never reported as a pass.
"""
from __future__ import annotations

import fcntl
import itertools
import os
import socket
import subprocess
import sys
import time

import pytest

from skyla.firewall_policy import (
    CHAIN_FORWARD, CHAIN_OUTPUT, FirewallPolicy, ForeignRule, HookState,
    LockedOut, PolicyError, Rule, canonical, gw_forward_hook, gw_output_hook,
)


# --------------------------------------------------------------------- helpers

@pytest.fixture(autouse=True)
def _private_lock_dir(tmp_path, monkeypatch):
    """Keep every test out of /run/skyla/locks.

    The production lock directory is root-owned 0750; a test run as an ordinary
    user must not try to create files there, and must not depend on the host
    having provisioned it.
    """
    d = tmp_path / "locks"
    d.mkdir()
    monkeypatch.setenv("SKYLA_LOCK_DIR", str(d))
    return d


def _can_netns() -> tuple[bool, str]:
    name = f"skyla-fwprobe-{os.getpid()}"
    r = subprocess.run(["ip", "netns", "add", name], capture_output=True, text=True)
    if r.returncode != 0:
        return False, ("needs root (CAP_NET_ADMIN) to create network namespaces: "
                       + (r.stderr or "").strip()[:120])
    subprocess.run(["ip", "netns", "del", name], capture_output=True)
    return True, ""


_CAN_KERNEL, _KERNEL_WHY = _can_netns()
requires_kernel = pytest.mark.skipif(not _CAN_KERNEL, reason=_KERNEL_WHY)


def make_hook_state(chain, *, present=True, rules=(), policy="DROP",
                    jumps=(), parent_rules=()):
    """Build a HookState the way discovery would, without a kernel."""
    st = HookState(hook=chain)
    st.present_chain = present
    st.parent_policy = policy
    st.rules = [Rule.parse(r) if isinstance(r, str) else r for r in rules]
    st.jumps = [Rule.parse(j) if isinstance(j, str) else j for j in jumps]
    st.parent_rules = [Rule.parse(p) if isinstance(p, str) else p
                       for p in parent_rules]
    return st


def owned_rule(hook, text):
    """A rule line carrying this hook's marker, as iptables -S would print it."""
    return (f'-A {hook.chain} {text} -m comment '
            f'--comment "{hook.marker}"')


# ------------------------------------------------------------------ canonical

def test_canonical_ignores_iptables_rewriting():
    """The bug that made the first verifier unable to ever pass.

    `iptables -S` reorders ctstate lists, injects `-m tcp`, and moves the
    comment clause. Comparing raw strings reported "9 rules present, 9 expected"
    -- identical counts, every rule differing only in ordering.
    """
    written = ("-i eth0 -o eth1 -p tcp --dport 8155 -m comment "
               "--comment x -j ACCEPT").split()
    printed = ("-i eth0 -o eth1 -p tcp -m comment --comment x "
               "-m tcp --dport 8155 -j ACCEPT").split()
    assert written != printed, "the two forms must actually differ as text"
    assert canonical(written) == canonical(printed)


def test_canonical_normalises_ctstate_order():
    a = "-m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT".split()
    b = "-m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT".split()
    assert canonical(a) == canonical(b)


def test_canonical_normalises_bare_address_to_slash_32():
    a = "-d 1.1.1.1 -j ACCEPT".split()
    b = "-d 1.1.1.1/32 -j ACCEPT".split()
    assert canonical(a) == canonical(b)


def test_canonical_still_distinguishes_real_differences():
    """Normalisation must not make everything equal."""
    assert canonical("-p tcp --dport 443 -j ACCEPT".split()) != \
           canonical("-p tcp --dport 853 -j ACCEPT".split())
    assert canonical("-j ACCEPT".split()) != canonical("-j DROP".split())
    assert canonical("-d 10.0.0.0/8 -j DROP".split()) != \
           canonical("-d 172.16.0.0/12 -j DROP".split())


def test_rule_parse_extracts_marker_and_action():
    r = Rule.parse('-A CH -m comment --comment "skyla:v027:gw:forward:v027" -j DROP')
    assert r.marker == "skyla:v027:gw:forward:v027"
    assert r.owned is True
    assert r.action == "DROP"


def test_rule_without_comment_is_not_owned():
    assert Rule.parse("-A FORWARD -j ACCEPT").owned is False


# ------------------------------------------------------------------ ownership

def test_chain_with_our_marker_is_owned():
    h = gw_forward_hook("ns1")
    st = make_hook_state(h, rules=[owned_rule(h, "-j DROP")])
    assert FirewallPolicy("ns1").ownership(st) == "owned"


def test_chain_with_foreign_marker_is_ambiguous():
    """A familiar chain name is not evidence of ownership."""
    h = gw_forward_hook("ns1")
    st = make_hook_state(h, rules=[
        f'-A {h.chain} -m comment --comment "other:tool" -j DROP'])
    assert FirewallPolicy("ns1").ownership(st) == "ambiguous"


def test_chain_with_no_marker_is_ambiguous():
    h = gw_forward_hook("ns1")
    st = make_hook_state(h, rules=[f"-A {h.chain} -j DROP"])
    assert FirewallPolicy("ns1").ownership(st) == "ambiguous"


def test_flushed_chain_with_our_jump_stays_owned():
    """Recoverability: `iptables -F` leaves the jump, and the jump carries proof.

    Without this, a flushed chain could never be adopted again and the policy
    could never be restored -- an unrecoverable state that is worse than the
    damage. Measured on a real kernel before the rule was added.
    """
    h = gw_forward_hook("ns1")
    st = make_hook_state(h, rules=[], jumps=[
        f'-A FORWARD -m comment --comment "{h.marker}" -j {h.chain}'])
    assert FirewallPolicy("ns1").ownership(st) == "owned"


def test_empty_chain_without_jump_is_ambiguous():
    h = gw_forward_hook("ns1")
    st = make_hook_state(h, rules=[], jumps=[])
    assert FirewallPolicy("ns1").ownership(st) == "ambiguous"


def test_absent_chain_is_absent():
    h = gw_forward_hook("ns1")
    assert FirewallPolicy("ns1").ownership(make_hook_state(h, present=False)) == "absent"


# ---------------------------------------------------------------- convergence

def _policy(ns="ns1"):
    return FirewallPolicy(ns, workload_iface="vetha", uplink_iface="vethb")


def test_plan_on_clean_namespace_creates_chains_and_restricts(monkeypatch):
    p = _policy()
    states = [make_hook_state(gw_forward_hook("ns1"), present=False, policy="ACCEPT",
                              rules=[]),
              make_hook_state(gw_output_hook("ns1"), present=False, policy="ACCEPT",
                              rules=[])]
    steps = p.plan(states)
    assert any("create chain" in s for s in steps)
    assert any("policy DROP" in s for s in steps)


def test_converge_refuses_on_ambiguous_chain(monkeypatch):
    p = _policy()
    h = gw_forward_hook("ns1")
    states = [make_hook_state(h, rules=[f"-A {h.chain} -j DROP"], policy="DROP"),
              make_hook_state(gw_output_hook("ns1"))]
    monkeypatch.setattr(p, "discover", lambda: states)
    monkeypatch.setattr(p, "backend", lambda: "nf_tables")
    monkeypatch.setattr(p, "ipv6_disabled", lambda: True)
    rep = p.converge()
    assert rep.refused is True
    assert rep.changed is False
    assert rep.foreign


def test_converge_refuses_when_a_foreign_accept_bypasses_the_policy(monkeypatch):
    """Never assume a rule is safe because it appears before a DROP."""
    p = _policy()
    h = gw_forward_hook("ns1")
    o = gw_output_hook("ns1")
    states = [
        make_hook_state(h, rules=[owned_rule(h, "-j DROP")], policy="DROP",
                        jumps=[f'-A FORWARD -m comment --comment "{h.marker}" '
                               f'-j {h.chain}'],
                        parent_rules=["-A FORWARD -j ACCEPT"]),
        make_hook_state(o, rules=[owned_rule(o, "-j DROP")], policy="DROP"),
    ]
    monkeypatch.setattr(p, "discover", lambda: states)
    monkeypatch.setattr(p, "backend", lambda: "nf_tables")
    monkeypatch.setattr(p, "ipv6_disabled", lambda: True)
    rep = p.converge()
    assert rep.refused is True
    assert not rep.ok
    assert any("foreign ACCEPT" in f for f in rep.foreign)


# -------------------------------------------------------------------- verify

def _install_states(monkeypatch, p, states, ipv6=True):
    monkeypatch.setattr(p, "discover", lambda: states)
    monkeypatch.setattr(p, "backend", lambda: "nf_tables")
    monkeypatch.setattr(p, "ipv6_disabled", lambda: ipv6)


def _good_states(p):
    out = []
    for hook in (p.forward_hook, p.output_hook):
        rules = [" ".join(r.args) for r in p._desired_rules(hook)]
        out.append(make_hook_state(
            hook, rules=rules, policy="DROP",
            jumps=[f'-A {hook.parent} -m comment --comment "{hook.marker}" '
                   f'-j {hook.chain}']))
    return out


def test_verify_passes_on_a_correct_policy(monkeypatch):
    p = _policy()
    _install_states(monkeypatch, p, _good_states(p))
    rep = p.verify()
    assert rep.ok, rep.problems


def test_verify_fails_when_policy_is_accept(monkeypatch):
    """The load-bearing property: the parent policy must be restrictive."""
    p = _policy()
    states = _good_states(p)
    states[0].parent_policy = "ACCEPT"
    _install_states(monkeypatch, p, states)
    rep = p.verify()
    assert not rep.ok
    assert any("expected DROP" in x for x in rep.problems)


def test_verify_fails_on_duplicate_jump(monkeypatch):
    p = _policy()
    states = _good_states(p)
    hook = p.forward_hook
    j = f'-A FORWARD -m comment --comment "{hook.marker}" -j {hook.chain}'
    states[0].jumps = [Rule.parse(j), Rule.parse(j)]
    _install_states(monkeypatch, p, states)
    rep = p.verify()
    assert not rep.ok
    assert any("duplicate" in x for x in rep.problems)


def test_verify_fails_on_missing_jump(monkeypatch):
    p = _policy()
    states = _good_states(p)
    states[0].jumps = []
    _install_states(monkeypatch, p, states)
    rep = p.verify()
    assert not rep.ok
    assert any("no jump" in x for x in rep.problems)


def test_verify_fails_on_missing_chain(monkeypatch):
    p = _policy()
    states = _good_states(p)
    states[0].present_chain = False
    states[0].rules = []
    _install_states(monkeypatch, p, states)
    rep = p.verify()
    assert not rep.ok
    assert any("missing" in x for x in rep.problems)


def test_verify_fails_when_an_extra_rule_is_present(monkeypatch):
    """A tampered chain must not verify just because ours are still there."""
    p = _policy()
    states = _good_states(p)
    states[0].rules.insert(0, Rule.parse(f"-A {CHAIN_FORWARD} -j ACCEPT"))
    _install_states(monkeypatch, p, states)
    rep = p.verify()
    assert not rep.ok
    assert rep.foreign


def test_verify_fails_when_ipv6_is_not_disabled(monkeypatch):
    """Option B must be verified, not assumed."""
    p = _policy()
    _install_states(monkeypatch, p, _good_states(p), ipv6=False)
    rep = p.verify()
    assert not rep.ok
    assert any("IPv6" in x for x in rep.problems)


def test_verify_flags_a_foreign_accept_in_the_parent_hook(monkeypatch):
    p = _policy()
    states = _good_states(p)
    states[0].parent_rules = [Rule.parse("-A FORWARD -j ACCEPT")]
    _install_states(monkeypatch, p, states)
    rep = p.verify()
    assert not rep.ok
    assert any("before the owned chain" in x for x in rep.problems)


# --------------------------------------------------------------- serialisation

def test_concurrent_policy_operation_is_refused():
    """Two applies interleaving -F and -A can leave a half-populated chain."""
    p = _policy(ns="lockns")
    lock_path = p._lock_path()
    holder = open(lock_path, "w")
    try:
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(LockedOut):
            with p._lock():
                pass
    finally:
        fcntl.flock(holder, fcntl.LOCK_UN)
        holder.close()


def test_lock_is_released_after_use():
    p = _policy(ns="lockns2")
    with p._lock():
        pass
    with p._lock():          # must be acquirable again
        pass


def test_lock_key_is_independent_of_the_caller_uid():
    """REG-P2-C: the lock must key on namespace identity, not on euid.

    The previous scheme was ``/tmp/skyla-fwpol-<ns>-<euid>.lock``. Two different
    users therefore took two different locks for the same namespace and could
    mutate it concurrently -- demonstrated with a multiprocess test where root
    held its lock and uid 1001 acquired its own and proceeded. The key is now
    the namespace inode, which cannot disagree with itself between users.
    """
    from skyla.firewall_policy import namespace_identity
    p = _policy(ns="skyla-egress-gw")
    path = p._lock_path()
    # Exact expected form, not a substring heuristic. The first version checked
    # for "-<euid>-" which never matched "-<euid>.lock", so the assertion passed
    # even with the euid back in the key -- a mutation test that could not fail.
    expected = os.path.join(p.lock_dir(),
                            f"ns-{namespace_identity('skyla-egress-gw')}.lock")
    assert path == expected, f"lock key is not namespace identity: {path}"
    assert str(os.geteuid()) not in os.path.basename(path) or \
        str(os.geteuid()) in namespace_identity('skyla-egress-gw'), \
        f"lock path embeds the euid: {path}"
    # Two instances for the same namespace must agree, whatever the euid.
    assert _policy(ns="skyla-egress-gw")._lock_path() == path


def test_lock_key_distinguishes_different_namespaces():
    a = _policy(ns="skyla-egress-gw")._lock_path()
    b = _policy(ns="skyla-egress")._lock_path()
    assert a != b, "two namespaces share a lock key"


_MULTIPROC = """
import os, sys, time
os.environ["SKYLA_LOCK_DIR"] = {lockdir!r}
sys.path.insert(0, {root!r})
from skyla.firewall_policy import FirewallPolicy, LockedOut

# Use the module's own lock rather than reimplementing the flock call. The first
# version of this harness opened the file itself and created it 0644 (its umask
# was not reset), which then locked out a later unprivileged run -- the harness
# reproducing the very bug it was meant to test for. Going through _lock() means
# the test exercises the real code path end to end.
p = FirewallPolicy({ns!r})
try:
    with p._lock():
        print("HELD", flush=True)
        time.sleep({hold_s})
except LockedOut:
    print("BLOCKED", flush=True)
"""


def _run_proc(root, ns, mode, hold_s=2.5, lockdir=None):
    """Start a real second process taking the lock, or trying to."""
    lockdir = lockdir or os.environ.get("SKYLA_LOCK_DIR", "")
    return subprocess.Popen(
        [sys.executable, "-c", _MULTIPROC.format(root=root, ns=ns, mode=mode,
                                                 hold_s=hold_s, lockdir=lockdir)],
        stdout=subprocess.PIPE, text=True)


def test_multiprocess_lock_serialises_same_namespace():
    """A real second process must not be able to acquire the same lock."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    ns = "skyla-egress-gw"
    holder = _run_proc(root, ns, "hold")
    try:
        assert holder.stdout.readline().strip() == "HELD"
        waiter = _run_proc(root, ns, "try")
        out, _ = waiter.communicate(timeout=20)
        assert out.strip() == "BLOCKED", \
            f"a second process acquired the lock concurrently: {out!r}"
    finally:
        holder.kill()
        holder.wait(timeout=10)


def test_multiprocess_lock_allows_a_different_namespace():
    """The lock must not be a global mutex across unrelated namespaces."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    holder = _run_proc(root, "skyla-egress-gw", "hold")
    try:
        assert holder.stdout.readline().strip() == "HELD"
        other = _run_proc(root, "skyla-egress", "try")
        out, _ = other.communicate(timeout=20)
        assert out.strip() == "HELD", \
            f"an unrelated namespace was blocked: {out!r}"
    finally:
        holder.kill()
        holder.wait(timeout=10)


# ------------------------------------------------------------ desired policy

def test_gateway_policy_denies_by_default_and_permits_only_the_relay():
    p = _policy()
    rules = p._desired_rules(p.forward_hook)
    verdicts = [r.action for r in rules]
    assert verdicts[-1] == "DROP", "chain must terminate in DROP"
    accepts = [r for r in rules if r.action == "ACCEPT"]
    permitted_ports = [r for r in accepts if "--dport" in r.args]
    assert len(permitted_ports) == 1
    assert "8155" in permitted_ports[0].args


def test_gateway_policy_blocks_metadata_and_private_space():
    p = _policy()
    rendered = " ".join(r.render() for r in p._desired_rules(p.forward_hook))
    for net in ("169.254.169.254/32", "10.0.0.0/8", "172.16.0.0/12",
                "192.168.0.0/16", "127.0.0.0/8"):
        assert net in rendered, f"{net} is not dropped by the gateway policy"


def test_proxy_output_policy_permits_dns_because_resolution_is_load_bearing():
    """The proxy resolves before dialling; denying 53 would break every CONNECT."""
    p = _policy()
    rendered = " ".join(r.render() for r in p._desired_rules(p.output_hook))
    assert "--dport 53" in rendered
    assert "8.8.8.8" in rendered or "1.1.1.1" in rendered


def test_every_generated_rule_carries_the_marker():
    p = _policy()
    for hook in (p.forward_hook, p.output_hook):
        for r in p._desired_rules(hook):
            assert r.marker == hook.marker
            assert r.owned


# =====================================================================
# Kernel integration: a real three-namespace packet path.
# =====================================================================

TEST_PORT = 19001
# The relay destination is deliberately a *public* address range. The production
# relay (10.201.0.1) sits inside private space, so using private space here would
# have conflated "the relay is permitted" with "private destinations are dropped"
# and hidden an ordering bug: with the permit below the private drops, the relay
# was silently killed. A public-range relay keeps the two claims separable, and
# private-address blocking is then tested on its own.
CLIENT_NET = "10.251.0.0/30"
RELAY_ADDR = "203.0.113.2"          # TEST-NET-3, RFC 5737
RELAY_NET = "203.0.113.0/30"


class PacketLab:
    """client -> router -> server, entirely in throwaway namespaces.

    Addresses are outside every range the live topology uses (10.200.0.0/14,
    10.201.0.0/16) so an accidental overlap would be loud rather than silent.
    """

    def __init__(self):
        tag = str(os.getpid())[-5:]
        self.c = f"skyla-test-fwc-{tag}"
        self.r = f"skyla-test-fwr-{tag}"
        self.s = f"skyla-test-fws-{tag}"
        self.ca, self.cb = f"skfc{tag}"[:15], f"skfcp{tag}"[:15]
        self.sa, self.sb = f"skfs{tag}"[:15], f"skfsp{tag}"[:15]
        self.created: list[str] = []

    # ---------------------------------------------------------------- build
    def build(self):
        for ns in (self.c, self.r, self.s):
            subprocess.run(["ip", "netns", "add", ns], check=True)
            self.created.append(ns)
        for a, b, ns_a, ns_b in ((self.ca, self.cb, self.r, self.c),
                                 (self.sa, self.sb, self.r, self.s)):
            subprocess.run(["ip", "link", "add", a, "type", "veth", "peer", "name", b],
                           check=True)
            subprocess.run(["ip", "link", "set", b, "netns", ns_b], check=True)
            subprocess.run(["ip", "link", "set", a, "netns", ns_a], check=True)
        for ns, iface, addr in ((self.c, self.cb, "10.251.0.2/30"),
                                (self.r, self.ca, "10.251.0.1/30"),
                                (self.r, self.sa, "203.0.113.1/30"),
                                (self.s, self.sb, "203.0.113.2/30")):
            subprocess.run(["ip", "netns", "exec", ns, "ip", "addr", "add", addr,
                            "dev", iface], check=True)
            subprocess.run(["ip", "netns", "exec", ns, "ip", "link", "set", iface,
                            "up"], check=True)
        for ns in (self.c, self.r, self.s):
            subprocess.run(["ip", "netns", "exec", ns, "ip", "link", "set", "lo",
                            "up"], check=True)
            # Option B: no IPv6 path at all, and that is verified by the policy.
            subprocess.run(["ip", "netns", "exec", ns, "sysctl", "-qw",
                            "net.ipv6.conf.all.disable_ipv6=1"], check=True)
        subprocess.run(["ip", "netns", "exec", self.c, "ip", "route", "add",
                        "default", "via", "10.251.0.1"], check=True)
        subprocess.run(["ip", "netns", "exec", self.s, "ip", "route", "add",
                        "default", "via", "203.0.113.1"], check=True)
        subprocess.run(["ip", "netns", "exec", self.r, "sysctl", "-qw",
                        "net.ipv4.ip_forward=1"], check=True)
        return self

    # --------------------------------------------------------------- policy
    def policy(self) -> FirewallPolicy:
        return FirewallPolicy(self.r, relay_port=TEST_PORT,
                              workload_iface=self.ca, uplink_iface=self.sa,
                              workload_ip="10.251.0.2",
                              relay_dest=RELAY_ADDR)

    # -------------------------------------------------------------- traffic
    def reachable(self, port: int = TEST_PORT, target: str = RELAY_ADDR,
                  timeout: float = 3.0) -> bool:
        """Start a listener in the server namespace, then dial from the client.

        Both ends are bounded so a blocked path fails fast instead of hanging.
        """
        listener = subprocess.Popen(
            ["ip", "netns", "exec", self.s, "timeout", "6", "python3", "-c",
             "import socket\n"
             "s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n"
             f"s.bind(('0.0.0.0',{port})); s.listen(4); s.settimeout(4)\n"
             "try:\n"
             "    c,_=s.accept(); c.close(); print('ACCEPTED')\n"
             "except Exception: print('NOTHING')\n"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        time.sleep(0.7)
        try:
            r = subprocess.run(
                ["ip", "netns", "exec", self.c, "timeout", "5", "python3", "-c",
                 "import socket,sys\n"
                 "try:\n"
                 f"    s=socket.create_connection(('{target}',{port}),timeout={timeout});"
                 " s.close(); print('OK')\n"
                 "except Exception: print('BLOCKED')\n"],
                capture_output=True, text=True, timeout=15)
            return "OK" in r.stdout
        finally:
            try:
                out, _ = listener.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                listener.kill()
                out = ""

    def counters(self) -> str:
        return subprocess.run(["ip", "netns", "exec", self.r, "iptables",
                               "-L", "-v", "-n"], capture_output=True,
                              text=True).stdout

    # -------------------------------------------------------------- cleanup
    def cleanup(self):
        for ns in (self.c, self.r, self.s):
            subprocess.run(["ip", "netns", "del", ns], capture_output=True)
        # Deleting either end of a veth removes both; these are no-ops if the
        # namespace deletion already took them.
        for link in (self.ca, self.sa):
            subprocess.run(["ip", "link", "del", link], capture_output=True)


@pytest.fixture()
def lab():
    lab = PacketLab()
    lab.cleanup()
    lab.build()
    yield lab
    lab.cleanup()
    # Prove the fixture cleaned up rather than asserting it did.
    listing = subprocess.run(["ip", "netns", "list"], capture_output=True,
                             text=True).stdout
    for ns in (lab.c, lab.r, lab.s):
        assert ns not in listing, f"fixture leaked namespace {ns}"
    residue = subprocess.run(["ip", "link", "show", lab.ca], capture_output=True)
    assert residue.returncode != 0, "fixture leaked a host link"


HOST_FINGERPRINT = [
    ["iptables", "-S"],
    ["iptables", "-t", "nat", "-S"],
    ["ip6tables", "-S"],
]


def host_fingerprint() -> str:
    out = []
    for cmd in HOST_FINGERPRINT:
        r = subprocess.run(cmd, capture_output=True, text=True)
        out.append(r.stdout)
    return "\n".join(out)


@requires_kernel
def test_kernel_apply_on_clean_namespace(lab):
    p = lab.policy()
    rep = p.converge()
    assert rep.ok, f"{rep.problems} {rep.foreign}"
    assert rep.changed is True
    assert rep.ipv6_disabled is True
    listing = subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-S"],
                             capture_output=True, text=True).stdout
    assert f"-N {CHAIN_FORWARD}" in listing
    assert f"-N {CHAIN_OUTPUT}" in listing
    assert "-P FORWARD DROP" in listing


@requires_kernel
def test_kernel_repeat_apply_is_idempotent(lab):
    p = lab.policy()
    assert p.converge().ok
    before = p.discover()
    second = p.converge()
    assert second.ok, second.problems
    assert second.changed is False
    assert second.steps == []
    after = p.discover()
    assert [len(s.rules) for s in before] == [len(s.rules) for s in after]
    assert [len(s.jumps) for s in before] == [len(s.jumps) for s in after]


@requires_kernel
def test_kernel_permitted_relay_port_is_reachable(lab):
    """The policy must not be secure by being useless."""
    assert lab.policy().converge().ok
    assert lab.reachable(TEST_PORT) is True, "permitted relay traffic was blocked"


@requires_kernel
def test_kernel_other_ports_are_blocked(lab):
    assert lab.policy().converge().ok
    assert lab.reachable(9999) is False, "an unpermitted port was reachable"


@requires_kernel
def test_kernel_traffic_is_blocked_without_policy(lab):
    """Control: proves the block in the previous test is the policy's doing."""
    assert lab.reachable(TEST_PORT) is True, \
        "baseline path does not work; the blocking tests would prove nothing"


@requires_kernel
def test_kernel_flushed_chain_still_denies(lab):
    """Fail-closed: losing the chain must not open the path."""
    p = lab.policy()
    assert p.converge().ok
    subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-F", CHAIN_FORWARD],
                   check=True)
    assert lab.reachable(TEST_PORT) is False, \
        "flushing the owned chain opened the forwarding path"
    rep = p.verify()
    assert not rep.ok
    assert p.converge().ok, "chain could not be restored after a flush"


@requires_kernel
def test_kernel_accept_policy_is_reported_not_silently_trusted(lab):
    p = lab.policy()
    assert p.converge().ok
    subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-P", "FORWARD",
                    "ACCEPT"], check=True)
    rep = p.verify()
    assert not rep.ok
    assert any("expected DROP" in x for x in rep.problems)
    # Restoring must put the baseline back.
    assert p.converge().ok
    listing = subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-S"],
                             capture_output=True, text=True).stdout
    assert "-P FORWARD DROP" in listing


@requires_kernel
def test_kernel_unauthorized_accept_is_detected_and_preserved(lab):
    """Mutation test: an insecure configuration must fail verification.

    The inserted rule is not ours, so it must also survive -- deleting foreign
    rules is exactly the overreach this design forbids.
    """
    p = lab.policy()
    assert p.converge().ok
    subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-I", "FORWARD", "1",
                    "-j", "ACCEPT"], check=True)

    rep = p.verify()
    assert rep.ok is False, "verification accepted a bypassing ACCEPT rule"
    assert any("ACCEPT" in x for x in rep.problems)

    conv = p.converge()
    assert conv.refused is True
    assert conv.ok is False

    still = subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-S",
                            "FORWARD"], capture_output=True, text=True).stdout
    assert "-A FORWARD -j ACCEPT" in still, "a foreign rule was deleted"
    assert lab.reachable(9999) is True, \
        "the mutation did not actually bypass the policy"


@requires_kernel
def test_kernel_duplicate_jump_is_detected_and_removed(lab):
    p = lab.policy()
    assert p.converge().ok
    hook = p.forward_hook
    subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-I", "FORWARD", "1",
                    "-j", CHAIN_FORWARD, "-m", "comment", "--comment", hook.marker],
                   check=True)
    assert not p.verify().ok
    assert p.converge().ok
    listing = subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-S",
                              "FORWARD"], capture_output=True, text=True).stdout
    assert listing.count(f"j {CHAIN_FORWARD}") == 1


@requires_kernel
def test_kernel_teardown_removes_only_owned_artifacts(lab):
    p = lab.policy()
    assert p.converge().ok
    # A foreign rule inside a built-in chain of the test namespace.
    subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-A", "INPUT",
                    "-p", "tcp", "--dport", "1234", "-j", "ACCEPT"], check=True)
    rep = p.teardown()
    assert rep.ok, f"{rep.problems} {rep.foreign}"
    listing = subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-S"],
                             capture_output=True, text=True).stdout
    assert CHAIN_FORWARD not in listing
    assert CHAIN_OUTPUT not in listing
    assert "--dport 1234" in listing, "teardown removed a foreign rule"


@requires_kernel
def test_kernel_teardown_leaves_no_permissive_forwarding(lab):
    """Removal must not leave an ACCEPT policy behind."""
    p = lab.policy()
    assert p.converge().ok
    p.teardown()
    listing = subprocess.run(["ip", "netns", "exec", lab.r, "iptables", "-S"],
                             capture_output=True, text=True).stdout
    assert "-P FORWARD DROP" in listing, \
        "teardown left forwarding permissive"


@requires_kernel
def test_kernel_host_firewall_is_untouched(lab):
    """The whole point of using isolated namespaces."""
    before = host_fingerprint()
    p = lab.policy()
    assert p.converge().ok
    assert lab.reachable(TEST_PORT) is True
    p.teardown()
    assert host_fingerprint() == before, "the host firewall changed"


@requires_kernel
def test_kernel_live_gateway_namespace_is_untouched():
    """Observe the live namespace read-only; never converge against it."""
    live = "skyla-egress-gw"
    present = subprocess.run(["ip", "netns", "list"], capture_output=True,
                             text=True).stdout
    if live not in present:
        pytest.skip(f"{live} is not present on this host")
    before = subprocess.run(["ip", "netns", "exec", live, "iptables", "-S"],
                            capture_output=True, text=True).stdout
    inode_before = subprocess.run(
        ["stat", "-L", "-c", "%i", f"/var/run/netns/{live}"],
        capture_output=True, text=True).stdout.strip()
    # Discover only. converge() is deliberately not called.
    FirewallPolicy(live).discover()
    after = subprocess.run(["ip", "netns", "exec", live, "iptables", "-S"],
                           capture_output=True, text=True).stdout
    inode_after = subprocess.run(
        ["stat", "-L", "-c", "%i", f"/var/run/netns/{live}"],
        capture_output=True, text=True).stdout.strip()
    assert after == before, "the live gateway ruleset changed during discovery"
    assert inode_after == inode_before, "the live gateway namespace was replaced"


@requires_kernel
def test_kernel_live_topology_is_classified_foreign_not_adopted():
    """v0.2.6 wrote no marker, so the live state must never be adopted."""
    live = "skyla-egress-gw"
    present = subprocess.run(["ip", "netns", "list"], capture_output=True,
                             text=True).stdout
    if live not in present:
        pytest.skip(f"{live} is not present on this host")
    rep = FirewallPolicy(live).verify()
    assert not rep.ok, "the unmarked live ruleset was reported as correctly managed"
    assert rep.problems or rep.foreign


def test_lock_dir_is_not_dot_tmp_and_not_world_writable():
    """REG-P4-A: the lock must not live in a shared, world-writable directory.

    Two defects shipped before this one. Per-uid names meant two users held two
    different locks for one namespace. Then a world-writable file in a 1777
    directory serialised correctly but let any local user hold the lock and deny
    the service -- demonstrated: uid 1001 held it and the root service could not
    even open the file.
    """
    from skyla.firewall_policy import FirewallPolicy
    assert FirewallPolicy.LOCK_DIR == "/run/skyla/locks"
    assert not FirewallPolicy.LOCK_DIR.startswith("/tmp")
    assert FirewallPolicy.LOCK_GROUP == "skyla"


def test_lock_file_is_not_world_accessible(_private_lock_dir):
    from skyla.firewall_policy import FirewallPolicy
    p = _policy(ns="skyla-egress-gw")
    with p._lock():
        path = p._lock_path()
        mode = os.stat(path).st_mode & 0o777
        assert not (mode & 0o004), f"lock file is world-readable: {oct(mode)}"
        assert not (mode & 0o002), f"lock file is world-writable: {oct(mode)}"


def test_unrelated_user_cannot_acquire_the_production_lock():
    """A local user must not be able to deny the service its lock.

    Exercised against the real directory when it exists and is root-owned;
    skipped with a reason otherwise, never silently counted as a pass.
    """
    real = "/run/skyla/locks"
    if not os.path.isdir(real):
        pytest.skip("production lock directory not provisioned on this host")
    st = os.stat(real)
    if os.geteuid() == 0:
        pytest.skip("running as root, which is authorised by definition")
    if st.st_uid != 0:
        pytest.skip("lock directory is not root-owned on this host")
    from skyla.firewall_policy import FirewallPolicy, LockedOut
    os.environ.pop("SKYLA_LOCK_DIR", None)
    p = FirewallPolicy("skyla-egress-gw")
    with pytest.raises((PermissionError, LockedOut)):
        with p._lock():
            pytest.fail("an unrelated user acquired the service lock")

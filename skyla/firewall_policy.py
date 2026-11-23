"""Owned, idempotent, fail-closed firewall policy for the egress gateway (v0.2.7 P2).

The problem this replaces
-------------------------
`perimeter.py:286-294` appends three rules directly to the gateway namespace's
**built-in** ``FORWARD`` chain with ``iptables -A``. There is no ``-C`` pre-check,
no comment, no dedicated chain. Consequences, all measured rather than assumed:

* Running setup twice appends the rules twice. Identical rules, twice the length.
* No rule carries any record of who created it, so a rule SKYLA wrote and a rule
  an operator wrote by hand are indistinguishable.
* The policy is ``ACCEPT`` with a trailing ``DROP``. Every one of these leaves
  forwarding wide open: ``iptables -F FORWARD``; deleting the DROP rule;
  flushing or partially repopulating the chain; any rule inserted before the
  DROP. Security rests on the last line still being there.

What this module does instead
-----------------------------
1. **Own chains only.** SKYLA policy lives in chains named ``SKYLA2-*``. A
   built-in chain is touched only to install exactly one jump into an owned
   chain, and that jump is itself commented and duplicate-checked.
2. **Comments are the ownership record.** Every rule carries
   ``skyla:v027:<role>:<hook>:<gen>``. Comments survive read-back, so ownership is
   verified against the kernel rather than inferred from a familiar name.
3. **Restrictive baseline first.** ``-P FORWARD DROP`` is set *before* any ACCEPT
   rule exists. A crash between any two steps leaves a restrictive policy, never
   a permissive one. This is the property the old design lacked.
4. **Verification reads the kernel.** Success is never inferred from a zero exit
   code. Every claim is a comparison of parsed ``iptables -S`` output against the
   expected policy, and a mutation to an insecure rule is a verification failure.

Scope
-----
Phase 2 manages the **gateway namespace** filter table: ``FORWARD``, plus
``OUTPUT``/``INPUT`` where the audited packet flow requires them. It does not
touch the host's built-in policies and never changes a host-wide sysctl. Host
chain identity (``SKYLA-EGRESS``/``SKYLA-FWD``/``SKYLA-GW-IN`` carry no marker) is
recorded as a Phase 3 issue in ``V027_PHASE2_FIREWALL_AUDIT.md`` rather than
silently retrofitted here.

IPv6: option B from the audit — deliberately disabled inside the restricted
namespaces, *and* verified, rather than relying on the sysctl while calling the
absence of v6 rules "safe". :class:`PolicyReport` reports ``ipv6_disabled``
from the actual kernel value so a recreated namespace that forgot
``disable_ipv6=1`` is a verification failure.
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterable

# --------------------------------------------------------------------- identity

MARKER_PREFIX = "skyla:v027"
POLICY_VERSION = "v027"

# Chain names. Distinct from the v0.2.6 `SKYLA-*` chains on the host so the two
# generations cannot be confused, and so a stale chain from an older version is
# recognised as foreign rather than adopted.
CHAIN_FORWARD = "SKYLA2-GW-FWD"
CHAIN_OUTPUT = "SKYLA2-GW-OUT"


@dataclass(frozen=True)
class Hook:
    """One managed hook: a chain in a namespace plus the jump that reaches it."""

    ns: str
    table: str
    parent: str          # built-in chain the jump lives in, e.g. "FORWARD"
    chain: str           # owned chain
    role: str            # short role tag used inside the comment

    @property
    def marker(self) -> str:
        return f"{MARKER_PREFIX}:{self.role}:{self.parent.lower()}:{POLICY_VERSION}"


def gw_forward_hook(ns: str) -> Hook:
    return Hook(ns=ns, table="filter", parent="FORWARD",
                chain=CHAIN_FORWARD, role="gw")


def gw_output_hook(ns: str) -> Hook:
    """OUTPUT matters because the proxy is local to the gateway namespace.

    See the audit, finding D: the proxy's upstream connections are locally
    generated in this namespace. They are not forwarded, so FORWARD never sees
    them.
    """
    return Hook(ns=ns, table="filter", parent="OUTPUT",
                chain=CHAIN_OUTPUT, role="proxy")


# ------------------------------------------------------------------- exceptions

class PolicyError(Exception):
    """Policy could not be applied or verified."""


class NotOwned(PolicyError):
    """A resource exists but ownership could not be established."""


class ForeignRule(PolicyError):
    """A rule that is not ours blocks the hook we need."""


class LockedOut(PolicyError):
    """Another policy operation holds the lock."""


# ------------------------------------------------------------------- data model

@dataclass
class Rule:
    """A single firewall rule, in the form `iptables -S` prints it."""

    args: tuple[str, ...]
    marker: str = ""

    def render(self) -> str:
        return " ".join(self.args)

    @property
    def canon(self) -> tuple:
        return canonical(self.args)

    @classmethod
    def parse(cls, line: str) -> "Rule":
        parts = _split_quoted(line)
        marker = ""
        for i, tok in enumerate(parts):
            if tok == "--comment" and i + 1 < len(parts):
                marker = parts[i + 1]
        return cls(args=tuple(parts), marker=marker)

    @property
    def action(self) -> str:
        """The verdict this rule produces, if it is a terminating one."""
        for tok in ("ACCEPT", "DROP", "REJECT", "RETURN"):
            if tok in self.args:
                return tok
        return ""

    @property
    def owned(self) -> bool:
        return self.marker.startswith(MARKER_PREFIX + ":")


@dataclass
class HookState:
    """What the kernel currently says about one managed hook."""

    hook: Hook
    present_chain: bool = False
    rules: list[Rule] = field(default_factory=list)
    parent_policy: str = ""
    jumps: list[Rule] = field(default_factory=list)
    parent_rules: list[Rule] = field(default_factory=list)

    @property
    def foreign_rules(self) -> list[Rule]:
        return [r for r in self.rules if not r.owned]

    @property
    def our_jumps(self) -> list[Rule]:
        return [j for j in self.jumps if j.marker == self.hook.marker]

    @property
    def foreign_jumps(self) -> list[Rule]:
        return [j for j in self.jumps if j.marker != self.hook.marker]

    @property
    def duplicate_jumps(self) -> bool:
        return len(self.our_jumps) > 1


@dataclass
class PolicyReport:
    applied: bool = False
    changed: bool = False
    refused: bool = False
    steps: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    foreign: list[str] = field(default_factory=list)
    ipv6_disabled: bool = False
    backend: str = ""

    @property
    def ok(self) -> bool:
        return not self.problems and not self.foreign and not self.refused


# ----------------------------------------------------------------- tiny helpers

_TERMINALS = {"ACCEPT", "DROP", "REJECT", "RETURN"}


def canonical(args: Iterable[str]) -> tuple:
    """A comparison form of a rule that survives `iptables -S` normalisation.

    `iptables -S` does not echo what was written. It prints the rule in its own
    canonical order: the `-m comment` clause is moved ahead of the match modules,
    `--ctstate ESTABLISHED,RELATED` becomes `RELATED,ESTABLISHED`, `-p tcp` gains
    an explicit `-m tcp`, and so on. The first version of verification compared
    raw strings and could therefore never pass: it reported "9 rules present, 9
    expected" -- identical counts, every rule differing only in ordering.

    Comparing a canonicalised multiset of the meaningful tokens is order-
    independent and normalisation-independent, while still distinguishing
    `--dport 443` from `--dport 853` and an ACCEPT from a DROP.
    """
    toks = list(args)
    # `iptables -S` prefixes every rule with the verb and chain it came from.
    # The chain name is already known to the caller; keeping it would make every
    # parsed rule differ from every constructed one.
    while len(toks) >= 2 and toks[0] in ("-A", "-I", "-D") and not toks[1].startswith("-"):
        toks = toks[2:]
    out = set()
    i = 0
    while i < len(toks):
        t = toks[i]
        if t == "-m":
            # `-m X` is implied by any option belonging to X; drop it and let the
            # options carry the meaning.
            i += 2
            continue
        if t == "--ctstate" and i + 1 < len(toks):
            out.add("ctstate=" + ",".join(sorted(toks[i + 1].split(","))))
            i += 2
            continue
        if t == "--comment" and i + 1 < len(toks):
            out.add("comment=" + toks[i + 1])
            i += 2
            continue
        if t == "-j" and i + 1 < len(toks):
            out.add("target=" + toks[i + 1].upper())
            i += 2
            continue
        if t.startswith("-") and i + 1 < len(toks) and not toks[i + 1].startswith("-"):
            val = toks[i + 1]
            if t in ("-d", "--destination", "-s", "--source"):
                # `iptables -S` prints a bare IPv4 address with an explicit /32.
                # Comparing "1.1.1.1" with "1.1.1.1/32" as different would make
                # verification fail forever on a rule that is exactly right.
                val = _normalise_addr(val)
            out.add(f"{t}={val}")
            i += 2
            continue
        if t.upper() in _TERMINALS:
            out.add("target=" + t.upper())
            i += 1
            continue
        out.add(t)
        i += 1
    return tuple(sorted(out))


def _normalise_addr(val: str) -> str:
    if ":" in val or "/" in val:
        return val
    parts = val.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        return val + "/32"
    return val


def split_rule(line: str) -> list[str]:
    """Split an `iptables -S` rule line, honouring the quotes around comments.

    Public because every consumer needs it and `str.split()` silently corrupts a
    commented rule: splitting on whitespace leaves the quotes attached, so
    re-adding the rule embeds a literal `"` into the comment value. That exact
    bug made every restored rule differ from its snapshot while looking correct
    in a rule listing.
    """
    return _split_quoted(line)


def _split_quoted(line: str) -> list[str]:
    """Split an `iptables -S` line, honouring double quotes around comments."""
    out, cur, in_q = [], [], False
    for ch in line:
        if ch == '"':
            in_q = not in_q
            continue
        if ch.isspace() and not in_q:
            if cur:
                out.append("".join(cur))
                cur = []
            continue
        cur.append(ch)
    if cur:
        out.append("".join(cur))
    return out


def namespace_identity(ns: str) -> str:
    """A stable, uid-independent key for a network namespace.

    Returns ``inode:<n>`` when the namespace exists, ``name:<ns>`` otherwise.
    The prefix keeps the two forms from ever colliding.
    """
    try:
        st = os.stat(f"/var/run/netns/{ns}")
        return f"inode:{st.st_ino}"
    except OSError:
        return f"name:{ns}"


def _run(cmd: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout, check=False)


# --------------------------------------------------------------- packet spec

# The gateway forwards exactly one thing: the workload's connection to the proxy
# relay port. Everything else that would be forwarded is denied.
DEFAULT_RELAY_PORT = 8155


@dataclass(frozen=True)
class ForwardSpec:
    """Declarative description of the forwarding policy to install.

    Deliberately small and explicit. Anything not named here is denied by the
    chain's terminal rule and by the DROP policy behind it.
    """

    relay_port: int = DEFAULT_RELAY_PORT
    workload_iface: str = ""      # -i for the workload side
    uplink_iface: str = ""        # -o toward the host/upstream
    permit_relay: bool = True
    # The workload's own address. Private-destination dropping must not take out
    # the return path to the workload itself, and `iptables` cannot express
    # "10.0.0.0/8 except this address" in one rule (measured: `multiple -d flags
    # not allowed`). So return traffic is permitted by an explicit per-address
    # ACCEPT placed ahead of the subnet DROP.
    workload_ip: str = ""
    # The relay's actual destination. In the production topology this is the
    # host-side gateway address 10.201.0.1 -- which is itself inside private
    # space. A blanket private-destination DROP therefore has to come AFTER the
    # relay permit, or it silently kills the one path the perimeter exists to
    # allow. Measured: with the permit last, the SYN was dropped by
    # `-d 10.0.0.0/8` and the relay was unreachable while the policy "verified".
    relay_dest: str = ""


# ------------------------------------------------------------------ the manager

class FirewallPolicy:
    """Owns SKYLA's filter policy inside one network namespace.

    The namespace is a parameter rather than a constant so the whole thing can be
    exercised against throwaway namespaces. It is never defaulted to the live
    gateway namespace: a caller that wants to act on the real one has to say so.
    """

    def __init__(self, ns: str, *, relay_port: int = DEFAULT_RELAY_PORT,
                 workload_iface: str = "", uplink_iface: str = "",
                 workload_ip: str = "", relay_dest: str = ""):
        if not ns:
            raise ValueError("a namespace is required; this module does not "
                             "manage the host ruleset")
        self.ns = ns
        self.spec = ForwardSpec(relay_port=relay_port,
                                workload_iface=workload_iface,
                                uplink_iface=uplink_iface,
                                workload_ip=workload_ip,
                                relay_dest=relay_dest)
        self.forward_hook = gw_forward_hook(ns)
        self.output_hook = gw_output_hook(ns)

    # ---------------------------------------------------------------- plumbing
    def _ipt(self, *args: str) -> subprocess.CompletedProcess:
        return _run(["ip", "netns", "exec", self.ns, "iptables", *args])

    def _must(self, args: Iterable[str], label: str, rep: PolicyReport) -> None:
        cmd = list(args)
        r = self._ipt(*cmd)
        if r.returncode != 0:
            raise PolicyError(
                f"{label}: {(r.stderr or r.stdout).strip()[:200]}")
        rep.changed = True
        rep.steps.append(label)

    # ---------------------------------------------------------- backend check
    def backend(self) -> str:
        """Which iptables implementation is actually in use.

        `iptables-nft` and `iptables-legacy` keep separate rulesets. Writing
        through one and reading through the other succeeds and enforces nothing,
        so the backend is recorded rather than assumed.
        """
        r = _run(["ip", "netns", "exec", self.ns, "iptables", "--version"])
        out = (r.stdout or r.stderr).strip()
        if "nf_tables" in out:
            return "nf_tables"
        if "legacy" in out:
            return "legacy"
        return out.splitlines()[0] if out else "unknown"

    # --------------------------------------------------------------- discovery
    def discover(self) -> list[HookState]:
        sts = []
        for hook in (self.forward_hook, self.output_hook):
            sts.append(self._discover_hook(hook))
        return sts

    def _discover_hook(self, hook: Hook) -> HookState:
        st = HookState(hook=hook)
        parent = self._ipt("-S", hook.parent)
        if parent.returncode == 0:
            st.jumps = [Rule.parse(l) for l in parent.stdout.splitlines()
                        if l.startswith(f"-A {hook.parent}")
                        and hook.chain in l.split()]
            for line in parent.stdout.splitlines():
                if line.startswith(f"-P {hook.parent} "):
                    st.parent_policy = line.split()[2]
            # Uncommented rules sitting in the hook ahead of/around our jump.
            st.parent_rules = [
                Rule.parse(l) for l in parent.stdout.splitlines()
                if l.startswith(f"-A {hook.parent}")
                and not Rule.parse(l).owned]
        chain = self._ipt("-S", hook.chain)
        if chain.returncode == 0:
            st.present_chain = True
            st.rules = [Rule.parse(l) for l in chain.stdout.splitlines()
                        if l.startswith(f"-A {hook.chain}")]
        return st

    # ------------------------------------------------------- ownership checks
    def ownership(self, st: HookState) -> str:
        """``owned`` | ``absent`` | ``ambiguous``.

        A chain with the right *name* but no marker is not ours. Neither is a
        chain whose marker belongs to a different role. Adopting by name is
        exactly the mistake that gets somebody else's rules flushed.
        """
        if not st.present_chain:
            return "absent"
        markers = {r.marker for r in st.rules if r.marker}
        if st.rules and markers == {st.hook.marker}:
            return "owned"
        if not st.rules and st.our_jumps:
            # Secondary evidence, and it is not a fudge. Flushing a chain does
            # not remove the jump that reaches it, and a comment on that jump is
            # a marker SKYLA wrote into the built-in chain. Without this rule a
            # flushed chain could never be adopted again: ownership would read
            # "ambiguous" forever and the policy could not be restored, which is
            # precisely the unrecoverable state the fail-closed design exists to
            # avoid. Measured: `-F` left the jump in place and converge refused.
            return "owned"
        return "ambiguous"

    # ------------------------------------------------------------------ plan
    def plan(self, states: list[HookState] | None = None) -> list[str]:
        """The steps convergence would take. Pure with respect to the kernel."""
        states = states if states is not None else self.discover()
        steps: list[str] = []
        for st in states:
            own = self.ownership(st)
            if own == "ambiguous":
                steps.append(f"refuse: chain {st.hook.chain} exists but "
                             f"ownership is ambiguous")
                continue
            if st.parent_policy != "DROP":
                steps.append(f"set {st.hook.parent} policy DROP in {self.ns}")
            if own == "absent":
                steps.append(f"create chain {st.hook.chain}")
            if st.duplicate_jumps:
                steps.append(f"remove {len(st.our_jumps) - 1} duplicate jump(s) "
                             f"into {st.hook.chain}")
            elif not st.our_jumps and not st.foreign_jumps:
                steps.append(f"install jump {st.hook.parent} -> {st.hook.chain}")
            if own != "owned" or not st.rules:
                steps.append(f"populate {st.hook.chain} with the {st.hook.role} policy")
        # The policy is only complete when the hooks are restrictive.
        return steps

    # --------------------------------------------------------------- converge
    def converge(self, *, dry_run: bool = False) -> PolicyReport:
        """Install the declared policy. Idempotent; refuses on ambiguity."""
        rep = PolicyReport(backend=self.backend())
        rep.ipv6_disabled = self.ipv6_disabled()

        if dry_run:
            rep.steps = self.plan()
            rep.changed = bool(rep.steps)
            return rep

        with self._lock():
            states = self.discover()

            # Refuse before touching anything: an ambiguous chain may hold
            # somebody else's rules, and flushing it would delete them.
            for st in states:
                if self.ownership(st) == "ambiguous":
                    rep.refused = True
                    rep.foreign.append(
                        f"chain {st.hook.chain} exists in {self.ns} but carries no "
                        f"unambiguous ownership marker; refusing to modify it")
                    return rep
                for j in st.foreign_jumps:
                    rep.foreign.append(
                        f"{st.hook.parent} in {self.ns} has a jump to "
                        f"{st.hook.chain} that is not ours ({j.render()})")
                for pr in st.parent_rules:
                    if pr.action == "ACCEPT":
                        # Applying our policy cannot make this hook correct while
                        # a foreign ACCEPT sits in front of it. Say so instead of
                        # reporting a success that is not one.
                        rep.refused = True
                        rep.foreign.append(
                            f"{st.hook.parent} in {self.ns} has a foreign ACCEPT "
                            f"that precedes the owned chain; refusing to claim a "
                            f"correct policy: {pr.render()}")
            if rep.refused:
                return rep

            if rep.refused:
                rep.changed = False
                return rep

            # 1. Restrictive baseline FIRST. Enabling nothing here; this can only
            #    remove permission, so a crash after this point is safe.
            for st in states:
                if st.parent_policy != "DROP":
                    self._must(("-P", st.hook.parent, "DROP"),
                               f"set {st.hook.parent} policy DROP", rep)

            # 2. Create owned chains.
            for st in states:
                if not st.present_chain:
                    self._must(("-N", st.hook.chain), f"create chain {st.hook.chain}", rep)

            # 3. Populate policies.
            for st in states:
                self._populate(st.hook, rep)

            # 4. Exactly one owned jump per hook, placed before anything else
            #    that might drop.
            for st in states:
                self._ensure_jump(st.hook, st, rep)

            rep.state = None  # populated by verify()
        after = self.verify()
        rep.problems.extend(after.problems)
        rep.foreign.extend(after.foreign)
        rep.applied = not rep.problems and not rep.refused
        return rep

    def _populate(self, hook: Hook, rep: PolicyReport) -> None:
        """Fill an owned chain with the declared rules.

        Existing rules are only flushed when every one of them is ours under this
        exact marker; that was checked by `converge` before calling here.
        """
        want = self._desired_rules(hook)
        have = self._discover_hook(hook).rules
        if [r.canon for r in have] == [r.canon for r in want]:
            return
        self._must(("-F", hook.chain), f"clear {hook.chain} for rewrite", rep)
        for rule in want:
            self._must(("-A", hook.chain, *rule.args),
                       f"add rule to {hook.chain}: {rule.args[-3:]}", rep)

    def _desired_rules(self, hook: Hook) -> list[Rule]:
        m = hook.marker
        c = lambda extra: ("-m", "comment", "--comment", m, *extra)
        if hook.role == "gw":
            rules = [
                # Order is the policy. Each block is placed where a rule must sit
                # relative to the others, and the comments say why.
                #
                # 1. Metadata is never a legal destination, under any condition.
                Rule(c(("-d", "169.254.169.254/32", "-j", "DROP")), m),
                # 2. Malformed state must not be picked up by the stateful rule.
                Rule(c(("-m", "conntrack", "--ctstate", "INVALID", "-j", "DROP")), m),
                # 3. Replies for connections already admitted.
                Rule(c(("-m", "conntrack", "--ctstate",
                        "ESTABLISHED,RELATED", "-j", "ACCEPT")), m),
                # 4. Explicit return path to the workload's own address, which
                #    sits inside 10.0.0.0/8 (step 6 would otherwise black-hole
                #    every reply and the relay would look "connected" while
                #    carrying nothing).
                *([Rule(c(("-d", self.spec.workload_ip, "-j", "ACCEPT")), m)]
                  if self.spec.workload_ip else []),
                # 5. The one authorised forwarding path: the workload's
                #    connection to the relay port, optionally pinned to the
                #    relay's exact destination. This MUST precede the private
                #    drops in step 6, because in production the relay's
                #    destination (10.201.0.1) is inside 10.0.0.0/8.
                *([Rule(c((
                    "-i", self.spec.workload_iface, "-o", self.spec.uplink_iface,
                    "-p", "tcp",
                    *(["-d", self.spec.relay_dest] if self.spec.relay_dest else []),
                    "--dport", str(self.spec.relay_port),
                    "-j", "ACCEPT")), m)]
                  if self.spec.permit_relay and self.spec.workload_iface
                  and self.spec.uplink_iface else []),
                # 6. Private and reserved space is not a legal forwarding target
                #    beyond what step 5 explicitly named.
                Rule(c(("-d", "10.0.0.0/8", "-j", "DROP")), m),
                Rule(c(("-d", "172.16.0.0/12", "-j", "DROP")), m),
                Rule(c(("-d", "192.168.0.0/16", "-j", "DROP")), m),
                Rule(c(("-d", "127.0.0.0/8", "-j", "DROP")), m),
            ]
            # Terminal deny inside the chain as well as the DROP policy: two
            # independent mechanisms, so deleting either one does not open the
            # path. This is the specific weakness of the old trailing-DROP.
            rules.append(Rule(c(("-j", "DROP")), m))
            return rules
        # OUTPUT (proxy's own upstream traffic, locally generated here)
        return [
            Rule(c(("-o", "lo", "-j", "ACCEPT")), m),
            Rule(c(("-m", "conntrack", "--ctstate",
                    "ESTABLISHED,RELATED", "-j", "ACCEPT")), m),
            # The proxy resolves the destination name before dialling the vetted
            # IP (netguard.validate_url -> socket.getaddrinfo), so DNS is load
            # bearing, not incidental: /etc/resolv.conf on this image is
            # nameserver 8.8.8.8. Denying it would break every CONNECT while
            # looking like a working strict policy.
            *[Rule(c(("-d", dns, "-p", "udp", "--dport", "53", "-j", "ACCEPT")), m)
              for dns in sorted(self.dns_resolvers())],
            *[Rule(c(("-d", dns, "-p", "tcp", "--dport", "53", "-j", "ACCEPT")), m)
              for dns in sorted(self.dns_resolvers())],
            # The proxy may reach the upstream relay surface only.
            *[Rule(c(("-p", "tcp", "--dport", str(p), "-j", "ACCEPT")), m)
              for p in sorted(self.upstream_ports())],
            Rule(c(("-j", "DROP")), m),
        ]

    @staticmethod
    def upstream_ports() -> set[int]:
        from skyla.egress_gateway import UPSTREAM_TCP_PORTS
        return set(UPSTREAM_TCP_PORTS)

    @staticmethod
    def dns_resolvers() -> set[str]:
        from skyla.egress_gateway import DNS_RESOLVERS
        return set(DNS_RESOLVERS)

    def _ensure_jump(self, hook: Hook, st: HookState, rep: PolicyReport) -> None:
        """Exactly one owned jump, and it goes in at the top.

        Duplicates are removed only when they match this hook's marker exactly;
        anything else was already reported as foreign and left alone.
        """
        dups = st.our_jumps[1:]
        for _ in dups:
            self._must((_insert_flag_for_delete(), hook.parent, "-j", hook.chain,
                        "-m", "comment", "--comment", hook.marker),
                       f"remove duplicate jump into {hook.chain}", rep)
        if not st.our_jumps:
            self._must(("-I", hook.parent, "1", "-j", hook.chain,
                        "-m", "comment", "--comment", hook.marker),
                       f"install jump {hook.parent} -> {hook.chain}", rep)

    # --------------------------------------------------------------- verify
    def verify(self) -> PolicyReport:
        """Compare actual kernel state to the declared policy.

        Nothing here trusts a previous command's exit code. Every claim is read
        back from `iptables -S`.
        """
        rep = PolicyReport(backend=self.backend())
        rep.ipv6_disabled = self.ipv6_disabled()
        for st in self.discover():
            hook = st.hook
            if not st.present_chain:
                rep.problems.append(
                    f"owned chain {hook.chain} is missing from {self.ns}; "
                    f"{hook.parent} falls through to policy {st.parent_policy}")
            own = self.ownership(st)
            if own != "owned":
                rep.problems.append(
                    f"chain {hook.chain} ownership is {own!r}, expected 'owned'")
            if st.parent_policy != "DROP":
                # The load-bearing property: policy must be restrictive.
                rep.problems.append(
                    f"{hook.parent} policy in {self.ns} is "
                    f"{st.parent_policy or 'unknown'}, expected DROP")
            if not st.our_jumps:
                rep.problems.append(f"no jump from {hook.parent} into {hook.chain}")
            if st.duplicate_jumps:
                rep.problems.append(
                    f"{len(st.our_jumps)} duplicate jumps from {hook.parent} "
                    f"into {hook.chain}")
            for j in st.foreign_jumps:
                rep.foreign.append(
                    f"{hook.parent} has a jump into {hook.chain} that is not ours: "
                    f"{j.render()}")
            for pr in st.parent_rules:
                if pr.action == "ACCEPT" or (pr.action == "" and not pr.owned):
                    # An ACCEPT here is evaluated before our chain is reached, so
                    # it grants exactly the traffic the owned policy would deny.
                    # It is not ours to delete: report it and fail verification.
                    rep.foreign.append(
                        f"{hook.parent} in {self.ns} has a rule that bypasses the "
                        f"owned policy: {pr.render()}")
                    if pr.action == "ACCEPT":
                        rep.problems.append(
                            f"{hook.parent} accepts traffic before the owned chain "
                            f"can deny it: {pr.render()}")
            have = [r.canon for r in st.rules]
            want = [r.canon for r in self._desired_rules(hook)]
            if have != want:
                missing = [w for w in want if w not in have]
                extra = [h for h in have if h not in want]
                detail = ""
                if missing:
                    detail += f"; missing {missing[0]}"
                if extra:
                    detail += f"; unexpected {extra[0]}"
                rep.problems.append(
                    f"chain {hook.chain} does not match the declared policy "
                    f"({len(have)} rules present, {len(want)} expected){detail}")
            for r in st.foreign_rules:
                rep.foreign.append(
                    f"chain {hook.chain} contains a rule that is not ours: "
                    f"{r.render()}")
        if not rep.ipv6_disabled:
            # Option B in the audit: no v6 path at all, and that is verified
            # rather than assumed.
            rep.problems.append(
                f"IPv6 is not disabled inside {self.ns}; an ACCEPT-default v6 "
                f"FORWARD policy would be reachable")
        return rep

    def ipv6_disabled(self) -> bool:
        path = "/proc/sys/net/ipv6/conf/all/disable_ipv6"
        r = _run(["ip", "netns", "exec", self.ns, "cat", path])
        return r.returncode == 0 and r.stdout.strip() == "1"

    # -------------------------------------------------------------- teardown
    def teardown(self) -> PolicyReport:
        """Remove only positively-owned artifacts. Never flushes blindly."""
        rep = PolicyReport(backend=self.backend())
        rep.ipv6_disabled = self.ipv6_disabled()
        with self._lock():
            for st in self.discover():
                hook = st.hook
                if st.foreign_jumps or st.foreign_rules:
                    rep.foreign.append(
                        f"chain {hook.chain} holds rules we did not install; "
                        f"leaving it in place")
                    continue
                for _ in st.our_jumps:
                    self._must((_delete_flag(), hook.parent, "-j", hook.chain,
                                "-m", "comment", "--comment", hook.marker),
                               f"remove jump {hook.parent} -> {hook.chain}", rep)
                if st.present_chain and self.ownership(st) == "owned":
                    if st.rules:
                        self._must(("-F", hook.chain), f"flush {hook.chain}", rep)
                    self._must(("-X", hook.chain), f"delete chain {hook.chain}", rep)

            # The post-condition is checked by re-reading the kernel, but it is a
            # different question from verify()'s: after removal the chains are
            # *supposed* to be gone. Re-using verify() here reported its own
            # expected outcome ("ownership is 'absent'") as a problem.
            residual = self.discover()
        for st in residual:
            if st.present_chain:
                rep.problems.append(
                    f"chain {st.hook.chain} still present after teardown")
            if st.our_jumps:
                rep.problems.append(
                    f"jump from {st.hook.parent} into {st.hook.chain} survived")
            # Removal must never leave the hook permissive.
            if st.parent_policy != "DROP":
                rep.problems.append(
                    f"{st.hook.parent} policy is {st.parent_policy!r} after "
                    f"teardown; removal must not leave forwarding permissive")
        return rep

    # ------------------------------------------------------------------ lock
    # The lock lives in a root-owned directory that only the SKYLA group may
    # write. NOT /tmp, and NOT world-writable.
    #
    # History, because both wrong answers were shipped first:
    #   v1  /tmp/skyla-fwpol-<ns>-<euid>.lock  -- per-uid, so two users held two
    #       different locks for one namespace and did not serialise at all.
    #   v2  /tmp/skyla-locks/ns-<inode>.lock at 0666 in a 1777 directory -- did
    #       serialise, but any local user could open and flock the file, denying
    #       the real service (demonstrated: uid 1001 held the lock and the root
    #       service could not even open it, raising PermissionError rather than
    #       LockedOut).
    #
    # v3 (this): a dedicated directory, mode 0750, owned root:<group>, where
    # <group> is the SKYLA service group. Only members of that group can create
    # or open a lock, so an unrelated local user cannot take one. Files are
    # created 0640 group-writable, enough for every authorised process and not
    # for anyone else.
    LOCK_DIR = "/run/skyla/locks"
    LOCK_GROUP = "skyla"

    @classmethod
    def lock_dir(cls) -> str:
        """Resolve the lock directory, honouring an explicit override.

        SKYLA_LOCK_DIR exists so tests and non-systemd runs use a private
        directory instead of competing for the production one. It is not a
        security boundary: whoever can set the environment of the service can
        already run its code.
        """
        return os.environ.get("SKYLA_LOCK_DIR", cls.LOCK_DIR)

    def _lock_path(self) -> str:
        """Lock file keyed on namespace identity (the inode).

        The identity must not depend on the caller: uid-keyed names were the
        original defect. The inode is the same identity `egress_client` and
        `topology` already use for the same purpose.
        """
        base = self.lock_dir()
        os.makedirs(base, exist_ok=True)
        self._ensure_lock_dir(base)
        return os.path.join(base, f"ns-{namespace_identity(self.ns)}.lock")

    @staticmethod
    def _ensure_lock_dir(base: str) -> None:
        """Make the directory usable without making it usable by everyone.

        Only a process with the privileges to *manage* the directory tightens
        it; a service user that cannot chmod simply proceeds, because the
        installer is responsible for creating it correctly and refusing to run
        if it is not.
        """
        if base == FirewallPolicy.LOCK_DIR:
            try:
                os.chmod(base, 0o750)
            except PermissionError:
                pass
            try:
                import grp
                gid = grp.getgrnam(FirewallPolicy.LOCK_GROUP).gr_gid
                os.chown(base, 0, gid)
            except (KeyError, PermissionError):
                pass

    @contextmanager
    def _lock(self):
        """Serialise policy operations.

        Two concurrent applies interleave `-F` and `-A` and can leave a
        half-populated chain. Policy removal racing application can delete a
        chain that was just created. Both are prevented by one lock per
        namespace, held for the whole operation.
        """
        path = self._lock_path()
        # 0640 and group-owned: writable by every authorised process in the
        # SKYLA group, by nobody else. A pre-existing file is not re-chmod'd --
        # if it has the wrong mode, the correct response is to notice, not to
        # silently widen it.
        old_umask = os.umask(0o027)
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o640)
        finally:
            os.umask(old_umask)
        try:
            import grp
            gid = grp.getgrnam(self.LOCK_GROUP).gr_gid
            if os.stat(path).st_gid != gid:
                os.fchown(fd, -1, gid)
        except (KeyError, PermissionError, OSError):
            pass
        fh = os.fdopen(fd, "r+")
        try:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise LockedOut(
                    f"another policy operation holds {path}") from None
            yield
        finally:
            try:
                fcntl.flock(fh, fcntl.LOCK_UN)
            finally:
                fh.close()


def _insert_flag_for_delete() -> str:
    # `iptables -D` removes the first matching rule, which is what is wanted
    # after confirming there is more than one identical owned jump.
    return "-D"


def _delete_flag() -> str:
    return "-D"

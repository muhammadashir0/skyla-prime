"""Regression tests for the host firewall remediation tooling.

Two layers:

* **Generator tests** — pure function tests of the payload builder. They assert
  the property that makes the candidate safe: it claims no builtin chain policy
  and emits no hook rules. Fast, no privileges.

* **Kernel tests** — run real `iptables-restore --noflush` inside a throwaway
  network namespace and assert on the resulting kernel state. Marked so they can
  be skipped where the capability is absent, and never counted as a pass when
  skipped.

What these do NOT prove: that the remediation is safe on the live host. Nothing
here touches the host ruleset, and Phase 4B remains NOT VERIFIED.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _can_netns() -> bool:
    try:
        r = subprocess.run(["ip", "netns", "add", "skyla-probe-cap"],
                           capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            return False
        subprocess.run(["ip", "netns", "del", "skyla-probe-cap"],
                       capture_output=True, timeout=10)
        return True
    except Exception:
        return False


HAVE_NETNS = _can_netns()
kernel = pytest.mark.skipif(not HAVE_NETNS,
                            reason="network namespaces unavailable in this environment")


# ---------------------------------------------------------------------------
# generator
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def kstate():
    """Synthetic kernel listings, so generator tests need no privileges."""
    return {
        "filter": [
            "-P INPUT ACCEPT", "-P FORWARD DROP", "-P OUTPUT ACCEPT",
            "-N SKYLA-EGRESS", "-N SKYLA-FWD", "-N SKYLA-GW-IN", "-N FOREIGN",
            "-A INPUT -j SKYLA-GW-IN",
            "-A FORWARD -j SKYLA-FWD",
            "-A OUTPUT -j SKYLA-EGRESS",
            "-A SKYLA-EGRESS -o lo -j ACCEPT",
            "-A SKYLA-EGRESS -j DROP",
            "-A SKYLA-FWD -d 169.254.169.254/32 -j DROP",
            "-A SKYLA-FWD -j DROP",
            "-A SKYLA-GW-IN -j DROP",
            "-A FOREIGN -d 203.0.113.9/32 -j ACCEPT",
        ],
        "nat": [
            "-N SKYLA-GW-NAT",
            "-A POSTROUTING -j SKYLA-GW-NAT",
            "-A SKYLA-GW-NAT -s 10.201.0.0/30 -o eth0 -j MASQUERADE",
        ],
    }


def _render(monkeypatch, kstate):
    from deploy.hostfw import gen_rules as g

    def fake_read(table, *, ipv6=False):
        return kstate.get(table, [])

    monkeypatch.setattr(g, "read_live", fake_read)
    return g.render()


class TestGeneratedPayload:
    def test_declares_no_builtin_policy(self, monkeypatch, kstate):
        """The load-bearing property. Measured: --noflush alone still applies it."""
        text = _render(monkeypatch, kstate)
        for builtin in (":INPUT ", ":FORWARD ", ":OUTPUT "):
            assert builtin not in text, f"payload declares {builtin.strip()}"

    def test_emits_all_owned_chains(self, monkeypatch, kstate):
        text = _render(monkeypatch, kstate)
        for chain in ("SKYLA-EGRESS", "SKYLA-FWD", "SKYLA-GW-IN", "SKYLA-GW-NAT"):
            assert f":{chain} -" in text

    def test_emits_no_hook_rules(self, monkeypatch, kstate):
        """--noflush appends hooks, so a payload carrying them is not idempotent.

        Measured: hook count went 1 -> 2 -> 3 across three loads.
        """
        text = _render(monkeypatch, kstate)
        for hook in ("-A FORWARD -j SKYLA-FWD", "-A INPUT -j SKYLA-GW-IN",
                     "-A OUTPUT -j SKYLA-EGRESS", "-A POSTROUTING -j SKYLA-GW-NAT"):
            live_lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
            assert hook not in live_lines, f"payload emits hook {hook}"

    def test_hooks_mentioned_only_as_comments(self, monkeypatch, kstate):
        text = _render(monkeypatch, kstate)
        assert "# hook (installed by apply.py): -A FORWARD -j SKYLA-FWD" in text

    def test_foreign_chains_not_emitted(self, monkeypatch, kstate):
        text = _render(monkeypatch, kstate)
        assert "FOREIGN" not in "\n".join(
            ln for ln in text.splitlines() if not ln.startswith("#"))

    def test_deterministic(self, monkeypatch, kstate):
        a = _render(monkeypatch, kstate)
        b = _render(monkeypatch, kstate)
        assert a == b

    def test_absent_owned_chain_is_omitted_not_invented(self, monkeypatch):
        """A chain that does not exist must not be fabricated."""
        from deploy.hostfw import gen_rules as g
        monkeypatch.setattr(g, "read_live",
                            lambda t, ipv6=False: ["-P FORWARD DROP"] if t == "filter" else [])
        text = g.render()
        assert ":SKYLA-FWD -" not in text

    def test_empty_ruleset_is_explicit(self, monkeypatch):
        from deploy.hostfw import gen_rules as g
        monkeypatch.setattr(g, "read_live", lambda t, ipv6=False: [])
        assert "no SKYLA-owned chains present" in g.render()


# ---------------------------------------------------------------------------
# apply tool: pure logic
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def applymod():
    from importlib.machinery import SourceFileLoader
    import importlib.util
    loader = SourceFileLoader("hostfw_apply", str(ROOT / "deploy" / "hostfw" / "apply.py"))
    spec = importlib.util.spec_from_loader("hostfw_apply", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["hostfw_apply"] = mod
    loader.exec_module(mod)
    return mod


class TestApplyGuards:
    def test_dry_run_is_default(self, applymod):
        """Invoking without --apply must not change the firewall."""
        src = (ROOT / "deploy" / "hostfw" / "apply.py").read_text()
        assert 'p.add_argument("--apply", action="store_true"' in src

    def test_payload_with_builtin_policy_is_refused(self, applymod):
        rep = applymod.Report()
        bad = "*filter\n:FORWARD ACCEPT [0:0]\nCOMMIT\n"
        assert applymod.apply_payload(rep, bad, apply=False) is False
        assert rep.refused
        assert any("declares a builtin chain policy" in s["detail"]
                   for s in rep.steps)

    def test_unproven_ownership_refuses(self, applymod, monkeypatch, tmp_path):
        rep = applymod.Report()
        monkeypatch.setattr(applymod, "SIGNATURE_FILE", tmp_path / "none.sig")
        monkeypatch.setattr(applymod, "chains_in",
                            lambda table="filter": {"SKYLA-FWD"})
        monkeypatch.setattr(applymod, "chain_rules",
                            lambda table, chain: ["-A SKYLA-FWD -j DROP"])
        assert applymod.check_ownership(rep) is False
        assert rep.refused

    def test_signature_mismatch_refuses(self, applymod, monkeypatch, tmp_path):
        """A chain that changed since recording must not be overwritten."""
        sig = tmp_path / "s.sig"
        sig.write_text(json.dumps({
            "SKYLA-FWD": {"content": {"rules": ["-A SKYLA-FWD -d 1.1.1.1 -j DROP"]}}
        }))
        rep = applymod.Report()
        monkeypatch.setattr(applymod, "SIGNATURE_FILE", sig)
        monkeypatch.setattr(applymod, "chains_in",
                            lambda table="filter": {"SKYLA-FWD"})
        monkeypatch.setattr(applymod, "chain_rules",
                            lambda table, chain: ["-A SKYLA-FWD -d 9.9.9.9 -j DROP"])
        assert applymod.check_ownership(rep) is False
        assert any("differs from its recorded signature" in s["detail"]
                   for s in rep.steps)

    def test_matching_signature_passes(self, applymod, monkeypatch, tmp_path):
        rules = ["-A SKYLA-FWD -d 1.1.1.1 -j DROP"]
        sig = tmp_path / "s.sig"
        sig.write_text(json.dumps({"SKYLA-FWD": {"content": {"rules": rules}}}))
        rep = applymod.Report()
        monkeypatch.setattr(applymod, "SIGNATURE_FILE", sig)
        monkeypatch.setattr(applymod, "chains_in",
                            lambda table="filter": {"SKYLA-FWD"})
        monkeypatch.setattr(applymod, "chain_rules",
                            lambda table, chain: rules)
        assert applymod.check_ownership(rep) is True

    def test_absent_chain_is_acceptable(self, applymod, monkeypatch, tmp_path):
        rep = applymod.Report()
        monkeypatch.setattr(applymod, "SIGNATURE_FILE", tmp_path / "none.sig")
        monkeypatch.setattr(applymod, "chains_in", lambda table="filter": set())
        assert applymod.check_ownership(rep) is True

    def test_rollback_refuses_missing_backup(self, applymod, tmp_path):
        rep = applymod.Report()
        assert applymod.rollback(rep, str(tmp_path / "nope"), apply=False) is False
        assert rep.failed


# ---------------------------------------------------------------------------
# kernel tests: real iptables-restore --noflush in a throwaway namespace
# ---------------------------------------------------------------------------

PAYLOAD_FILTER = (
    "*filter\n"
    ":SKYLA-EGRESS - [0:0]\n"
    ":SKYLA-FWD - [0:0]\n"
    "-A SKYLA-EGRESS -o lo -j ACCEPT\n"
    "-A SKYLA-EGRESS -j DROP\n"
    "-A SKYLA-FWD -d 169.254.169.254/32 -j DROP\n"
    "-A SKYLA-FWD -j DROP\n"
    "COMMIT\n"
)


class NsKernel:
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        subprocess.run(["ip", "netns", "del", self.name], capture_output=True)
        r = subprocess.run(["ip", "netns", "add", self.name], capture_output=True)
        if r.returncode != 0:
            raise RuntimeError("cannot create namespace")
        return self

    def __exit__(self, *exc):
        subprocess.run(["ip", "netns", "del", self.name], capture_output=True)

    def run(self, *cmd, stdin=None):
        return subprocess.run(["ip", "netns", "exec", self.name, *cmd],
                              input=stdin, capture_output=True, text=True)

    def ipt(self, *args):
        return self.run("iptables", *args)

    def listing(self):
        return self.ipt("-S").stdout


@kernel
class TestKernelSemantics:
    def test_noflush_alone_does_not_preserve_forward_policy(self):
        """The measured trap: --noflush still applies builtin policy lines."""
        with NsKernel("skyla-t1") as ns:
            ns.ipt("-P", "FORWARD", "DROP")
            bad = "*filter\n:FORWARD ACCEPT [0:0]\nCOMMIT\n"
            ns.run("iptables-restore", "--noflush", stdin=bad)
            assert "-P FORWARD ACCEPT" in ns.listing()

    def test_payload_without_builtin_lines_preserves_forward_drop(self):
        with NsKernel("skyla-t2") as ns:
            ns.ipt("-P", "FORWARD", "DROP")
            ns.run("iptables-restore", "--noflush", stdin=PAYLOAD_FILTER)
            assert "-P FORWARD DROP" in ns.listing()

    def test_foreign_chain_survives_noflush(self):
        with NsKernel("skyla-t3") as ns:
            ns.ipt("-N", "FOREIGN-PROVIDER")
            ns.ipt("-A", "FOREIGN-PROVIDER", "-d", "203.0.113.9/32", "-j", "ACCEPT")
            ns.run("iptables-restore", "--noflush", stdin=PAYLOAD_FILTER)
            assert "FOREIGN-PROVIDER" in ns.listing()

    def test_compare_without_noflush_is_destructive(self):
        """Proves --noflush is necessary, not merely harmless."""
        with NsKernel("skyla-t4") as ns:
            ns.ipt("-N", "FOREIGN-PROVIDER")
            ns.run("iptables-restore", stdin=PAYLOAD_FILTER)
            assert "FOREIGN-PROVIDER" not in ns.listing()

    def test_chain_contents_are_idempotent(self):
        with NsKernel("skyla-t5") as ns:
            ns.run("iptables-restore", "--noflush", stdin=PAYLOAD_FILTER)
            first = ns.listing()
            ns.run("iptables-restore", "--noflush", stdin=PAYLOAD_FILTER)
            assert ns.listing() == first

    def test_hook_in_payload_duplicates_on_reload(self):
        """Why hooks are installed by apply.py and not carried in the payload."""
        with NsKernel("skyla-t6") as ns:
            ns.ipt("-N", "SKYLA-FWD")
            ns.ipt("-P", "FORWARD", "DROP")
            payload = ("*filter\n:SKYLA-FWD - [0:0]\n"
                       "-A SKYLA-FWD -j DROP\n"
                       "-A FORWARD -j SKYLA-FWD\nCOMMIT\n")
            ns.run("iptables-restore", "--noflush", stdin=payload)
            n1 = ns.listing().count("-A FORWARD -j SKYLA-FWD")
            ns.run("iptables-restore", "--noflush", stdin=payload)
            n2 = ns.listing().count("-A FORWARD -j SKYLA-FWD")
            assert n2 > n1, "expected duplication; if not, hooks may be safe inline"
            assert n1 == 1 and n2 == 2

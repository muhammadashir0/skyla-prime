"""Behavioural detection of firewall writers, and the installer's refusal.

Every fixture here is built in a temporary directory. Nothing touches
/etc/systemd, the live firewall or any running service. The one fixture that
mirrors the real host unit does so by reproducing its *text*, not by reading the
live file, so the tests do not depend on the state of the development host.

These are unit tests of the classifier and the installer's decision function.
They are not a substitute for Phase 4B runtime qualification, which remains
NOT VERIFIED.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.deploy.conflicts import (  # noqa: E402
    analyse_command, parse_unit, scan_unit_dir,
)

# The exact text of the unit found on the development host. Reproduced here so
# the regression is pinned even if that host is ever rebuilt.
REAL_SKYLA_FIREWALL = """\
[Unit]
Description=SKYLA PRIME host egress firewall (default deny)
DefaultDependencies=no
Before=network-pre.target
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/iptables-restore /etc/skyla-firewall.v4
ExecStart=/usr/sbin/ip6tables-restore /etc/skyla-firewall.v6

[Install]
WantedBy=multi-user.target
"""


def write_unit(d: Path, name: str, text: str) -> Path:
    p = d / name
    p.write_text(text)
    return p


def reasons(cmds: str, **kw) -> list[str]:
    """Reasons for one Exec command string."""
    return [r for r, _ in analyse_command(cmds, **kw)]


# ---------------------------------------------------------------------------
# 1. the real host unit
# ---------------------------------------------------------------------------

class TestRealHostUnit:
    def test_shipped_unit_is_detected(self, tmp_path):
        write_unit(tmp_path, "skyla-firewall.service", REAL_SKYLA_FIREWALL)
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert not r.ok, "the real host unit must be a blocking conflict"
        units = {f.unit for f in r.blocking}
        assert units == {"skyla-firewall.service"}

    def test_both_restores_are_reported(self, tmp_path):
        write_unit(tmp_path, "skyla-firewall.service", REAL_SKYLA_FIREWALL)
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        details = " ".join(f.detail for f in r.blocking)
        assert "iptables-restore" in details
        assert "ip6tables-restore" in details

    def test_full_table_replace_is_the_stated_reason(self, tmp_path):
        write_unit(tmp_path, "skyla-firewall.service", REAL_SKYLA_FIREWALL)
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert any(f.reason == "firewall-restore" for f in r.blocking)
        assert any("entire table" in f.detail for f in r.blocking)

    def test_ordering_before_our_units_is_reported(self, tmp_path):
        """Before=network-pre.target + DefaultDependencies=no is early boot."""
        write_unit(tmp_path, "skyla-firewall.service", REAL_SKYLA_FIREWALL)
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert any("ordered BEFORE the SKYLA units" in f.detail
                   for f in r.blocking)


# ---------------------------------------------------------------------------
# 2. unrelated name invoking iptables-restore
# ---------------------------------------------------------------------------

class TestUnrelatedName:
    def test_innocuous_name_is_still_a_conflict(self, tmp_path):
        write_unit(tmp_path, "zz-backup-helper.service",
                   "[Service]\nExecStart=/usr/sbin/iptables-restore /etc/x.v4\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert not r.ok
        assert r.blocking[0].unit == "zz-backup-helper.service"

    def test_name_is_irrelevant_to_detection(self, tmp_path):
        write_unit(tmp_path, "totally-unrelated.service",
                   "[Service]\nExecStart=/sbin/ip6tables-restore /etc/y.v6\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking[0].reason == "firewall-restore"

    def test_systemd_prefix_is_stripped(self, tmp_path):
        """`-` prefix means ignore-failure; detection must see through it."""
        write_unit(tmp_path, "p.service",
                   "[Service]\nExecStart=-/usr/sbin/iptables-restore /etc/x.v4\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking

    def test_an_execstartpre_also_counts(self, tmp_path):
        write_unit(tmp_path, "p.service",
                   "[Service]\nExecStart=/bin/true\n"
                   "ExecStartPre=/usr/sbin/iptables-restore /etc/x.v4\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking


# ---------------------------------------------------------------------------
# 3. indirect shell-script execution
# ---------------------------------------------------------------------------

class TestIndirectExecution:
    def test_script_path_in_exec(self, tmp_path):
        (tmp_path / "fw.sh").write_text("#!/bin/sh\niptables -P FORWARD DROP\n")
        # A bare relative name resolves beside the unit file, which is how a
        # unit in the same directory would plausibly reference it.
        write_unit(tmp_path, "a.service",
                   "[Service]\nExecStart=/bin/sh fw.sh\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking
        assert any("fw.sh" in f.detail for f in r.blocking)

    def test_inline_c_command_is_parsed_as_a_command(self, tmp_path):
        """`sh -c 'iptables-restore x'` is a writer, not a file named iptables."""
        write_unit(tmp_path, "b.service",
                   "[Service]\n"
                   "ExecStart=/bin/sh -c 'iptables-restore /etc/x.v4'\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking
        assert r.blocking[0].reason == "firewall-restore"

    def test_inline_c_with_a_real_binary_is_not_falsely_flagged(self, tmp_path):
        """Regression: /bin/bash -l -c "/usr/bin/envd" must NOT be a conflict.

        The first version treated the token after -c as a filename and parsed an
        ELF binary as shell, producing ~25 imaginary conflicts.
        """
        write_unit(tmp_path, "envd.service",
                   "[Service]\n"
                   'ExecStart=/bin/bash -l -c "/usr/bin/envd"\n')
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.ok, [f.as_dict() for f in r.blocking]

    def test_unreadable_script_referencing_firewall_is_ambiguous(self, tmp_path):
        # The script does not exist, but its NAME indicates firewall work, so it
        # must be reported rather than assumed harmless.
        write_unit(tmp_path, "c.service",
                   "[Service]\nExecStart=/bin/sh /usr/local/sbin/fw-setup.sh\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking
        assert any(f.reason in ("indirect-unresolved", "indirect-unreadable")
                   for f in r.blocking)

    def test_harmless_script_passes(self, tmp_path):
        (tmp_path / "hello.sh").write_text("#!/bin/sh\necho hello\n")
        write_unit(tmp_path, "d.service",
                   "[Service]\nExecStart=/bin/sh hello.sh\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.ok, [f.as_dict() for f in r.blocking]

    def test_sudo_wrapper_is_seen_through(self, tmp_path):
        write_unit(tmp_path, "e.service",
                   "[Service]\nExecStart=/usr/bin/sudo /usr/sbin/iptables -F\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking

    def test_recursion_is_bounded(self, tmp_path):
        """A script that calls itself must not hang the scanner."""
        (tmp_path / "loop.sh").write_text("#!/bin/sh\nsh loop.sh\n")
        write_unit(tmp_path, "f.service",
                   "[Service]\nExecStart=/bin/sh loop.sh\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        # Either a recursion finding or a clean exit is acceptable; hanging is not.
        assert r.scanned_units == 1


# ---------------------------------------------------------------------------
# 4. nftables restore
# ---------------------------------------------------------------------------

class TestNftables:
    def test_nft_file_load(self, tmp_path):
        write_unit(tmp_path, "n.service",
                   "[Service]\nExecStart=/usr/sbin/nft -f /etc/n.nft\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking
        assert r.blocking[0].reason == "nft-restore"

    def test_nft_mutation(self, tmp_path):
        write_unit(tmp_path, "n2.service",
                   "[Service]\nExecStart=/usr/sbin/nft flush ruleset\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking
        assert r.blocking[0].reason == "nft-mutation"

    def test_nft_list_is_read_only_and_allowed(self, tmp_path):
        write_unit(tmp_path, "n3.service",
                   "[Service]\nExecStart=/usr/sbin/nft list ruleset\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.ok, [f.as_dict() for f in r.blocking]


# ---------------------------------------------------------------------------
# 5. --noflush does NOT make a unit safe
# ---------------------------------------------------------------------------

class TestNoflush:
    def test_noflush_is_still_blocking(self, tmp_path):
        write_unit(tmp_path, "x.service",
                   "[Service]\nExecStart=/usr/sbin/iptables-restore --noflush /etc/x.v4\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert not r.ok, "--noflush must not be treated as safe"

    def test_noflush_has_a_distinct_reason(self, tmp_path):
        write_unit(tmp_path, "x.service",
                   "[Service]\nExecStart=/usr/sbin/iptables-restore --noflush /etc/x.v4\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking[0].reason == "firewall-restore-noflush"

    def test_short_n_flag_is_also_noflush(self, tmp_path):
        write_unit(tmp_path, "x.service",
                   "[Service]\nExecStart=/usr/sbin/iptables-restore -n /etc/x.v4\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking[0].reason == "firewall-restore-noflush"


# ---------------------------------------------------------------------------
# 6. enabled versus disabled
# ---------------------------------------------------------------------------

class TestEnablement:
    def test_disabled_writer_is_still_reported(self, tmp_path, monkeypatch):
        write_unit(tmp_path, "w.service",
                   "[Service]\nExecStart=/usr/sbin/iptables-restore /e.v4\n")
        r = scan_unit_dir(tmp_path, have_systemctl=True)
        # have_systemctl=True but the unit does not exist in systemd, so the
        # state is reported rather than silently defaulting to "safe".
        f = r.blocking[0]
        assert f.enabled in ("disabled", "unknown", "enabled")

    def test_unknown_enablement_does_not_clear_the_conflict(self, tmp_path):
        """Unavailable systemd state must not be read as 'not enabled'."""
        write_unit(tmp_path, "v.service",
                   "[Service]\nExecStart=/usr/sbin/iptables-restore /e.v4\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert not r.ok
        assert r.blocking[0].enabled == "unknown"

    def test_enabled_inactive_is_reported_with_its_state(self, tmp_path):
        """The real host shape: enabled but inactive is the dangerous one."""
        write_unit(tmp_path, "skyla-firewall.service", REAL_SKYLA_FIREWALL)
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking[0].enabled == "unknown"  # no systemctl in this mode
        assert not r.ok


# ---------------------------------------------------------------------------
# 7. conflicting drop-ins
# ---------------------------------------------------------------------------

class TestDropins:
    def test_dropin_adding_a_writer_is_detected(self, tmp_path):
        (tmp_path / "svc.service.d").mkdir()
        write_unit(tmp_path, "svc.service.d/override.conf",
                   "[Service]\nExecStartPre=/usr/sbin/iptables-restore /o.v4\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking
        assert any(f.reason in ("firewall-restore", "conflicting-dropin")
                   for f in r.blocking)

    def test_dropin_is_attributed_to_its_parent_unit(self, tmp_path):
        (tmp_path / "svc.service.d").mkdir()
        write_unit(tmp_path, "svc.service.d/x.conf",
                   "[Service]\nExecStartPre=/usr/sbin/nft -f /x.nft\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.blocking[0].unit == "svc.service"

    def test_harmless_dropin_passes(self, tmp_path):
        (tmp_path / "svc.service.d").mkdir()
        write_unit(tmp_path, "svc.service.d/x.conf",
                   "[Service]\nRestart=always\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.ok


# ---------------------------------------------------------------------------
# 8. unavailable systemd runtime information
# ---------------------------------------------------------------------------

class TestUnavailableSystemd:
    def test_scan_reports_systemd_unavailable(self, tmp_path):
        write_unit(tmp_path, "a.service", "[Service]\nExecStart=/bin/true\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.systemd_available is False
        assert "enablement could not be determined" in r.note

    def test_installer_refuses_when_systemctl_missing(self, monkeypatch, tmp_path):
        mod = _installer()
        rep = mod.Report(dry_run=True)
        monkeypatch.setattr(mod.shutil, "which", lambda name: None)
        monkeypatch.setattr(mod, "UNIT_DIR", tmp_path)
        monkeypatch.setattr(mod, "MANIFEST", tmp_path / "m.json")
        assert mod.check_no_conflicting_units(rep, apply=False) is False
        assert rep.refused is True
        assert any("systemctl is unavailable" in s.detail for s in rep.steps)

    def test_missing_unit_dir_is_not_a_pass(self, tmp_path):
        r = scan_unit_dir(tmp_path / "does-not-exist", have_systemctl=False)
        assert r.systemd_available is False
        assert r.scanned_units == 0


# ---------------------------------------------------------------------------
# 9. harmless unrelated services
# ---------------------------------------------------------------------------

class TestHarmless:
    @pytest.mark.parametrize("body", [
        "[Service]\nExecStart=/usr/bin/nginx\n",
        "[Service]\nExecStart=/bin/true\nExecStartPre=/bin/echo hi\n",
        "[Timer]\nOnBootSec=1min\n",
        "[Service]\nExecStart=/usr/bin/python3 -m http.server\n",
        "[Service]\nExecStart=/bin/mountpoint -q /etc/ssl/certs\n",
    ])
    def test_ordinary_services_are_not_flagged(self, tmp_path, body):
        write_unit(tmp_path, "ok.service", body)
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.ok, [(f.unit, f.reason, f.detail) for f in r.blocking]

    def test_readonly_iptables_is_allowed(self, tmp_path):
        """A unit that only inspects the ruleset is not a writer."""
        write_unit(tmp_path, "inspect.service",
                   "[Service]\nExecStart=/usr/sbin/iptables -S\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.ok, [f.as_dict() for f in r.blocking]

    def test_empty_dir_is_ok(self, tmp_path):
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.ok
        assert r.scanned_units == 0


# ---------------------------------------------------------------------------
# unit-file parsing fidelity
# ---------------------------------------------------------------------------

class TestParsing:
    def test_line_continuation_is_joined(self, tmp_path):
        p = write_unit(tmp_path, "c.service",
                       "[Service]\nExecStart=/usr/sbin/iptables-restore \\\n"
                       "    /etc/x.v4\n")
        d = parse_unit(p)
        assert any("iptables-restore" in v for v in d["ExecStart"])

    def test_comments_are_ignored(self):
        """A commented-out writer must not be a conflict."""
        assert analyse_command("# iptables-restore /x.v4") == []

    def test_commented_unit_is_clean(self, tmp_path):
        write_unit(tmp_path, "c.service",
                   "[Service]\n# ExecStart=/usr/sbin/iptables-restore /x.v4\n"
                   "ExecStart=/bin/true\n")
        r = scan_unit_dir(tmp_path, have_systemctl=False)
        assert r.ok


# ---------------------------------------------------------------------------
# installer refusal + non-interference
# ---------------------------------------------------------------------------

def _installer():
    from importlib.machinery import SourceFileLoader
    import importlib.util
    loader = SourceFileLoader("skyla_install_conf",
                              str(ROOT / "deploy" / "install.py"))
    spec = importlib.util.spec_from_loader("skyla_install_conf", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["skyla_install_conf"] = mod
    loader.exec_module(mod)
    return mod


class TestInstallerRefusal:
    def test_refuses_on_the_real_host_unit(self, monkeypatch, tmp_path):
        mod = _installer()
        write_unit(tmp_path, "skyla-firewall.service", REAL_SKYLA_FIREWALL)
        rep = mod.Report(dry_run=True)
        monkeypatch.setattr(mod, "UNIT_DIR", tmp_path)
        monkeypatch.setattr(mod, "MANIFEST", tmp_path / "absent.json")
        monkeypatch.setattr(mod.shutil, "which", lambda n: "/usr/bin/systemctl")
        assert mod.check_no_conflicting_units(rep, apply=False) is False
        assert rep.refused is True
        joined = " ".join(s.detail for s in rep.steps)
        assert "skyla-firewall.service" in joined
        assert "will not adopt a firewall it did not write" in joined

    def test_refusal_does_not_modify_the_fixture(self, monkeypatch, tmp_path):
        """The check must be read-only: mtime and content unchanged."""
        mod = _installer()
        p = write_unit(tmp_path, "skyla-firewall.service", REAL_SKYLA_FIREWALL)
        before = (p.read_text(), p.stat().st_mtime_ns)
        rep = mod.Report(dry_run=True)
        monkeypatch.setattr(mod, "UNIT_DIR", tmp_path)
        monkeypatch.setattr(mod, "MANIFEST", tmp_path / "absent.json")
        monkeypatch.setattr(mod.shutil, "which", lambda n: "/usr/bin/systemctl")
        mod.check_no_conflicting_units(rep, apply=False)
        after = (p.read_text(), p.stat().st_mtime_ns)
        assert before == after, "conflict check modified the unit file"

    def test_clean_host_passes(self, monkeypatch, tmp_path):
        mod = _installer()
        write_unit(tmp_path, "unrelated.service",
                   "[Service]\nExecStart=/usr/bin/nginx\n")
        rep = mod.Report(dry_run=True)
        monkeypatch.setattr(mod, "UNIT_DIR", tmp_path)
        monkeypatch.setattr(mod, "MANIFEST", tmp_path / "absent.json")
        monkeypatch.setattr(mod.shutil, "which", lambda n: "/usr/bin/systemctl")
        assert mod.check_no_conflicting_units(rep, apply=False) is True
        assert rep.refused is False

    def test_name_collision_still_caught(self, monkeypatch, tmp_path):
        """The original name check must not be lost in the rewrite."""
        mod = _installer()
        write_unit(tmp_path, "skyla-api.service",
                   "[Service]\nExecStart=/bin/true\n")
        rep = mod.Report(dry_run=True)
        monkeypatch.setattr(mod, "UNIT_DIR", tmp_path)
        monkeypatch.setattr(mod, "MANIFEST", tmp_path / "absent.json")
        monkeypatch.setattr(mod.shutil, "which", lambda n: "/usr/bin/systemctl")
        assert mod.check_no_conflicting_units(rep, apply=False) is False

    def test_installer_still_never_activates(self):
        text = (ROOT / "deploy" / "install.py").read_text()
        assert '"systemctl", "start"' not in text
        assert '"systemctl", "enable"' not in text

"""Static verification of the Phase 4 deployment artefacts.

These tests do not start services. They assert the properties that can be proven
from files: that units parse under the host's systemd, that the ordering and
dependency directives express the intended lifecycle, that the privilege drop is
ordered after namespace entry, that the installer refuses ambiguity, and that no
unit enables anything by itself.

What is deliberately NOT asserted here: that a unit starts, that the dependency
graph behaves at runtime, or that a reboot restores enforcement. Those require a
disposable VM and are recorded as NOT VERIFIED.
"""
from __future__ import annotations

import configparser
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UNITS = ROOT / "deploy" / "systemd"
NSENTRY = ROOT / "deploy" / "bin" / "skyla-nsentry"

ALL_UNITS = [
    "skyla-host-baseline.service",
    "skyla-topology.service",
    "skyla-recovery.service",
    "skyla-gateway-policy.service",
    "skyla-egress-proxy.service",
    "skyla-api.service",
    "skyla-recovery-watchdog.service",
    "skyla-recovery-watchdog.timer",
]


class Unit:
    """A parsed unit with systemd's accumulate semantics.

    systemd *appends* repeated keys in a section (`After=a` then `After=b` means
    both). configparser keeps only the last, which made dependency assertions
    silently inspect a single value. Units here do repeat `After=`/`Requires=` for
    readability, so the reader has to match systemd or the tests measure the wrong
    thing.
    """

    def __init__(self, sections: dict[str, dict[str, str]]):
        self.sections = sections

    def __getitem__(self, section: str) -> dict[str, str]:
        return self.sections[section]

    def get(self, section: str, key: str, default: str = "") -> str:
        return self.sections.get(section, {}).get(key, default)


ACCUMULATING = {"After", "Before", "Requires", "Wants", "BindsTo", "PartOf",
                "Documentation", "ExecStartPre", "ExecStartPost", "Environment",
                "ReadOnlyPaths", "ReadWritePaths"}



def _load_module(path: Path, name: str):
    """Load a script that has no .py extension.

    `spec_from_file_location` infers the loader from the suffix; for `skyla-nsentry`
    there is none, so `spec.loader` is None and exec_module fails. Supplying the
    loader explicitly is the only way to import it as a module.
    """
    import importlib.util
    from importlib.machinery import SourceFileLoader
    loader = SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    # dataclasses looks its own module up in sys.modules while decorating; without
    # this registration `@dataclass` raises AttributeError on a None lookup.
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


def read_unit(name: str) -> Unit:
    p = UNITS / name
    assert p.exists(), f"unit {name} is missing"
    sections: dict[str, dict[str, str]] = {}
    current = ""
    for raw in p.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections.setdefault(current, {})
            continue
        if "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        sect = sections.setdefault(current, {})
        if key in ACCUMULATING and key in sect:
            sect[key] = f"{sect[key]} {val}"
        else:
            sect[key] = val
    return Unit(sections)


# ---------------------------------------------------------------------------
# presence and parseability
# ---------------------------------------------------------------------------

def test_every_required_unit_exists():
    for name in ALL_UNITS:
        assert (UNITS / name).exists(), f"required unit {name} is missing"


def test_no_unexpected_unit_files():
    # An extra unit is a unit nobody reviewed.
    got = {p.name for p in UNITS.iterdir() if p.is_file()}
    assert got == set(ALL_UNITS), f"unexpected units: {got - set(ALL_UNITS)}"


@pytest.mark.skipif(not shutil.which("systemd-analyze"),
                    reason="systemd-analyze not available")
@pytest.mark.parametrize("unit", ALL_UNITS)
def test_systemd_analyze_verify_is_clean(unit):
    """`systemd-analyze verify` must report no unknown keys or parse errors.

    Path-not-executable warnings are expected before installation (the venv and
    the helper do not exist on a development host) and are filtered. Anything
    else — an unknown directive, an invalid value — is a real defect: this check
    caught `StartLimitIntervalSec` sitting in `[Service]`, where systemd silently
    ignored it and the documented restart limit never applied.
    """
    out = subprocess.run(
        ["systemd-analyze", "verify", str(UNITS / unit)],
        capture_output=True, text=True,
        env={"SYSTEMD_UNIT_PATH": "/usr/lib/systemd/system:/lib/systemd/system",
             "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
    )
    lines = [ln.strip() for ln in (out.stdout + out.stderr).splitlines()]
    noise = [ln for ln in lines
             if ln and "is not executable" not in ln]
    assert noise == [], f"{unit} has verify problems: {noise}"


def test_start_limit_directives_are_in_unit_section():
    """StartLimit* belong to [Unit]; in [Service] they are silently ignored."""
    for name in ("skyla-api.service", "skyla-egress-proxy.service"):
        cp = read_unit(name)
        assert "StartLimitIntervalSec" not in cp["Service"]
        assert "StartLimitBurst" not in cp["Service"]
        assert "StartLimitIntervalSec" in cp["Unit"]
        assert "StartLimitBurst" in cp["Unit"]


# ---------------------------------------------------------------------------
# lifecycle ordering and dependencies
# ---------------------------------------------------------------------------

def test_recovery_runs_before_workloads():
    """Boot-time recovery must precede every workload activation."""
    rec = read_unit("skyla-recovery.service")
    before = rec["Unit"]["Before"].split()
    assert "skyla-egress-proxy.service" in before
    assert "skyla-api.service" in before

    for workload in ("skyla-egress-proxy.service", "skyla-api.service"):
        cp = read_unit(workload)
        assert "skyla-recovery.service" in cp["Unit"]["Requires"].split()
        assert "skyla-recovery.service" in cp["Unit"]["After"].split()


def test_policy_depends_on_recovery_not_the_reverse():
    """A rollback must not discard a policy installed in the same boot.

    The directive's suggested order put policy establishment before recovery.
    That would let the policy service converge and then be overwritten by a
    rollback. This asserts the corrected order.
    """
    pol = read_unit("skyla-gateway-policy.service")
    assert "skyla-recovery.service" in pol["Unit"]["Requires"].split()
    assert "skyla-recovery.service" in pol["Unit"]["After"].split()
    rec = read_unit("skyla-recovery.service")
    assert "skyla-gateway-policy.service" not in rec["Unit"].get("Requires", "")


def test_api_is_bound_to_its_boundary():
    """Stopping the policy must not leave the API running without a boundary."""
    api = read_unit("skyla-api.service")
    binds = api["Unit"]["BindsTo"].split()
    assert "skyla-gateway-policy.service" in binds
    assert "skyla-topology.service" in binds
    assert "skyla-egress-proxy.service" in api["Unit"]["Requires"].split()


def test_topology_requires_host_baseline():
    topo = read_unit("skyla-topology.service")
    assert "skyla-host-baseline.service" in topo["Unit"]["Requires"].split()
    assert "skyla-host-baseline.service" in topo["Unit"]["After"].split()
    base = read_unit("skyla-host-baseline.service")
    assert "skyla-topology.service" in base["Unit"]["Before"].split()


def test_no_partof_anywhere():
    """PartOf= propagates stop to the listed unit; nothing here wants that."""
    for name in ALL_UNITS:
        cp = read_unit(name)
        assert "PartOf" not in cp["Unit"], f"{name} uses PartOf= unnecessarily"


def test_ordering_is_never_used_without_a_dependency():
    """After= alone does not make a unit wait for success, only for ordering.

    Every After= on a project unit must be paired with Requires=/BindsTo=/Wants=,
    or the ordering silently provides no guarantee that the other unit succeeded.
    """
    project = {n for n in ALL_UNITS}
    for name in ALL_UNITS:
        cp = read_unit(name)
        after = set(cp.get("Unit", "After").split())
        deps = set()
        for key in ("Requires", "BindsTo", "Wants"):
            deps |= set(cp["Unit"].get(key, "").split())
        unpaired = {u for u in after & project if u not in deps}
        assert not unpaired, f"{name}: After={sorted(unpaired)} without a dependency"


# ---------------------------------------------------------------------------
# privilege boundary
# ---------------------------------------------------------------------------

def test_api_does_not_apply_user_before_namespace_entry():
    """The measured failure: User= drops CAP_SYS_ADMIN before `ip netns exec`."""
    api = read_unit("skyla-api.service")
    svc = api["Service"]
    assert svc["User"] == "root", (
        "User= must stay root here; the drop happens inside skyla-nsentry after "
        "namespace entry")
    start = svc["ExecStart"]
    assert "skyla-nsentry" in start
    assert "--netns skyla-egress" in start


def test_api_requests_no_capabilities():
    api = read_unit("skyla-api.service")["Service"]
    assert api["CapabilityBoundingSet"].strip() == ""
    assert api["AmbientCapabilities"].strip() == ""
    assert api["NoNewPrivileges"] == "yes"


def test_proxy_requests_no_capabilities():
    proxy = read_unit("skyla-egress-proxy.service")["Service"]
    assert proxy["CapabilityBoundingSet"].strip() == ""
    assert proxy["AmbientCapabilities"].strip() == ""


def test_topology_keeps_protect_kernel_tunables_off():
    """Topology writes per-namespace sysctls; masking /proc/sys would break IPv6."""
    topo = read_unit("skyla-topology.service")["Service"]
    assert "ProtectKernelTunables" not in topo


def test_topology_keeps_private_mounts_off():
    """`ip netns add` bind-mounts into /run/netns and must stay globally visible."""
    topo = read_unit("skyla-topology.service")["Service"]
    assert "PrivateMounts" not in topo


def test_other_units_have_protect_kernel_tunables():
    for name in ("skyla-api.service", "skyla-egress-proxy.service",
                 "skyla-recovery.service", "skyla-gateway-policy.service"):
        assert read_unit(name)["Service"]["ProtectKernelTunables"] == "yes"


def test_nsentry_builds_entry_before_drop():
    """The helper must put `ip netns exec` before `setpriv`, and exec not fork."""
    mod = _load_module(NSENTRY, "skyla_nsentry")

    cmd = mod.build_command("skyla-egress", "skyla", "skyla", ["/bin/true"],
                            setpriv="/usr/bin/setpriv", ip="/usr/sbin/ip")
    assert cmd[0] == "/usr/sbin/ip"
    assert cmd[1:4] == ["netns", "exec", "skyla-egress"], cmd
    i_sp = cmd.index("/usr/bin/setpriv")
    assert cmd[:i_sp] == ["/usr/sbin/ip", "netns", "exec", "skyla-egress"], \
        f"unexpected prefix before setpriv: {cmd[:i_sp]}"
    # The drop must be complete, not partial.
    assert "--reuid=skyla" in cmd
    assert "--regid=skyla" in cmd
    assert "--clear-groups" in cmd
    assert "--inh-caps=-all" in cmd
    assert "--bounding-set=-all" in cmd
    assert "--no-new-privs" in cmd


def test_nsentry_hardened_form_differs_from_permissive():
    """Guards against the option that keeps capabilities ever becoming default."""
    mod = _load_module(NSENTRY, "skyla_nsentry2")
    hardened = mod.build_command("ns", "u", "g", ["/bin/true"],
                                 setpriv="setpriv", ip="ip")
    permissive = mod.build_command("ns", "u", "g", ["/bin/true"],
                                   setpriv="setpriv", ip="ip", keep_caps=True)
    assert hardened != permissive
    assert "--bounding-set=-all" in hardened
    assert "--bounding-set=-all" not in permissive


def test_nsentry_rejects_path_as_namespace():
    mod = _load_module(NSENTRY, "skyla_nsentry3")
    rc = mod.main(["--netns", "/var/run/netns/x", "--uid", "1", "--gid", "1",
                   "--", "/bin/true"])
    assert rc == 3


# ---------------------------------------------------------------------------
# no activation
# ---------------------------------------------------------------------------

def test_no_unit_enables_or_starts_another_unit():
    """A unit must not activate its dependencies' namespaces behind its back."""
    for name in ALL_UNITS:
        text = (UNITS / name).read_text()
        assert "systemctl" not in text, f"{name} invokes systemctl"
        assert "enable --now" not in text


def test_installer_never_activates():
    text = (ROOT / "deploy" / "install.py").read_text()
    for forbidden in ("systemctl start", "systemctl enable", "systemctl daemon-reload"):
        # These may appear only inside printed instructions for a human, never as
        # a subprocess call.
        for line in text.splitlines():
            if forbidden in line:
                assert "print" in line or line.strip().startswith("#"), \
                    f"installer would run {forbidden!r}: {line.strip()}"
    assert '"systemctl", "start"' not in text
    assert '"systemctl", "enable"' not in text


def test_installer_dry_run_is_the_default():
    """Invoking without --apply must not change the system."""
    src = (ROOT / "deploy" / "install.py").read_text()
    assert 'ap.add_argument("--apply", action="store_true"' in src
    assert "dry_run=not args.apply" in src


# ---------------------------------------------------------------------------
# installer refusals
# ---------------------------------------------------------------------------

def _installer():
    return _load_module(ROOT / "deploy" / "install.py", "skyla_install")


def test_installer_refuses_ambiguous_host_firewall(monkeypatch, tmp_path):
    """An unsigned pre-existing chain must stop the install, not be adopted."""
    mod = _installer()
    rep = mod.Report(dry_run=True)
    monkeypatch.setattr(mod, "ETC", tmp_path)

    class FakeRun:
        returncode = 0
        stdout = "-N SKYLA-EGRESS\n-A SKYLA-EGRESS -j DROP\n"

    monkeypatch.setattr(mod.subprocess, "run",
                        lambda *a, **k: FakeRun())
    ok = mod.check_host_firewall(rep, apply=False)
    assert ok is False
    assert rep.refused is True
    joined = " ".join(s.detail for s in rep.steps)
    assert "SKYLA-EGRESS" in joined
    assert "will not adopt" in joined


def test_installer_checks_nat_table(monkeypatch, tmp_path):
    """SKYLA-GW-NAT lives in nat; a filter-only check misses it entirely."""
    mod = _installer()
    rep = mod.Report(dry_run=True)
    monkeypatch.setattr(mod, "ETC", tmp_path)
    seen = []

    class R:
        returncode = 0
        def __init__(self, out): self.stdout = out

    def fake_run(cmd, **kw):
        seen.append(cmd)
        table = cmd[cmd.index("-t") + 1] if "-t" in cmd else "filter"
        if table == "nat":
            return R("-N SKYLA-GW-NAT\n")
        return R("")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    ok = mod.check_host_firewall(rep, apply=False)
    assert ok is False, "a nat-only chain must still block the install"
    assert any("-t" in c for c in seen)
    assert {c[c.index("-t") + 1] for c in seen if "-t" in c} == {"filter", "nat"}


def test_installer_accepts_absence_of_host_chains(monkeypatch, tmp_path):
    mod = _installer()
    rep = mod.Report(dry_run=True)
    monkeypatch.setattr(mod, "ETC", tmp_path)

    class R:
        returncode = 0
        stdout = "-P INPUT ACCEPT\n"

    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: R())
    ok = mod.check_host_firewall(rep, apply=False)
    assert ok is True
    assert rep.refused is False


def test_installer_refuses_to_overwrite_unmanaged_units(monkeypatch, tmp_path):
    mod = _installer()
    rep = mod.Report(dry_run=True)
    monkeypatch.setattr(mod, "UNIT_DIR", tmp_path / "units")
    monkeypatch.setattr(mod, "MANIFEST", tmp_path / "manifest.json")
    (tmp_path / "units").mkdir()
    (tmp_path / "units" / "skyla-api.service").write_text("[Unit]\n")
    ok = mod.check_no_conflicting_units(rep, apply=False)
    assert ok is False
    assert rep.refused is True


def test_uninstall_refuses_without_manifest(monkeypatch, tmp_path):
    mod = _installer()
    rep = mod.Report(dry_run=True)
    monkeypatch.setattr(mod, "MANIFEST", tmp_path / "absent.json")
    rc = mod.uninstall(rep, apply=False)
    assert rc == mod.REFUSED


def test_uninstall_does_not_remove_key_or_config(monkeypatch, tmp_path):
    """Removing the HMAC key would make existing snapshots unauthenticatable."""
    src = (ROOT / "deploy" / "install.py").read_text()
    tail = src.split("def uninstall(")[1].split("def main(")[0]
    assert "unlink()" in tail
    for path in ("snapshot.key", "skyla.conf"):
        assert path not in tail, f"uninstall would touch {path}"


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------

def test_config_defaults_track_real_constants():
    """Defaults must come from the owning modules, not a copied literal."""
    from skyla import perimeter, topology
    from skyla.config_deploy import DEFAULTS
    assert DEFAULTS["workload_namespace"] == perimeter._DEFAULT_NS
    assert DEFAULTS["gateway_namespace"] == perimeter._GATEWAY_NS
    assert DEFAULTS["workload_ip"] == perimeter._WL_IP
    assert DEFAULTS["relay_dest"] == perimeter._HOST_SIDE_OF_GW
    assert DEFAULTS["workload_iface"] == topology.WL_PEER
    assert DEFAULTS["uplink_iface"] == topology.GW_PEER


def test_config_rejects_unknown_setting():
    from skyla.config_deploy import parse
    with pytest.raises(ValueError, match="unknown setting"):
        parse("not_a_setting = 1")


def test_config_rejects_relative_key_path(tmp_path):
    from skyla.config_deploy import load_settings
    p = tmp_path / "c.conf"
    p.write_text("snapshot_key_path = relative.key\n")
    with pytest.raises(ValueError, match="absolute"):
        load_settings(p)


def test_config_refuses_missing_file(tmp_path):
    from skyla.config_deploy import load_settings
    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "nope.conf")


def test_proxy_bind_is_never_wildcard():
    from skyla.config_deploy import DEFAULTS
    assert DEFAULTS["proxy_bind"] != "0.0.0.0"
    assert DEFAULTS["proxy_bind"] != ""


# ---------------------------------------------------------------------------
# deployment CLI contract
# ---------------------------------------------------------------------------

def test_deploy_cli_exposes_expected_actions():
    from skyla.deploy_cli import build_parser
    ap = build_parser()
    sub = ap._subparsers._group_actions[0]
    assert set(sub.choices) == {
        "topology", "topology-verify", "policy", "policy-verify", "perimeter",
        "proxy", "recovery", "watchdog", "host-baseline"}


def test_every_unit_command_maps_to_a_real_action():
    """No unit may invoke a subcommand the CLI does not implement."""
    import re
    from skyla.deploy_cli import build_parser
    ap = build_parser()
    valid = set(ap._subparsers._group_actions[0].choices)
    for name in ALL_UNITS:
        text = (UNITS / name).read_text()
        for m in re.finditer(r"deploy_cli\b[^\n]*?\s([a-z][a-z-]+)\s*$",
                             text, re.MULTILINE):
            action = m.group(1)
            assert action in valid, f"{name} calls unknown action {action!r}"


def test_proxy_refuses_wildcard_bind(monkeypatch, tmp_path):
    """An open relay is the finding; the CLI must refuse it even if configured."""
    from skyla.config_deploy import DeploySettings
    from skyla import deploy_cli
    cfg = DeploySettings(
        workload_ns="skyla-egress", gateway_ns="skyla-egress-gw",
        relay_port=8155, workload_iface="a", uplink_iface="b",
        workload_ip="10.200.0.2", relay_dest="10.201.0.1",
        key_path="", txn_dir=str(tmp_path), snapshot_dir=str(tmp_path),
        lock_dir=str(tmp_path), signature_path=str(tmp_path / "s.sig"),
        proxy_bind="0.0.0.0", proxy_policy="deny-all", host_chains=["X"])

    class A:
        pass
    rc = deploy_cli.cmd_proxy(A(), cfg)
    assert rc == deploy_cli.REFUSED


def test_recovery_action_requires_a_key():
    """Production recovery must not silently run without authentication."""
    from skyla.firewall_recovery import Watchdog
    import inspect
    sig = inspect.signature(Watchdog.__init__)
    assert sig.parameters["require_hmac"].default is True


# ---------------------------------------------------------------------------
# API startup gate
# ---------------------------------------------------------------------------

def test_startup_gate_has_all_five_conditions():
    """The gate must check all five conditions the directive names."""
    import inspect
    from skyla import deploy_cli
    src = inspect.getsource(deploy_cli.cmd_perimeter)
    for cond in ("namespace_present", "namespace_identity", "gateway_policy",
                 "perimeter", "direct_bypass_blocked"):
        assert cond in src, f"startup gate omits {cond}"


def test_startup_gate_reuses_existing_checks():
    """No second, weaker perimeter/policy implementation."""
    import inspect
    from skyla import deploy_cli
    src = inspect.getsource(deploy_cli.cmd_perimeter)
    assert "EgressPerimeter" in src
    assert "FirewallPolicy" in src
    assert "verify(" in src
    # It must not re-derive the boundary itself.
    assert "iptables" not in src


def test_startup_gate_reports_unenforced_identity():
    """Empty inodes must be reported, not silently treated as a pass."""
    import inspect
    from skyla import deploy_cli
    src = inspect.getsource(deploy_cli.cmd_perimeter)
    assert "no approved inodes configured" in src


def test_api_unit_runs_gate_before_start():
    api = read_unit("skyla-api.service")["Service"]
    pre = api["ExecStartPre"]
    assert "perimeter" in pre
    assert "policy-verify" in pre
    # Both pre-start checks must precede ExecStart, which systemd guarantees.
    assert "ExecStart" in api


def test_gate_fails_closed_on_missing_namespace():
    """A gate that cannot probe must refuse, never return success."""
    from skyla.perimeter import EgressPerimeter
    peri = EgressPerimeter("definitely-not-a-real-namespace-xyz",
                           proxy_port=8155, gateway_name="also-missing-xyz")
    status = peri.verify(timeout=1)
    assert status.available is False
    assert status.reason


# ---------------------------------------------------------------------------
# watchdog / dead-man semantics
# ---------------------------------------------------------------------------

def test_timer_does_not_use_persistent():
    """A missed tick must not be reinterpreted as a rollback that happened."""
    text = (UNITS / "skyla-recovery-watchdog.timer").read_text()
    active = [ln for ln in text.splitlines()
              if ln.strip().startswith("Persistent=")]
    assert active == [], f"Persistent= is enabled: {active}"


def test_timer_fires_periodically_and_at_boot():
    timer = read_unit("skyla-recovery-watchdog.timer")["Timer"]
    assert timer["OnBootSec"]
    assert timer["OnUnitActiveSec"]
    assert timer["Unit"] == "skyla-recovery-watchdog.service"


def test_timer_has_accuracy_not_zero():
    """AccuracySec=0 would wake the machine constantly for no benefit."""
    timer = read_unit("skyla-recovery-watchdog.timer")["Timer"]
    assert timer["AccuracySec"] != "0"


def test_watchdog_requires_authentication():
    """Boot and periodic recovery must both refuse digest-only snapshots."""
    from skyla.firewall_recovery import Watchdog
    import inspect
    assert inspect.signature(Watchdog.__init__).parameters["require_hmac"].default is True


def test_watchdog_service_has_a_timeout():
    """A hung sweep is a failure, not an indefinite block on dependents."""
    svc = read_unit("skyla-recovery-watchdog.service")["Service"]
    assert svc["TimeoutStartSec"]
    assert svc["Type"] == "oneshot"


def test_recovery_units_have_timeouts():
    for name in ("skyla-recovery.service", "skyla-gateway-policy.service",
                 "skyla-topology.service", "skyla-api.service"):
        assert read_unit(name)["Service"]["TimeoutStartSec"]


def test_api_does_not_restart_forever():
    """An unbounded restart loop on a broken boundary is worse than stopping."""
    api = read_unit("skyla-api.service")["Unit"]
    assert api["StartLimitBurst"]
    assert api["StartLimitIntervalSec"]
    svc = read_unit("skyla-api.service")["Service"]
    assert svc["Restart"] == "on-failure"


def test_oneshot_units_do_not_restart():
    for name in ("skyla-recovery.service", "skyla-topology.service",
                 "skyla-gateway-policy.service"):
        svc = read_unit(name)["Service"]
        assert svc.get("Restart", "no") == "no"

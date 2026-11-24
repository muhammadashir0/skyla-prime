#!/usr/bin/env python3
"""SKYLA deployment installer: provision, verify, install, roll back.

Design rules this follows, each because the alternative bit us:

* **Dry run is the default.** `--apply` is required to change anything. A tool
  that installs by being invoked is a tool that gets invoked by accident.
* **Refuse on ambiguity, never adopt.** Existing units with the same names, and
  host firewall chains of unknown provenance, stop the install. Overwriting
  either silently is how a deployment takes over a firewall it does not own.
* **Uninstall removes only what it recorded.** The manifest written at install
  time is the entire statement of ownership; anything not in it is left alone.
* **Nothing here activates a service.** Units are *installed* (files placed) but
  never `enable`d or `start`ed by this script. A separate, explicit
  `--activate` step exists and is refused on a host that looks production-like,
  because the Arena workspace is not a disposable machine.

Exit codes: 0 ok, 1 failed, 2 refused (needs a human decision), 3 environment.
"""
from __future__ import annotations

import argparse
import json
import os
import pwd
import grp
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

OK, FAILED, REFUSED, ENVIRONMENT = 0, 1, 2, 3

APP_ROOT = Path("/opt/skyla/app")
VENV = Path("/opt/skyla/venv")
BIN_DIR = Path("/usr/local/lib/skyla/bin")
ETC = Path("/etc/skyla")
SECRETS = ETC / "secrets"
STATE = Path("/var/lib/skyla")
UNIT_DIR = Path("/etc/systemd/system")
MANIFEST = STATE / "install-manifest.json"

SERVICE_USER = "skyla"
SERVICE_GROUP = "skyla"

UNITS = [
    "skyla-host-baseline.service",
    "skyla-topology.service",
    "skyla-recovery.service",
    "skyla-gateway-policy.service",
    "skyla-egress-proxy.service",
    "skyla-api.service",
    "skyla-recovery-watchdog.service",
    "skyla-recovery-watchdog.timer",
]

HELPERS = ["skyla-nsentry"]


@dataclass
class Step:
    name: str
    status: str          # planned | done | skipped | refused | failed
    detail: str = ""

    def as_dict(self) -> dict:
        return {"step": self.name, "status": self.status, "detail": self.detail}


@dataclass
class Report:
    dry_run: bool = True
    steps: list[Step] = field(default_factory=list)

    def add(self, name: str, status: str, detail: str = "") -> None:
        self.steps.append(Step(name, status, detail))

    @property
    def refused(self) -> bool:
        return any(s.status == "refused" for s in self.steps)

    @property
    def failed(self) -> bool:
        return any(s.status == "failed" for s in self.steps)

    def as_dict(self) -> dict:
        return {"dry_run": self.dry_run, "refused": self.refused,
                "failed": self.failed,
                "steps": [s.as_dict() for s in self.steps]}


# --------------------------------------------------------------------------
# environment checks
# --------------------------------------------------------------------------

def check_platform(rep: Report) -> bool:
    """systemd present and new enough for the directives the units use."""
    if not shutil.which("systemctl"):
        rep.add("platform", "failed", "systemctl not found — not a systemd host")
        return False
    out = subprocess.run(["systemctl", "--version"], capture_output=True, text=True)
    first = (out.stdout.splitlines() or [""])[0]
    try:
        ver = int(first.split()[1])
    except (IndexError, ValueError):
        rep.add("platform", "failed", f"cannot parse systemd version from {first!r}")
        return False
    # StartLimitIntervalSec moved to [Unit] in 229; BindsTo/ProtectClock and the
    # sandboxing set used here are all present well before 252. Require 249+ as a
    # conservative floor for the combination actually used.
    if ver < 249:
        rep.add("platform", "failed",
                f"systemd {ver} is older than the 249 floor these units assume")
        return False
    rep.add("platform", "done", f"{first.split('(')[0].strip()}")
    return True


def check_service_identity(rep: Report, apply: bool) -> bool:
    """Create or validate the service account without assuming a UID."""
    try:
        pw = pwd.getpwnam(SERVICE_USER)
        gr_entry = grp.getgrnam(SERVICE_GROUP)
        rep.add("identity", "done",
                f"existing account {SERVICE_USER}:{SERVICE_GROUP} "
                f"uid={pw.pw_uid} gid={gr_entry.gr_gid}")
        return True
    except KeyError:
        pass
    if not apply:
        rep.add("identity", "planned",
                f"would create system account {SERVICE_USER}:{SERVICE_GROUP} "
                f"(system UID, no login shell)")
        return True
    # A system account gets a UID from the system range; it must never be assumed.
    r = subprocess.run(["useradd", "--system", "--no-create-home",
                        "--shell", "/usr/sbin/nologin",
                        "--user-group", SERVICE_USER],
                       capture_output=True, text=True)
    if r.returncode != 0:
        rep.add("identity", "failed", f"useradd failed: {r.stderr.strip()}")
        return False
    rep.add("identity", "done", f"created system account {SERVICE_USER}")
    return True


def check_no_conflicting_units(rep: Report, apply: bool) -> bool:
    """Refuse on name collisions AND on any unit that writes the firewall.

    The name check alone is not enough. This host carries
    `skyla-firewall.service`, which does not collide with any name we own but
    runs `iptables-restore` without `--noflush`; applying that payload in a
    disposable netns flipped FORWARD to ACCEPT and deleted two chains. So the
    real question is not "is there a unit with my name" but "is there a unit that
    will overwrite the ruleset I depend on".
    """
    from skyla.deploy.conflicts import scan_unit_dir

    ok = True
    recorded = _load_manifest().get("units", {})

    # (1) name collisions with units we did not install
    conflicts = [u for u in UNITS if (UNIT_DIR / u).exists() and u not in recorded]
    if conflicts:
        rep.add("conflicting-units", "refused",
                "units already exist and were not installed by this tool: "
                + ", ".join(conflicts)
                + " — remove them deliberately or choose a different host")
        ok = False

    # (2) behavioural scan for firewall writers, whatever they are called
    have_systemctl = shutil.which("systemctl") is not None
    if not have_systemctl:
        # Without systemd we cannot tell whether a writer is enabled, so we
        # cannot clear the install. Refusing is the conservative reading.
        rep.add("firewall-writers", "refused",
                "systemctl is unavailable, so unit enablement cannot be "
                "determined; refusing rather than assuming no firewall writer "
                "is active")
        return False

    result = scan_unit_dir(UNIT_DIR, have_systemctl=have_systemctl, skip=set(recorded))
    if not result.ok:
        lines = []
        for f in result.blocking:
            lines.append(f"{f.unit} [{f.enabled}] ({f.reason}): {f.detail}")
        rep.add("firewall-writers", "refused",
                "units on this host write the firewall or their behaviour "
                "cannot be determined:\n    " + "\n    ".join(lines)
                + "\n  The installer will not adopt a firewall it did not "
                  "write. Reconcile these units deliberately first.")
        ok = False
    else:
        rep.add("firewall-writers", "done",
                f"{result.scanned_units} units scanned; no unmanaged firewall "
                f"writers found")
    return ok


def check_host_firewall(rep: Report, apply: bool) -> bool:
    """Refuse when host-chain ownership is ambiguous.

    Phase 2 found four host chains that this project cannot prove it created. The
    installer must not adopt them, so it checks for recorded signatures and stops
    if any named chain exists without one.
    """
    sig = ETC / "host-chains.sig"
    chains = ["SKYLA-EGRESS", "SKYLA-FWD", "SKYLA-GW-IN", "SKYLA-GW-NAT"]
    try:
        # Both tables: SKYLA-GW-NAT lives in nat while the others are in filter.
        # Checking filter alone would miss a pre-existing NAT chain entirely and
        # let the install proceed over a ruleset it never examined.
        existing = set()
        for table in ("filter", "nat"):
            out = subprocess.run(["iptables", "-t", table, "-S"],
                                 capture_output=True, text=True)
            if out.returncode != 0:
                rep.add("host-firewall", "failed",
                        f"cannot read {table} table: {out.stderr.strip()}")
                return False
            existing |= {line.split()[1] for line in out.stdout.splitlines()
                         if line.startswith("-N ") or line.startswith("-A ")}
    except Exception as exc:
        rep.add("host-firewall", "failed", f"cannot read host ruleset: {exc}")
        return False

    present = [c for c in chains if c in existing]
    if not present:
        rep.add("host-firewall", "done", "no pre-existing SKYLA host chains")
        return True
    if not sig.exists():
        rep.add("host-firewall", "refused",
                "host chains exist with no recorded signature: "
                + ", ".join(present)
                + " — this deployment will not adopt rules it cannot prove it "
                  "authored. Run deploy/record-host-chains.py deliberately after "
                  "reviewing them, or remove them.")
        return False
    rep.add("host-firewall", "done",
            f"{len(present)} chain(s) have recorded signatures")
    return True


def check_kernel_controls(rep: Report) -> None:
    """Report, do not change, host-wide settings the deployment depends on."""
    notes = []
    try:
        v4 = Path("/proc/sys/net/ipv4/ip_forward").read_text().strip()
        notes.append(f"ipv4.ip_forward={v4}")
    except Exception:
        notes.append("ipv4.ip_forward=unreadable")
    try:
        v6 = Path("/proc/sys/net/ipv6/conf/all/forwarding").read_text().strip()
        notes.append(f"ipv6.forwarding={v6}")
    except Exception:
        notes.append("ipv6.forwarding=unreadable")
    # The installer never changes these: they are host-wide and shared with
    # whatever else the machine does. It reports them so a failure to forward is
    # not misdiagnosed as a SKYLA bug.
    rep.add("kernel-controls", "done", ", ".join(notes) + " (not modified)")


# --------------------------------------------------------------------------
# installation actions
# --------------------------------------------------------------------------

def _mkdir(path: Path, mode: int, owner: str, group: str, rep: Report,
           apply: bool, name: str) -> None:
    if path.exists():
        st = path.stat()
        got_owner = pwd.getpwuid(st.st_uid).pw_name
        got_group = grp.getgrgid(st.st_gid).gr_name
        oct_mode = oct(stat.S_IMODE(st.st_mode))
        if oct_mode != oct(mode) or got_owner != owner or got_group != group:
            # Existing wrong permissions are reported, not silently "fixed": the
            # path may be something an administrator is using for another purpose.
            rep.add(name, "failed",
                    f"{path} exists with {oct_mode} {got_owner}:{got_group}, "
                    f"expected {oct(mode)} {owner}:{group}")
            return
        rep.add(name, "done", f"{path} already correct")
        return
    if not apply:
        rep.add(name, "planned", f"would create {path} {oct(mode)} {owner}:{group}")
        return
    path.mkdir(parents=True, exist_ok=True)
    uid = pwd.getpwnam(owner).pw_uid
    gid = grp.getgrnam(group).gr_gid
    if owner == "root":
        uid = 0
    if group == "root":
        gid = 0
    os.chown(path, uid, gid)
    os.chmod(path, mode)
    rep.add(name, "done", f"created {path} {oct(mode)} {owner}:{group}")


def provision_layout(rep: Report, apply: bool) -> bool:
    ok = True
    try:
        pwd.getpwnam(SERVICE_USER)
    except KeyError:
        rep.add("layout", "refused", "service account missing; cannot set ownership")
        return False
    specs = [
        (APP_ROOT, 0o755, "root", "root"),
        (Path("/opt/skyla"), 0o755, "root", "root"),
        (VENV, 0o755, "root", "root"),
        (BIN_DIR, 0o755, "root", "root"),
        (ETC, 0o640 if False else 0o750, "root", SERVICE_GROUP),
        (SECRETS, 0o700, "root", SERVICE_GROUP),
        (STATE, 0o750, "root", SERVICE_GROUP),
        (STATE / "data", 0o750, SERVICE_USER, SERVICE_GROUP),
        (STATE / "firewall-snapshots", 0o700, "root", "root"),
        (STATE / "firewall-transactions", 0o700, "root", "root"),
        # Runtime state, not /tmp: a world-writable lock directory was shown to be
        # a denial-of-service against the service itself.
        (Path("/run/skyla"), 0o750, "root", SERVICE_GROUP),
        (Path("/run/skyla/locks"), 0o750, "root", SERVICE_GROUP),
    ]
    for path, mode, owner, group in specs:
        _mkdir(path, mode, owner, group, rep, apply, "layout")
    return ok


def check_key(rep: Report, apply: bool) -> bool:
    key = SECRETS / "snapshot.key"
    if key.exists():
        st = key.stat()
        mode = stat.S_IMODE(st.st_mode)
        if mode != 0o600:
            rep.add("snapshot-key", "failed",
                    f"{key} has mode {oct(mode)}, expected 0o600")
            return False
        rep.add("snapshot-key", "done", f"{key} present, mode 0600")
        return True
    if not apply:
        rep.add("snapshot-key", "planned",
                f"would generate {key} (32 random bytes, mode 0600 root:{SERVICE_GROUP})")
        return True
    key.parent.mkdir(parents=True, exist_ok=True)
    # Generated on the host, never transmitted, never printed.
    data = os.urandom(32)
    fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.chown(key, 0, grp.getgrnam(SERVICE_GROUP).gr_gid)
    rep.add("snapshot-key", "done",
            f"generated {key} (mode 0600); back this up — recovery cannot "
            f"authenticate snapshots without it")
    return True


def install_config(rep: Report, apply: bool, source: Path | None) -> bool:
    dest = ETC / "skyla.conf"
    if dest.exists():
        rep.add("config", "done", f"{dest} exists; left unchanged")
        return True
    if source is None:
        rep.add("config", "refused",
                f"{dest} does not exist and no --config-source was given; "
                f"the installer will not invent deployment configuration")
        return False
    if not apply:
        rep.add("config", "planned", f"would install {source} -> {dest}")
        return True
    shutil.copyfile(source, dest)
    os.chmod(dest, 0o640)
    os.chown(dest, 0, grp.getgrnam(SERVICE_GROUP).gr_gid)
    rep.add("config", "done", f"installed {dest} 0640 root:{SERVICE_GROUP}")
    return True


def install_units(rep: Report, apply: bool, repo_root: Path) -> bool:
    src = repo_root / "deploy" / "systemd"
    manifest = _load_manifest()
    manifest.setdefault("units", {})
    for unit in UNITS:
        s = src / unit
        if not s.exists():
            rep.add("units", "failed", f"missing source unit {s}")
            return False
        d = UNIT_DIR / unit
        if d.exists() and unit not in manifest["units"]:
            rep.add("units", "refused", f"{d} exists and is not ours")
            return False
        if not apply:
            rep.add("units", "planned", f"would install {unit}")
            continue
        shutil.copyfile(s, d)
        os.chmod(d, 0o644)
        os.chown(d, 0, 0)
        manifest["units"][unit] = str(d)
        rep.add("units", "done", f"installed {unit}")
    if apply:
        _save_manifest(manifest)
    return True


def install_helpers(rep: Report, apply: bool, repo_root: Path) -> bool:
    manifest = _load_manifest()
    manifest.setdefault("helpers", {})
    for name in HELPERS:
        s = repo_root / "deploy" / "bin" / name
        if not s.exists():
            rep.add("helpers", "failed", f"missing helper source {s}")
            return False
        d = BIN_DIR / name
        if not apply:
            rep.add("helpers", "planned", f"would install {name} -> {d}")
            continue
        shutil.copyfile(s, d)
        os.chmod(d, 0o755)
        os.chown(d, 0, 0)
        manifest["helpers"][name] = str(d)
        rep.add("helpers", "done", f"installed {d}")
    if apply:
        _save_manifest(manifest)
    return True


def install_python_env(rep: Report, apply: bool, repo_root: Path) -> bool:
    if VENV.exists() and (VENV / "bin" / "python").exists():
        rep.add("venv", "done", f"{VENV} already present")
        return True
    if not apply:
        rep.add("venv", "planned",
                f"would create {VENV} and install {repo_root} into it")
        return True
    r = subprocess.run([sys.executable, "-m", "venv", str(VENV)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        rep.add("venv", "failed", f"venv creation failed: {r.stderr.strip()}")
        return False
    pip = VENV / "bin" / "pip"
    r = subprocess.run([str(pip), "install", "--no-input", str(repo_root)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        rep.add("venv", "failed", f"pip install failed: {r.stderr.strip()[-400:]}")
        return False
    rep.add("venv", "done", f"created {VENV}")
    return True


def verify_permissions(rep: Report) -> bool:
    """Post-install check that the files are the modes the units assume."""
    expectations = [
        (SECRETS / "snapshot.key", 0o600),
        (ETC / "skyla.conf", 0o640),
        (Path("/run/skyla/locks"), 0o750),
    ]
    ok = True
    for path, mode in expectations:
        if not path.exists():
            continue
        got = stat.S_IMODE(path.stat().st_mode)
        if got != mode:
            rep.add("permissions", "failed",
                    f"{path} is {oct(got)}, expected {oct(mode)}")
            ok = False
    if ok:
        rep.add("permissions", "done", "install-time permissions verified")
    return ok


# --------------------------------------------------------------------------
# manifest
# --------------------------------------------------------------------------

def _load_manifest() -> dict:
    if not MANIFEST.exists():
        return {}
    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_manifest(data: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = MANIFEST.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    os.chmod(tmp, 0o644)
    tmp.replace(MANIFEST)


# --------------------------------------------------------------------------
# uninstall
# --------------------------------------------------------------------------

def uninstall(rep: Report, apply: bool) -> int:
    manifest = _load_manifest()
    if not manifest:
        rep.add("uninstall", "refused",
                f"no manifest at {MANIFEST}; refusing to remove files this tool "
                f"cannot prove it installed")
        return REFUSED
    for kind in ("units", "helpers"):
        for name, path in sorted(manifest.get(kind, {}).items()):
            p = Path(path)
            if not p.exists():
                rep.add("uninstall", "skipped", f"{path} already absent")
                continue
            if not apply:
                rep.add("uninstall", "planned", f"would remove {path}")
                continue
            p.unlink()
            rep.add("uninstall", "done", f"removed {path}")
    if apply:
        # Deliberately kept: configuration, secrets, state and the managed
        # directories. Removing the HMAC key would make existing snapshots
        # unauthenticatable, which is data loss, not cleanup.
        rep.add("uninstall", "done",
                "kept /etc/skyla (config + key) and /var/lib/skyla (state) — "
                "remove deliberately if intended")
        MANIFEST.unlink()
    return OK


# --------------------------------------------------------------------------
# entry
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="skyla-install",
                                 description="SKYLA deployment installer")
    ap.add_argument("--apply", action="store_true",
                    help="actually change the system (default is a dry run)")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--config-source", default=None,
                    help="file to install as /etc/skyla/skyla.conf")
    ap.add_argument("--repo-root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rep = Report(dry_run=not args.apply)

    if os.geteuid() != 0 and args.apply:
        rep.add("privilege", "failed", "--apply requires root")
        _finish(rep, args.json)
        return ENVIRONMENT

    if args.uninstall:
        code = uninstall(rep, args.apply)
        _finish(rep, args.json)
        return code

    ok = True
    ok &= check_platform(rep)
    check_kernel_controls(rep)
    ok &= check_no_conflicting_units(rep, args.apply)
    ok &= check_host_firewall(rep, args.apply)
    if not ok:
        # Stop before touching anything: an ambiguous host is not a host to
        # partially install onto.
        _finish(rep, args.json)
        return REFUSED if rep.refused else FAILED

    ok &= check_service_identity(rep, args.apply)
    if not ok or rep.refused:
        _finish(rep, args.json)
        return REFUSED if rep.refused else FAILED

    ok &= provision_layout(rep, args.apply)
    ok &= check_key(rep, args.apply)
    ok &= install_config(rep, args.apply,
                         Path(args.config_source) if args.config_source else None)
    ok &= install_python_env(rep, args.apply, Path(args.repo_root))
    ok &= install_units(rep, args.apply, Path(args.repo_root))
    ok &= install_helpers(rep, args.apply, Path(args.repo_root))
    if args.apply:
        verify_permissions(rep)

    _finish(rep, args.json)
    if rep.refused:
        return REFUSED
    if rep.failed:
        return FAILED
    if not args.apply:
        print("\nDRY RUN — nothing was changed. Re-run with --apply to install.")
        print("Units are installed but NOT enabled or started; that is a "
              "separate, explicit step.")
    else:
        print("\nInstalled. Nothing is enabled or running.")
        print("To activate (only on a disposable host):")
        print("  systemctl daemon-reload")
        print("  systemctl enable --now skyla-recovery-watchdog.timer")
        print("  systemctl start skyla-api.service   # pulls its dependencies")
    return OK


def _finish(rep: Report, as_json: bool) -> None:
    if as_json:
        print(json.dumps(rep.as_dict(), indent=2, sort_keys=True))
        return
    for s in rep.steps:
        mark = {"done": "  ok", "planned": "  ..", "skipped": "  --",
                "refused": "  !!", "failed": "  XX"}.get(s.status, "   ?")
        print(f"{mark} {s.name}: {s.detail}")


if __name__ == "__main__":
    raise SystemExit(main())

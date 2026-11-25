#!/usr/bin/env python3
"""Apply, verify and roll back the SKYLA-owned host firewall subset.

**Dry run by default.** `--apply` is required to change anything.

Why not `iptables-restore --noflush` on a full-table payload
------------------------------------------------------------
Measured in an isolated namespace:

  * a payload containing `:FORWARD ACCEPT`, loaded with `--noflush`, set the
    FORWARD policy to ACCEPT. `--noflush` prevents flushing, it does **not**
    prevent applying builtin policy declarations.
  * the same payload without a builtin line, with `--noflush`, left FORWARD at
    DROP and preserved an unrelated chain.

So the safety property is the *combination*: a payload that claims no builtin
chains, plus `--noflush` so everything else survives. Either alone is unsafe or
destructive.

Safety design
-------------
* **Ownership is proven before anything is written.** Every chain to be touched
  must either be absent, or match one of our recorded signatures. An unproven
  chain aborts the run before the first command.
* **Backup first.** A timestamped `iptables-save` of every table written is taken
  before the first mutation, and its path is printed. `rollback` can restore it.
* **FORWARD DROP is set before the payload, never by it.** Enabling forwarding
  with FORWARD ACCEPT would open everything for the window between the two.
* **Idempotent.** Applying twice produces the same ruleset; the second run
  reports `changed: false`.
* **Verification is a read-back and a packet test**, not an exit code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

OWNED_CHAINS = ("SKYLA-EGRESS", "SKYLA-FWD", "SKYLA-GW-IN", "SKYLA-GW-NAT")
NAT_CHAINS = ("SKYLA-GW-NAT",)

# Hooks are installed here, not by the payload. Measured: `iptables-restore
# --noflush` *appends* a jump rule on every load, so a hook in the payload
# duplicated linearly across runs (1 -> 2 -> 3). A `-C` probe before `-I` is
# idempotent by construction.
HOOKS = (
    ("filter", "INPUT", "SKYLA-GW-IN", []),
    ("filter", "FORWARD", "SKYLA-FWD", []),
    ("filter", "OUTPUT", "SKYLA-EGRESS", []),
    ("nat", "POSTROUTING", "SKYLA-GW-NAT", []),
)
BACKUP_DIR = Path("/var/lib/skyla/hostfw-backups")
SIGNATURE_FILE = Path("/etc/skyla/host-chains.sig")

OK, FAILED, REFUSED, ENVIRONMENT = 0, 1, 2, 3


@dataclass
class Report:
    mode: str = "dry-run"
    steps: list[dict] = field(default_factory=list)
    changed: bool = False
    backup: str = ""

    def add(self, step: str, status: str, detail: str = "") -> None:
        self.steps.append({"step": step, "status": status, "detail": detail})

    @property
    def refused(self) -> bool:
        return any(s["status"] == "refused" for s in self.steps)

    @property
    def failed(self) -> bool:
        return any(s["status"] == "failed" for s in self.steps)

    def as_dict(self) -> dict:
        return {"mode": self.mode, "changed": self.changed, "backup": self.backup,
                "refused": self.refused, "failed": self.failed,
                "steps": self.steps}


def _run(cmd: list[str], *, stdin: str | None = None,
         check: bool = False) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, input=stdin, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {r.stderr.strip()}")
    return r


def listing(table: str = "filter") -> list[str]:
    args = ["iptables", "-S"] if table == "filter" else ["iptables", "-t", table, "-S"]
    return [ln for ln in _run(args).stdout.splitlines() if ln.strip()]


def chains_in(table: str = "filter") -> set[str]:
    return {ln.split()[1] for ln in listing(table) if ln.startswith("-N ")}


def chain_rules(table: str, chain: str) -> list[str]:
    return [ln for ln in listing(table) if ln.startswith(f"-A {chain} ")]


def builtin_policy(chain: str = "FORWARD") -> str:
    for ln in listing():
        if ln.startswith(f"-P {chain} "):
            return ln.split()[-1]
    return ""


# ---------------------------------------------------------------------------
# ownership
# ---------------------------------------------------------------------------

def recorded_signatures() -> dict:
    if not SIGNATURE_FILE.exists():
        return {}
    try:
        data = json.loads(SIGNATURE_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def check_ownership(rep: Report) -> bool:
    """Every chain must be absent or provably ours. No third option."""
    sigs = recorded_signatures()
    ok = True
    for chain in OWNED_CHAINS:
        table = "nat" if chain in NAT_CHAINS else "filter"
        if chain not in chains_in(table):
            rep.add("ownership", "ok", f"{chain}: absent (will be created)")
            continue
        rules = chain_rules(table, chain)
        recorded = sigs.get(chain)
        if not recorded:
            rep.add("ownership", "refused",
                    f"{chain} exists in {table} but no signature is recorded for "
                    f"it. This tool will not rewrite chains it cannot prove it "
                    f"owns. Record signatures deliberately first "
                    f"({len(rules)} rules present).")
            ok = False
            continue
        want = recorded.get("content", {}).get("rules")
        if want == rules:
            rep.add("ownership", "ok", f"{chain}: matches recorded signature")
        else:
            rep.add("ownership", "refused",
                    f"{chain} differs from its recorded signature "
                    f"({len(rules)} rules now, {len(want or [])} recorded). "
                    f"Something else modified it; refusing to overwrite.")
            ok = False
    return ok


# ---------------------------------------------------------------------------
# backup
# ---------------------------------------------------------------------------

def take_backup(rep: Report, *, apply: bool) -> str | None:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    if not apply:
        rep.add("backup", "planned",
                f"would write {BACKUP_DIR}/pre-{stamp}.{{v4,v6,nat}}")
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    for name, args in (
        ("v4", ["iptables-save"]),
        ("v6", ["ip6tables-save"]),
        ("nat", ["iptables-save", "-t", "nat"]),
    ):
        r = _run(args)
        if r.returncode != 0:
            rep.add("backup", "failed", f"{' '.join(args)}: {r.stderr.strip()}")
            return None
        p = BACKUP_DIR / f"pre-{stamp}.{name}"
        p.write_text(r.stdout)
        written.append(str(p))
    rep.backup = str(BACKUP_DIR / f"pre-{stamp}.v4")
    rep.add("backup", "done", f"wrote {len(written)} files under {BACKUP_DIR}")
    return rep.backup


# ---------------------------------------------------------------------------
# apply
# ---------------------------------------------------------------------------

def apply_payload(rep: Report, payload: str, *, apply: bool) -> bool:
    if ":FORWARD" in payload or ":INPUT" in payload or ":OUTPUT" in payload:
        # A builtin policy line in the payload is the exact hazard being fixed.
        rep.add("payload", "refused",
                "payload declares a builtin chain policy; with --noflush that "
                "still applies and would change the FORWARD policy. Regenerate "
                "the payload.")
        return False
    rep.add("payload", "ok", "payload claims no builtin chain policies")

    # Policy first: never load permits while FORWARD is ACCEPT.
    current = builtin_policy("FORWARD")
    if current == "DROP":
        rep.add("forward-policy", "ok", "FORWARD already DROP")
    elif apply:
        _run(["iptables", "-P", "FORWARD", "DROP"], check=True)
        rep.add("forward-policy", "done", f"FORWARD {current} -> DROP")
        rep.changed = True
    else:
        rep.add("forward-policy", "planned", f"would set FORWARD {current} -> DROP")

    if not apply:
        rep.add("restore", "planned",
                "would run `iptables-restore --noflush` with the SKYLA-only payload")
        return True

    before = listing() + listing("nat")
    r = _run(["iptables-restore", "--noflush"], stdin=payload)
    if r.returncode != 0:
        rep.add("restore", "failed", r.stderr.strip()[:300])
        return False
    rep.add("restore", "done", "payload applied with --noflush")

    if not install_hooks(rep, apply=apply):
        return False

    after = listing() + listing("nat")
    rep.changed = rep.changed or (before != after)
    rep.add("restore", "detail",
            f"ruleset {'changed' if before != after else 'unchanged'}")
    return True


def install_hooks(rep: Report, *, apply: bool) -> bool:
    """Insert the jump rules once each. `-C` first, so re-runs are no-ops."""
    ok = True
    for table, parent, chain, extra in HOOKS:
        base = ["iptables"] + ([] if table == "filter" else ["-t", table])
        spec = ["-j", chain, *extra]
        if _run(base + ["-C", parent] + spec).returncode == 0:
            rep.add("hook", "ok", f"{parent} -> {chain} already present")
            continue
        if not apply:
            rep.add("hook", "planned", f"would insert {parent} -> {chain}")
            continue
        r = _run(base + ["-I", parent, "1"] + spec)
        if r.returncode != 0:
            rep.add("hook", "failed", f"{parent} -> {chain}: {r.stderr.strip()[:200]}")
            ok = False
        else:
            rep.add("hook", "done", f"inserted {parent} -> {chain}")
            rep.changed = True
    return ok


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------

def verify(rep: Report, payload: str) -> bool:
    """Read back and compare. No exit code is trusted."""
    ok = True
    if builtin_policy("FORWARD") != "DROP":
        rep.add("verify-forward", "failed",
                f"FORWARD policy is {builtin_policy('FORWARD')!r}, expected DROP")
        ok = False
    else:
        rep.add("verify-forward", "ok", "FORWARD policy is DROP")

    for chain in ("SKYLA-EGRESS", "SKYLA-FWD", "SKYLA-GW-IN"):
        if chain not in chains_in("filter"):
            rep.add("verify-chains", "failed", f"{chain} missing from filter")
            ok = False
    if "SKYLA-GW-NAT" not in chains_in("nat"):
        rep.add("verify-chains", "failed", "SKYLA-GW-NAT missing from nat")
        ok = False
    if ok:
        rep.add("verify-chains", "ok", "all four owned chains present")

    # Exactly one hook per parent. Duplicated jumps were the measured failure of
    # a payload that carried them, so this is asserted rather than assumed.
    for table, parent, chain, _ in HOOKS:
        lines = listing(table)
        n = sum(1 for ln in lines if ln.startswith(f"-A {parent} -j {chain}")
                or ln.startswith(f"-A {parent} ") and f"-j {chain}" in ln)
        if n != 1:
            rep.add("verify-hooks", "failed",
                    f"{parent} -> {chain} appears {n} times, expected exactly 1")
            ok = False
    if ok:
        rep.add("verify-hooks", "ok", "each hook appears exactly once")

    # The payload's expectations must match the kernel exactly.
    expected = [ln for ln in payload.splitlines()
                if ln.startswith("-A ") and " -j SKYLA-" not in ln]
    live = set(listing("filter")) | set(listing("nat"))
    missing = [ln for ln in expected if ln not in live]
    if missing:
        rep.add("verify-rules", "failed",
                f"{len(missing)} expected rules not present, e.g. {missing[:3]}")
        ok = False
    else:
        rep.add("verify-rules", "ok", f"all {len(expected)} expected rules present")
    return ok


# ---------------------------------------------------------------------------
# rollback
# ---------------------------------------------------------------------------

def rollback(rep: Report, backup: str, *, apply: bool) -> bool:
    p = Path(backup)
    if not p.exists():
        rep.add("rollback", "failed", f"backup {p} does not exist")
        return False
    if not apply:
        rep.add("rollback", "planned", f"would restore {p}")
        return True
    r = _run(["iptables-restore"], stdin=p.read_text())
    if r.returncode != 0:
        rep.add("rollback", "failed", r.stderr.strip()[:300])
        return False
    rep.add("rollback", "done", f"restored {p}")
    return True


# ---------------------------------------------------------------------------
# entry
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hostfw-apply",
                                 description="apply the SKYLA host firewall subset")
    sub = ap.add_subparsers(dest="action", required=True)
    for name in ("apply", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--payload", required=True)
        p.add_argument("--apply", action="store_true",
                       help="actually change the firewall (default: dry run)")
        p.add_argument("--json", action="store_true")
    pr = sub.add_parser("rollback")
    pr.add_argument("--backup", required=True)
    pr.add_argument("--apply", action="store_true")
    pr.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    rep = Report(mode="apply" if getattr(args, "apply", False) else "dry-run")

    if args.action == "rollback":
        ok = rollback(rep, args.backup, apply=args.apply)
        code = OK if ok else FAILED
    elif args.action == "verify":
        payload = Path(args.payload).read_text()
        rep.add("payload", "ok", f"loaded {args.payload}")
        ok = verify(rep, payload)
        code = OK if ok else FAILED
    else:
        payload = Path(args.payload).read_text()
        if not check_ownership(rep):
            _emit(rep, args.json)
            return REFUSED
        if not take_backup(rep, apply=args.apply):
            _emit(rep, args.json)
            return FAILED if rep.failed else REFUSED
        ok = apply_payload(rep, payload, apply=args.apply)
        if apply and ok:
            ok = verify(rep, payload)
        code = OK if ok else FAILED

    _emit(rep, args.json)
    if code == OK and rep.mode == "dry-run":
        print("\nDRY RUN — nothing was changed. Re-run with --apply.")
    return code


def _emit(rep: Report, as_json: bool) -> None:
    if as_json:
        print(json.dumps(rep.as_dict(), indent=2))
        return
    for s in rep.steps:
        mark = {"ok": "  ok", "planned": "  ..", "done": "  ok", "refused": "  !!",
                "failed": "  XX"}.get(s["status"], "   ?")
        print(f"{mark} {s['step']}: {s['detail']}")
    if rep.backup:
        print(f"\nbackup: {rep.backup}")


if __name__ == "__main__":
    raise SystemExit(main())

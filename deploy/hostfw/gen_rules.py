#!/usr/bin/env python3
"""Generate the SKYLA-owned portion of the host firewall as a loadable ruleset.

This produces a *candidate* file. It never applies anything.

Design constraints, each measured rather than assumed
-----------------------------------------------------
1. **Only SKYLA-owned user chains are emitted.** The payload contains no `:INPUT`,
   `:FORWARD` or `:OUTPUT` lines. Measured in an isolated namespace:

       payload with `:FORWARD ACCEPT` + --noflush   -> FORWARD became ACCEPT
       payload with no builtin lines  + --noflush   -> FORWARD stayed DROP

   So `--noflush` alone is NOT a fix: it still applies builtin policies. The
   safety comes from the payload not *claiming* them, combined with --noflush so
   unrelated chains and rules survive.

2. **Builtin policy is a separate, explicit step.** FORWARD DROP is set by its own
   command in the apply tool, not smuggled in via a restore payload. If it is
   absent the boundary is not installed, and the tool says so rather than
   assuming a default.

3. **Ownership is declared, not inferred.** Only chains named in OWNED_CHAINS are
   emitted. Anything else on the host is someone else's and is preserved
   untouched by `--noflush`.

4. **The generated file is deterministic.** Rules are emitted in live order, with
   headers stripped, so regenerating from an unchanged kernel yields a
   byte-identical file. That makes it reviewable and diffable in Git.

5. **Hook rules are NOT emitted in the payload.** Measured: `iptables-restore
   --noflush` *appends* `-A FORWARD -j SKYLA-FWD` every time it is loaded, so the
   hook duplicated linearly (1 -> 2 -> 3 copies) and the second run was not
   idempotent. Hooks are installed by apply.py with a `-C` check before `-I`,
   which is idempotent by construction. The payload therefore contains only
   chain definitions and their rules.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

# The four chains this project creates. Nothing else is emitted.
OWNED_CHAINS = ("SKYLA-EGRESS", "SKYLA-FWD", "SKYLA-GW-IN", "SKYLA-GW-NAT")

# Table -> chains emitted into that table.
OWNED = {
    "filter": ("SKYLA-EGRESS", "SKYLA-FWD", "SKYLA-GW-IN"),
    "nat": ("SKYLA-GW-NAT",),
}

# Hooks that reference our chains. Emitted so a fresh boot recreates the linkage;
# they are matched exactly and never invented.
OWNED_HOOKS = {
    "filter": (
        "-A INPUT -j SKYLA-GW-IN",
        "-A FORWARD -j SKYLA-FWD",
        "-A OUTPUT -j SKYLA-EGRESS",
    ),
    "nat": (
        "-A POSTROUTING -j SKYLA-GW-NAT",
    ),
}

HEADER = """\
# SKYLA PRIME host firewall — GENERATED, DO NOT EDIT BY HAND.
# Regenerate with: deploy/hostfw/gen_rules.py
#
# Loaded with:  iptables-restore --noflush <this file>
#
# This payload deliberately declares NO builtin chain policies. Combined with
# --noflush that means unrelated chains, rules and the FORWARD policy are left
# exactly as they were. Adding a `:FORWARD` line here would reintroduce the
# fail-open this file exists to prevent: measured, --noflush still applies
# builtin policy declarations.
#
# FORWARD DROP is established separately by deploy/hostfw/apply.py, before this
# payload is loaded.
"""


def _ipt(args: list[str]) -> str:
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def read_live(table: str, *, ipv6: bool = False) -> list[str]:
    tool = "ip6tables" if ipv6 else "iptables"
    args = [tool, "-S"] if table == "filter" else [tool, "-t", table, "-S"]
    return [ln for ln in _ipt(args).splitlines() if ln.strip()]


def build(ipv6: bool = False) -> dict[str, str]:
    """Return {table: payload text} for the SKYLA-owned subset."""
    out: dict[str, str] = {}
    for table, chains in OWNED.items():
        lines = read_live(table, ipv6=ipv6)
        # Only nat exists for v6 in some hosts; skip silently if the table read
        # succeeded but our chain is absent — absence is a legitimate state
        # (NAT is IPv4-only here).
        present = {ln.split()[1] for ln in lines if ln.startswith("-N ")}
        emit_chains = [c for c in chains if c in present]
        if not emit_chains:
            continue

        body: list[str] = [f"*{table}"]
        for c in emit_chains:
            body.append(f":{c} - [0:0]")
        for c in emit_chains:
            for ln in lines:
                if ln.startswith(f"-A {c} "):
                    body.append(ln)
        # Hooks are deliberately NOT emitted: --noflush appends them, so a second
        # load would duplicate the jump. apply.py installs them idempotently with
        # a -C check. Recorded here as a comment so a reviewer can see what is
        # expected to be wired, and whether the live state already matches.
        live_set = set(lines)
        for hook in OWNED_HOOKS.get(table, ()):
            if hook in live_set:
                body.append(f"# hook (installed by apply.py): {hook}")
            else:
                body.append(f"# WARNING: expected hook not present: {hook}")
        body.append("COMMIT")
        out[table] = "\n".join(body) + "\n"
    return out


def render(ipv6: bool = False) -> str:
    parts = [HEADER]
    built = build(ipv6=ipv6)
    if not built:
        parts.append("# (no SKYLA-owned chains present in this ruleset)\n")
    for table in ("filter", "nat"):
        if table in built:
            parts.append(f"# ---- {table} ----\n")
            parts.append(built[table])
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gen_rules",
                                 description="generate the SKYLA-owned ruleset")
    ap.add_argument("--ipv6", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--check", default="",
                    help="compare against an existing file; exit 1 if it differs")
    args = ap.parse_args(argv)

    try:
        text = render(ipv6=args.ipv6)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3

    if args.check:
        existing = Path(args.check)
        if not existing.exists():
            print(f"error: {existing} does not exist", file=sys.stderr)
            return 3
        old = existing.read_text()
        if old == text:
            print(f"{existing}: unchanged (sha256 {hashlib.sha256(text.encode()).hexdigest()[:16]})")
            return 0
        print(f"{existing}: DIFFERS from live kernel state", file=sys.stderr)
        return 1

    if args.out:
        Path(args.out).write_text(text)
        print(f"wrote {args.out} ({len(text)} bytes, "
              f"sha256 {hashlib.sha256(text.encode()).hexdigest()[:16]})")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

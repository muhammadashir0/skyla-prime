#!/usr/bin/env python3
"""Refuse when a unit other than the one being migrated writes the firewall.

Exit codes are distinguished on purpose:
    0  no other firewall writers
    1  another firewall writer exists
    3  the check could not be performed

The third case must never be reported as the first. An earlier version of the
calling script printed "no other firewall writers" when the detector failed to
import, which is a false pass on the one condition that matters.
"""
from __future__ import annotations

import sys
from pathlib import Path

TARGET = "skyla-firewall.service"


def main() -> int:
    for candidate in ("/opt/skyla/app", str(Path(__file__).resolve().parents[2])):
        if candidate not in sys.path:
            sys.path.insert(0, candidate)
    try:
        from skyla.deploy.conflicts import scan_unit_dir
    except Exception as exc:
        print(f"  !! CANNOT CHECK: conflict detector unavailable ({exc})")
        return 3

    try:
        result = scan_unit_dir(Path("/etc/systemd/system"), have_systemctl=True)
    except Exception as exc:
        print(f"  !! CANNOT CHECK: scan failed ({exc})")
        return 3

    others = [f for f in result.blocking if f.unit != TARGET]
    if others:
        for f in others:
            print(f"  !! another firewall writer: {f.unit} [{f.enabled}] "
                  f"({f.reason}): {f.detail[:100]}")
        return 1
    print("  ok no other firewall writers")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

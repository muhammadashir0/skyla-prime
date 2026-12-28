#!/usr/bin/env python3
"""Record signatures for the pre-existing host firewall chains.

This is the **explicit migration step** for the ambiguous chains left by Phase 2.
It exists because "adopt whatever is there" is unacceptable and "refuse forever"
is unusable: an administrator has to be able to say, deliberately, "these chains
are mine, this is their content, record it".

It is not called by any systemd unit, and the installer never invokes it. Running
it is a decision, not a side effect.

Refuses to run without `--confirm`, and refuses if a signature file already
exists unless `--overwrite` is given — re-recording silently would mean a chain
could drift repeatedly while the deployment kept blessing the new content.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from skyla.deploy.hostchains import HostChainVerifier, record_signatures  # noqa: E402

CHAINS = ["SKYLA-EGRESS", "SKYLA-FWD", "SKYLA-GW-IN", "SKYLA-GW-NAT"]
SIG = Path("/etc/skyla/host-chains.sig")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="record-host-chains")
    ap.add_argument("--signatures", default=str(SIG))
    ap.add_argument("--chains", default=",".join(CHAINS))
    ap.add_argument("--note", default="", help="why these are considered ours")
    ap.add_argument("--confirm", action="store_true",
                    help="required: acknowledges adopting the current contents")
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)

    chains = [c.strip() for c in args.chains.split(",") if c.strip()]
    path = Path(args.signatures)

    if not args.confirm:
        print("refusing: pass --confirm to record the CURRENT contents of these "
              "chains as SKYLA-owned.\nReview them first:\n"
              "  iptables -S | grep -F SKYLA-", file=sys.stderr)
        return 2
    if path.exists() and not args.overwrite:
        print(f"refusing: {path} already exists. Re-recording would bless "
              f"whatever the chains contain now; pass --overwrite if that is "
              f"genuinely intended.", file=sys.stderr)
        return 2

    # Show what is about to be blessed. Silent adoption is the failure mode.
    ver = HostChainVerifier(path, chains=chains)
    snap = ver._capture()
    live = {c.name: c for c in snap.chains}
    print("Chains and current rule counts:")
    for name in chains:
        c = live.get(name)
        print(f"  {name:16} {'absent' if c is None else str(len(c.rules)) + ' rules'}")

    result = record_signatures(path, chains=chains, note=args.note)
    print(json.dumps(result.as_dict(), indent=2))
    print(f"\nRecorded to {path}. This file is read by skyla-host-baseline.service, "
          f"which verifies and never modifies the chains.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

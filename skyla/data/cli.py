"""Command-line surface for the data subsystem.

Five commands. Each one exists because the alternative was a number in a
document that no command produced:

    build       run the pipeline over the frozen snapshot, print the version id
    verify      re-verify a stored version against its own checksums
    report      print the quality report for a version
    models      list checkpoints and their governance states
    holdout     register, list or retire a protected evaluation set

Exit codes are meaningful: 0 success, 1 refusal, 2 bad usage. A refusal prints
why. Nothing here writes to a dataset version; `verify` and `report` are
read-only by construction.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import access, guardian, holdout, pipeline
from . import registry as registry_mod


def _print_json(obj) -> None:
    print(json.dumps(obj, indent=2, sort_keys=True))


def cmd_build(args) -> int:
    result = pipeline.build_dataset(root=args.root, seed=args.seed,
                                    verbose=not args.quiet)
    dv = result["dataset_version"]
    if args.store:
        path = registry_mod.store(dv, root=args.datasets)
        print(f"stored    {path}")
    if args.report:
        pipeline.write_report(result, args.report)
        print(f"report    {args.report}")
    print(f"version   {dv.version}")
    print(f"documents {dv.n_documents}  bytes {dv.n_bytes}")
    print(f"quality   {dv.quality['composite']['score']} "
          f"({dv.quality['composite']['status']})")
    adm = result["admission"]
    print(f"admitted  {adm.admitted}")
    for c in adm.failures():
        print(f"  DENIED {c.name}: {c.detail}")
    return 0 if adm.admitted else 1


def cmd_verify(args) -> int:
    try:
        dv = registry_mod.load(args.path)
    except registry_mod.RegistryError as exc:
        print(f"REFUSED  {exc}", file=sys.stderr)
        return 1
    print(f"ok        {dv.version}")
    print(f"documents {dv.n_documents}")
    print(f"fingerprint {dv.fingerprint}")
    if dv.split:
        print(f"split     {dv.split.split_id} ({dv.split.strategy})")
    return 0


def cmd_report(args) -> int:
    dv = registry_mod.load(args.path)
    _print_json(dv.quality)
    return 0


def cmd_models(args) -> int:
    reg = guardian.repository_registry(args.root)
    rows = []
    for r in reg.all():
        rows.append({"name": r.name, "state": r.state.value,
                     "deployable": r.deployable, "steps": r.steps,
                     "sha256": r.params_sha256[:16]})
    _print_json({"registry_id": reg.registry_id(), "checkpoints": rows})
    return 0


def cmd_holdout(args) -> int:
    reg = holdout.HoldoutRegistry.load(args.path)
    if args.action == "list":
        _print_json(reg.summary())
        return 0
    if args.action == "retire":
        if not args.reason:
            print("error: --reason is required to retire a holdout",
                  file=sys.stderr)
            return 2
        ps = reg.retire(args.name, reason=args.reason)
        print(f"retired   {ps.name} ({ps.holdout_id})")
        return 0
    if args.action == "register":
        print("error: registration requires a document list; use the Python "
              "API (skyla.data.holdout.ProtectedSet) so that the protected "
              "documents are explicit rather than inferred from a glob.",
              file=sys.stderr)
        return 2
    return 2


def build_parser():
    import argparse
    ap = argparse.ArgumentParser(
        prog="python -m skyla.data.cli",
        description="SKYLA data governance: datasets, versions, checkpoints")
    ap.add_argument("--root", default=".")
    ap.add_argument("--datasets", default="datasets")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("build", help="build a governed dataset version")
    p.add_argument("--seed", type=int, default=1337)
    p.add_argument("--store", action="store_true")
    p.add_argument("--report", default="")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("verify", help="verify a stored version")
    p.add_argument("path")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("report", help="print a version's quality report")
    p.add_argument("path")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("models", help="list checkpoint governance states")
    p.set_defaults(func=cmd_models)

    p = sub.add_parser("holdout", help="inspect or retire protected sets")
    p.add_argument("action", choices=["list", "register", "retire"])
    p.add_argument("--name", default="")
    p.add_argument("--reason", default="")
    p.add_argument("--path", default=None)
    p.set_defaults(func=cmd_holdout)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

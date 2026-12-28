"""Verify M18 artefacts: checkpoint round-trip, result-manifest consistency, corpus fingerprint.

This exists so that a published claim can be checked rather than believed. Every M18
number is traceable to a stored file, and this tool re-derives the linkage:

  * a checkpoint loads, its stored hash matches its weights, and its metadata matches
    the run manifest that claims it;
  * every run in `results.json` has a checkpoint and a curve on disk;
  * the corpus fingerprint recorded in the baseline manifest matches the live corpus;
  * no result exceeds what its own numbers support.

Exit code 0 = all checks pass. Non-zero = a specific check failed, printed.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(ok), detail))


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify_checkpoint(path: Path) -> None:
    from skyla.native.kernel import NativeKernel
    from skyla.native.train_kernel import load_weights

    if not path.exists():
        check(f"checkpoint exists: {path.name}", False, str(path))
        return

    blob = json.loads(path.read_text())
    stored = blob.get("weights_sha256")
    m = load_weights(path)

    check(f"{path.parent.name}: checkpoint loads", m is not None)
    check(f"{path.parent.name}: weights hash recorded", bool(stored),
          (stored[:16] + "...") if stored else "missing")

    # Recompute the hash from the parameters actually in memory and compare. An earlier
    # version of this check hashed a re-serialisation of the header, which always
    # matched because it hashed the recorded value back at itself. That is the
    # fingerprint-string failure mode M15 warned about: a test that cannot fail.
    if stored:
        check(f"{path.parent.name}: weights match their recorded hash",
              m.weights_sha256() == stored,
              f"{m.weights_sha256()[:16]}... vs {stored[:16]}...")

    # The payload must actually be present, not just the header.
    payload = path.with_suffix(".f64")
    check(f"{path.parent.name}: weight payload present", payload.exists(), payload.name)
    if payload.exists():
        check(f"{path.parent.name}: payload size matches n_params",
              payload.stat().st_size == m.n_params * 8,
              f"{payload.stat().st_size} vs {m.n_params * 8}")

    # Round-trip: reload and confirm identical loss on a fixed probe.
    m2 = load_weights(path)
    probe = list(range(1, 130))
    l1 = m.forward(probe[:-1], targets=probe[1:], want_logits=False)
    l2 = m2.forward(probe[:-1], targets=probe[1:], want_logits=False)
    check(f"{path.parent.name}: round-trip identical", abs(l1 - l2) < 1e-12,
          f"{l1:.6f} vs {l2:.6f}")


def verify_results() -> None:
    rp = ROOT / "benchmarks/m18/volume/results.json"
    if not rp.exists():
        check("results.json exists", False)
        return
    d = json.loads(rp.read_text())
    runs = d.get("runs", [])
    check("results.json non-empty", len(runs) > 0, f"{len(runs)} runs")

    for r in runs:
        lab = r["label"]
        ck = ROOT / "benchmarks/m18/volume" / lab / "final.json"
        cu = ROOT / "benchmarks/m18/volume" / lab / "curve.jsonl"
        check(f"{lab}: checkpoint present", ck.exists())
        check(f"{lab}: curve present", cu.exists())
        # Internal consistency of the reported numbers.
        check(f"{lab}: beats_bigram flag matches numbers",
              r["beats_bigram"] == (r["val_in_dist_bits"] < r["bigram_bits_val_in"]))
        check(f"{lab}: gap sign consistent",
              abs((r["val_in_dist"] - r["train_loss_fixed_sampling"])
                  - r["generalisation_gap"]) < 5e-4)
        check(f"{lab}: epochs consistent with tokens",
              abs(r["epochs"] - r["tokens_trained"] / r["unique_tokens"]) < 0.02,
              f"{r['epochs']:.3f} vs {r['tokens_trained']/r['unique_tokens']:.3f}")

    # No fabricated precision: bits must be derivable from nats.
    import math
    for r in runs:
        check(f"{r['label']}: bits derived from nats",
              abs(r["val_in_dist_bits"] - r["val_in_dist"] / math.log(2)) < 2e-3)


def verify_baseline() -> None:
    bp = ROOT / "docs/m18/M18_BASELINE_MANIFEST.json"
    if not bp.exists():
        check("baseline manifest exists", False)
        return
    d = json.loads(bp.read_text())
    for rel, expected in d.get("artifact_sha256", {}).items():
        p = ROOT / rel
        if not p.exists():
            check(f"baseline artefact present: {rel}", False)
            continue
        check(f"baseline artefact unchanged: {rel}", sha256(p) == expected)

    # The corpus fingerprint is the anchor for every split claim.
    from skyla.native import data as D
    _, fp = D.load_documents()
    check("live corpus fingerprint matches baseline",
          fp == d["corpus_baseline"]["fingerprint"], fp[:16])


def verify_honesty() -> None:
    """Assert the claims the reports make are the claims the files support."""
    d = json.loads((ROOT / "benchmarks/m18/volume/results.json").read_text())
    runs = d["runs"]

    a = [r for r in runs if r["label"].startswith("A-")]
    b = [r for r in runs if r["label"].startswith("B-")]

    if len(a) >= 2 and len(b) >= 2:
        div = max(r["val_in_dist_bits"] for r in b) - min(r["val_in_dist_bits"] for r in b)
        exp = max(r["val_in_dist_bits"] for r in a) - min(r["val_in_dist_bits"] for r in a)
        check("report claim: exposure effect > diversity effect", exp > div,
              f"exposure {exp:.3f} vs diversity {div:.3f}")
        check("report claim: exposure effect is large (>1 bit)", exp > 1.0, f"{exp:.3f}")
        check("report claim: diversity effect is small (<0.2 bits)", div < 0.2, f"{div:.3f}")

    # The report states that almost every run loses to the token bigram, and that the
    # one that beats it does so by a margin small enough to be fragile. Verify both
    # halves - the second especially, because a large win would mean the claim of a
    # marginal result is wrong in the other direction.
    winners = [r for r in runs if r["beats_bigram"]]
    check("report claim: most runs lose to the token bigram",
          len(winners) <= 2, f"{len(winners)} of {len(runs)} runs won")
    for w in winners:
        margin = w["bigram_bits_val_in"] - w["val_in_dist_bits"]
        check(f"report claim: {w['label']} margin is marginal (<0.5 bits)",
              0 < margin < 0.5, f"{margin:+.3f} bits")
    # The reported winner must be the longest-trained run, not an early fluke.
    if winners:
        longest = max(runs, key=lambda r: r["tokens_trained"])
        check("report claim: the winning run is the longest-trained one",
              longest["beats_bigram"],
              f"longest is {longest['label']}, winner(s) {[w['label'] for w in winners]}")

    # Every gap must be small enough that 'not overfitting' is a fair description.
    worst = max(r["generalisation_gap"] for r in runs)
    check("report claim: no run shows severe overfitting", worst < 0.5, f"max gap {worst}")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    which = argv[0] if argv else "all"

    if which in ("all", "checkpoint", "checkpoints"):
        for d in sorted((ROOT / "benchmarks/m18/volume").glob("*/final.json")):
            verify_checkpoint(d)
    if which in ("all", "results"):
        verify_results()
    if which in ("all", "baseline"):
        verify_baseline()
    if which in ("all", "honesty"):
        verify_honesty()

    failed = [c for c in CHECKS if not c[1]]
    for name, ok, detail in CHECKS:
        if not ok:
            print(f"FAIL  {name}  {detail}")
    print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed")
    if failed:
        print(f"{len(failed)} FAILED")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

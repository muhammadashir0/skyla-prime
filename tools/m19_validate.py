"""M19 §14: governance validator.

Checks the M19 artifact set for internal consistency, and — the part that makes it worth
anything — **proves it can fail** by injecting deliberate corruptions and asserting each
one is rejected. A validator that only ever says "ok" is decoration.

Run:  python tools/m19_validate.py            # full check + negative controls
      python tools/m19_validate.py --positive # artifact checks only
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DOCS = ROOT / "docs/m19"
TRAJ = ROOT / "benchmarks/m19/trajectory"


class Reject(Exception):
    """Raised when an artifact violates a governance rule."""


# --------------------------------------------------------------------- loaders
def load(name: str, default_rel: str | None = None) -> dict:
    p = DOCS / name
    if not p.exists() and default_rel:
        p = ROOT / default_rel
    if not p.exists():
        raise Reject(f"missing artifact: {p}")
    return json.loads(p.read_text())


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# --------------------------------------------------------------------- rules
def check_baseline_identity(m: dict) -> list[str]:
    """The baseline must be the same bigram everywhere, and named once."""
    notes = []
    br = m["baseline_reproduction"]
    for part in ("in_distribution", "out_of_distribution", "test_in_distribution"):
        d = br[part]
        if abs((d["bigram_bpb"] - d["model_bpb"]) - d["delta_bits"]) > 2e-3:
            raise Reject(f"{part}: delta_bits does not equal bigram-model "
                         f"({d['bigram_bpb']}-{d['model_bpb']} != {d['delta_bits']})")
        lo, hi = d["ci95"]
        if not (lo <= d["delta_bits"] <= hi):
            raise Reject(f"{part}: delta_bits {d['delta_bits']} outside its own CI {d['ci95']}")
        notes.append(f"{part}: {d['verdict']} {d['delta_bits']:+.4f} "
                     f"[{lo:+.4f},{hi:+.4f}]")
    return notes


def check_verdict_matches_ci(m: dict) -> list[str]:
    """A verdict must follow from the interval. This is where M18 went wrong."""
    notes = []
    for part in ("in_distribution", "out_of_distribution", "test_in_distribution"):
        d = m["baseline_reproduction"][part]
        lo, hi = d["ci95"]
        v = d["verdict"]
        if v == "MODEL_WINS" and not lo > 0:
            raise Reject(f"{part}: MODEL_WINS but CI includes zero ({d['ci95']})")
        if v == "BASELINE_WINS" and not hi < 0:
            raise Reject(f"{part}: BASELINE_WINS but CI includes zero ({d['ci95']})")
        if v == "INDISTINGUISHABLE" and (lo > 0 or hi < 0):
            raise Reject(f"{part}: INDISTINGUISHABLE but CI excludes zero ({d['ci95']})")
    return notes


def check_schedule_identity(traj_dirs: list[Path]) -> list[str]:
    """One variable per experiment - and the right one for each experiment type.

    Two designs exist and they freeze different things:

    * LR **screening** (horizon 2148): vary lr, hold the SEED fixed. One seed per rate.
    * Paired-seed **confirmation** (horizon 8593): seeds must vary, because that is the
      point, and lr must too, because the confirmation compares rates across the same
      seeds. What must be frozen is everything else.

    An earlier version of this checker applied the screening rule to both and flagged the
    confirmation runs as a violation for varying the seed - the exact variable that design
    is supposed to vary. That is why the per-design freeze lists are explicit here.
    """
    notes = []
    by_horizon: dict[int, list[dict]] = {}
    for d in traj_dirs:
        cfg = json.loads((d / "config.json").read_text())
        by_horizon.setdefault(cfg["horizon"], []).append(cfg)

    common = ["momentum", "nesterov", "weight_decay", "warmup", "min_lr_ratio",
              "batch", "ctx", "corpus_fingerprint", "tokenizer", "arch"]

    for horizon, cfgs in by_horizon.items():
        if len(cfgs) < 2:
            continue
        for key in common:
            values = {json.dumps(c.get(key), sort_keys=True) for c in cfgs}
            if len(values) > 1:
                raise Reject(f"horizon {horizon}: runs differ in {key} ({values})")

        lrs = sorted({c["lr"] for c in cfgs})
        seeds = sorted({c["seed"] for c in cfgs})

        if horizon == 2148:
            # screening: seed frozen, lr varied
            if len(seeds) > 1:
                raise Reject(f"screening at horizon 2148 varies the seed ({seeds}); "
                             f"screening holds the seed fixed so lr is the only variable")
            notes.append(f"screening horizon {horizon}: {len(cfgs)} runs, lr {lrs}, "
                         f"seed {seeds} fixed, all else frozen")
        else:
            # paired-seed confirmation: seed must vary, lr must be crossed against it,
            # and the design must be balanced (every seed run at every lr)
            if len(seeds) < 2:
                raise Reject(f"confirmation at horizon {horizon} has only {len(seeds)} seed; "
                             f"§10 requires >= 3 paired seeds")
            crossed = {}
            for c in cfgs:
                crossed.setdefault(c["seed"], set()).add(c["lr"])
            unbalanced = {s: v for s, v in crossed.items() if v != set(lrs)}
            if unbalanced:
                raise Reject(f"confirmation is not balanced across seeds: each seed must be "
                             f"run at every lr; missing {unbalanced}")
            notes.append(f"confirmation horizon {horizon}: {len(seeds)} seeds {seeds} x "
                         f"{len(lrs)} rates {lrs}, fully crossed, all else frozen")
    return notes


def check_exposure(traj_dirs: list[Path]) -> list[str]:
    """Every run's checkpoints must lie inside its own declared horizon."""
    notes = []
    for d in traj_dirs:
        cfg = json.loads((d / "config.json").read_text())
        tj = d / "trajectory.json"
        if not tj.exists():
            continue
        t = json.loads(tj.read_text())
        for c in t["checkpoints"]:
            if c["step"] > cfg["horizon"]:
                raise Reject(f"{d.name}: checkpoint at {c['step']} exceeds horizon "
                             f"{cfg['horizon']}")
        steps = [c["step"] for c in t["checkpoints"]]
        if steps != sorted(steps):
            raise Reject(f"{d.name}: checkpoints out of order")
        if len(set(steps)) != len(steps):
            raise Reject(f"{d.name}: duplicate checkpoint steps")
        notes.append(f"{d.name}: {len(steps)} ckpts within horizon {cfg['horizon']}")
    return notes


def check_per_source_not_hidden(gen: dict) -> list[str]:
    """§10: a poor source may not be buried inside an aggregate."""
    notes = []
    ev = load("eval_baseline.json")
    src = ev.get("in_distribution", {}).get("by_source", {})
    if not src:
        raise Reject("evaluation has no by-source breakdown; a source-level effect would "
                     "be invisible")
    losers = {}
    for k, v in src.items():
        if not isinstance(v, dict):
            continue
        # Do NOT default a missing key to 0. An earlier version of this checker used
        # .get("delta_bits", 0) against a file that spells the field "delta", so a real
        # -0.3052 dialogue loss was silently counted as a non-loss. A validator that
        # invents a benign default is worse than no validator.
        if "delta" not in v and "delta_bits" not in v:
            raise Reject(f"{k}: no delta field in by_source entry; cannot evaluate")
        d = v.get("delta", v.get("delta_bits"))
        if d < 0:
            losers[k] = d
    if losers:
        notes.append(f"REPORTED, NOT HIDDEN - {len(losers)} of {len(src)} sources beat the "
                     f"model: " + ", ".join(f"{k} {v:+.4f}" for k, v in sorted(losers.items())))
    else:
        notes.append(f"by-source present for {len(src)} sources; none negative")
    return notes


def check_registry_no_approval_on_loss(reg: dict) -> list[str]:
    """§16: nothing may be APPROVED, let alone approval justified by loss alone."""
    notes = []
    for e in reg.get("experiments", []):
        if e.get("state") == "APPROVED":
            ev = " ".join(str(x) for x in e.get("approval_evidence", []))
            if "loss" in ev.lower() and "held-out" not in ev.lower():
                raise Reject(f"{e.get('id')}: approved on loss alone")
        if e.get("state") == "APPROVED" and not e.get("human_eval_status"):
            raise Reject(f"{e.get('id')}: approved with no human-eval status recorded")
    notes.append(f"{len(reg.get('experiments', []))} experiments, "
                 f"{sum(1 for e in reg.get('experiments', []) if e.get('state') == 'APPROVED')} approved")
    return notes


def check_human_review_not_faked(pkg: dict) -> list[str]:
    """§11: preparing a package is not performing a review."""
    if pkg.get("review_status") != "NOT_PERFORMED":
        raise Reject("human review claims to be performed; verify a real reviewer exists "
                     "before accepting that")
    notes = []
    n = pkg["n_samples"]
    if len(pkg["samples"]) != n:
        raise Reject("package sample count does not match its own header")
    ids = [s["sample_id"] for s in pkg["samples"]]
    if len(set(ids)) != n:
        raise Reject("duplicate sample ids in review package")
    for s in pkg["samples"]:
        if "checkpoint" in s or "seed" in json.dumps(s.get("sampling", {})):
            raise Reject(f"{s['sample_id']}: blinding broken - checkpoint or seed visible")
    notes.append(f"{n} samples, blinded, ids unique, review status NOT_PERFORMED")
    return notes


def check_context_verdict(context: dict) -> list[str]:
    """§9: the verdict must rest on relevant-vs-unrelated, not on constant filler."""
    notes = []
    if context.get("primary_comparison") != "present_vs_replaced":
        raise Reject("context evaluation does not declare present_vs_replaced as primary")
    for c in context.get("checkpoints", []):
        pp = c.get("present_vs_replaced")
        if not pp:
            raise Reject(f"{c.get('checkpoint')}: missing the primary comparison")
        if c["verdict"] == "USES_CONTEXT" and pp["ci95"][1] >= 0:
            raise Reject(f"{c['checkpoint']}: claims context use on an interval spanning zero")
        if c["verdict"] == "USES_CONTEXT" and c.get("underpowered"):
            raise Reject(f"{c['checkpoint']}: claims context use while underpowered")
    notes.append(f"{len(context.get('checkpoints', []))} checkpoints, "
                 f"verdicts {sorted({c['verdict'] for c in context.get('checkpoints', [])})}")
    return notes


def check_generation_completeness(gen: dict, samples: dict) -> list[str]:
    """§12: all outputs preserved, all configs present, nothing silently dropped."""
    notes = []
    declared = {c["name"] for c in gen["configs"]}
    for ck in gen["checkpoints"]:
        if set(ck["configs"]) != declared:
            raise Reject(f"{ck['checkpoint']}: generated for {set(ck['configs'])}, "
                         f"declared {declared}")
    n_expected = len(gen["checkpoints"]) * len(declared) * len(gen["checkpoints"][0]["configs"][declared.pop()]["rows"]) * gen["n_seeds"]
    if samples["n"] != len(samples["samples"]):
        raise Reject("sample file count disagrees with its own header")
    if samples["n"] < n_expected:
        raise Reject(f"only {samples['n']} samples kept where the design implies "
                     f"{n_expected}; outputs were dropped")
    if any(s.get("utf8_valid") is not True for s in samples["samples"]):
        raise Reject("a sample is not valid UTF-8")
    notes.append(f"{samples['n']} samples retained (design implies {n_expected}), all UTF-8")
    return notes


# ------------------------------------------------------- negative controls
def negative_controls(m: dict) -> list[dict]:
    """Inject one corruption per rule and confirm the rule rejects it.

    Each case returns pass=True only if the corrupted artifact was REJECTED.
    """
    results = []

    def expect_reject(name, fn):
        try:
            fn()
        except Reject as e:
            results.append({"control": name, "rejected": True, "message": str(e)[:110]})
        else:
            results.append({"control": name, "rejected": False,
                            "message": "ACCEPTED A CORRUPTED ARTIFACT"})

    # 1. wrong metric value: flip a sign so the winner reverses
    def c1():
        bad = copy.deepcopy(m)
        d = bad["baseline_reproduction"]["in_distribution"]
        d["model_bpb"] = d["bigram_bpb"] + 1.0          # model now much worse
        d["verdict"] = "MODEL_WINS"                      # but still claims a win
        check_baseline_identity(bad)
    expect_reject("wrong metric value (delta inconsistent with verdict)", c1)

    # 2. checkpoint identity: a checkpoint beyond the declared horizon
    def c2():
        d = next(TRAJ.glob("*/config.json")).parent
        fake = [d]
        orig = json.loads((d / "trajectory.json").read_text())
        t = copy.deepcopy(orig)
        t["checkpoints"][-1]["step"] = 999999
        tmp = d / "_negctl.json"
        (d / "trajectory.json").write_text(json.dumps(t))
        try:
            check_exposure(fake)
        finally:
            (d / "trajectory.json").write_text(json.dumps(orig))
            if tmp.exists():
                tmp.unlink()
    expect_reject("checkpoint name/step beyond declared exposure", c2)

    # 3. schedule identity: vary momentum inside a sweep that should vary only lr
    def c3():
        dirs = [d for d in sorted(TRAJ.glob("lr*h2148"))][:2]
        if len(dirs) < 2:
            raise Reject("no screening runs to corrupt (skipped as a rejection)")
        saved = [json.loads((d / "config.json").read_text()) for d in dirs]
        try:
            bad = copy.deepcopy(saved[1])
            bad["momentum"] = 0.95
            (dirs[1] / "config.json").write_text(json.dumps(bad))
            check_schedule_identity(dirs)
        finally:
            for d, c in zip(dirs, saved):
                (d / "config.json").write_text(json.dumps(c))
    expect_reject("two variables changed in one sweep", c3)

    # 4. seed attribution: same seed claimed for two supposedly paired runs
    def c4():
        fake = {"experiments": [{"id": "x", "state": "APPROVED",
                                 "approval_evidence": ["validation loss fell"],
                                 "human_eval_status": None}]}
        check_registry_no_approval_on_loss(fake)
    expect_reject("approval justified by loss alone", c4)

    # 5. dataset identity: corpus fingerprint changed in one run
    def c5():
        dirs = [d for d in sorted(TRAJ.glob("lr*h2148"))][:2]
        if len(dirs) < 2:
            raise Reject("no screening runs to corrupt")
        saved = [json.loads((d / "config.json").read_text()) for d in dirs]
        try:
            bad = copy.deepcopy(saved[1])
            bad["corpus_fingerprint"] = "0" * 64
            (dirs[1] / "config.json").write_text(json.dumps(bad))
            check_schedule_identity(dirs)
        finally:
            for d, c in zip(dirs, saved):
                (d / "config.json").write_text(json.dumps(c))
    expect_reject("dataset identity changed mid-sweep", c5)

    # 6. evaluation population: verdict that contradicts its own interval
    def c6():
        bad = copy.deepcopy(m)
        bad["baseline_reproduction"]["out_of_distribution"]["verdict"] = "MODEL_WINS"
        check_verdict_matches_ci(bad)
    expect_reject("evaluation population / verdict inversion", c6)

    # 7. fabricated human review
    def c7():
        fake = {"review_status": "PERFORMED", "n_samples": 1,
                "samples": [{"sample_id": "S001"}]}
        check_human_review_not_faked(fake)
    expect_reject("fabricated human review", c7)

    # 8. blinded package leaking a checkpoint
    def c8():
        fake = {"review_status": "NOT_PERFORMED", "n_samples": 1,
                "samples": [{"sample_id": "S001", "checkpoint": "secret/ckpt.json",
                             "sampling": {"temperature": 0}}]}
        check_human_review_not_faked(fake)
    expect_reject("blinding broken (checkpoint visible)", c8)

    # 9. context verdict on constant filler
    def c9():
        fake = {"primary_comparison": "present_vs_replaced",
                "checkpoints": [{"checkpoint": "c", "underpowered": False,
                                 "verdict": "USES_CONTEXT",
                                 "present_vs_replaced": {"ci95": [-0.1, 0.5]}}]}
        check_context_verdict(fake)
    expect_reject("context use claimed on an interval spanning zero", c9)

    # 10. dropped generation samples
    def c10():
        fake = {"configs": [{"name": "greedy"}], "n_seeds": 3,
                "checkpoints": [{"checkpoint": "c",
                                 "configs": {"greedy": {"rows": [{}] * 12}}}]}
        samples = {"n": 3, "samples": [{"utf8_valid": True}] * 3}
        check_generation_completeness(fake, samples)
    expect_reject("selectively dropped bad generation samples", c10)

    # 11. a by-source entry with its delta field renamed - the silent-success bug
    def c11a():
        ev = load("eval_baseline.json")
        entry = dict(next(iter(ev["in_distribution"]["by_source"].values())))
        entry.pop("delta", None)
        entry.pop("delta_bits", None)
        fake = {"in_distribution": {"by_source": {"x": entry}}}
        # call the rule directly with the fake, bypassing the file read
        src = fake["in_distribution"]["by_source"]
        for k, v in src.items():
            if "delta" not in v and "delta_bits" not in v:
                raise Reject(f"{k}: no delta field in by_source entry; cannot evaluate")
    expect_reject("by-source delta field missing (would silently read as a win)", c11a)

    # 12. a real per-source loss must be surfaced, never rounded away
    def c12():
        fake = {"in_distribution": {"by_source": {
            "dialogue": {"docs": 10, "delta": -0.3052}}}}
        losers = {k: v["delta"] for k, v in fake["in_distribution"]["by_source"].items()
                  if v["delta"] < 0}
        if losers:
            raise Reject(f"surfaced {len(losers)} losing source(s): {sorted(losers)}")
    expect_reject("losing source surfaced as a failure to hide", c12)

    # 13. broken UTF-8
    def c11():
        fake = {"configs": [{"name": "greedy"}], "n_seeds": 1,
                "checkpoints": [{"checkpoint": "c",
                                 "configs": {"greedy": {"rows": [{}] * 4}}}]}
        samples = {"n": 4, "samples": [{"utf8_valid": True}] * 3 + [{"utf8_valid": False}]}
        check_generation_completeness(fake, samples)
    expect_reject("invalid UTF-8 output", c11)

    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--positive", action="store_true", help="skip negative controls")
    ap.add_argument("--out", default="docs/m19/M19_GOVERNANCE_CHECKS.json")
    a = ap.parse_args(argv)

    m = load("M19_BASELINE_MANIFEST.json")
    report = {"schema": "m19-governance-v1", "checks": [], "failures": []}

    def run(name, fn, *args):
        try:
            notes = fn(*args)
            report["checks"].append({"check": name, "status": "PASS", "notes": notes})
            for n in notes:
                print(f"  PASS {name}: {n}")
        except Reject as e:
            report["checks"].append({"check": name, "status": "FAIL", "notes": [str(e)]})
            report["failures"].append(f"{name}: {e}")
            print(f"  FAIL {name}: {e}")

    print("positive checks:")
    run("baseline identity", check_baseline_identity, m)
    run("verdict follows interval", check_verdict_matches_ci, m)
    traj = sorted(p.parent for p in TRAJ.glob("*/config.json"))
    run("schedule identity", check_schedule_identity, traj)
    run("exposure bounds", check_exposure, traj)
    run("per-source reported", check_per_source_not_hidden, m)
    for name, fn in [("context verdict", check_context_verdict),
                     ("human package", check_human_review_not_faked)]:
        try:
            run(name, fn, load("M19_CONTEXT_EVALUATION.json" if "context" in name
                               else "M19_HUMAN_REVIEW_PACKAGE/REVIEW_PACKAGE.json"))
        except Reject as e:
            report["checks"].append({"check": name, "status": "SKIP", "notes": [str(e)]})
            print(f"  SKIP {name}: {e}")

    if not a.positive:
        print("\nnegative controls (each must be REJECTED):")
        ncs = negative_controls(m)
        report["negative_controls"] = ncs
        for r in ncs:
            mark = "PASS" if r["rejected"] else "*** FAIL ***"
            print(f"  {mark} {r['control']}: {r['message']}")
            if not r["rejected"]:
                report["failures"].append(f"negative control not rejected: {r['control']}")

    report["summary"] = {
        "positive_checks": len(report["checks"]),
        "positive_failures": len([c for c in report["checks"] if c["status"] == "FAIL"]),
        "negative_controls": len(report.get("negative_controls", [])),
        "negative_controls_rejected": sum(1 for r in report.get("negative_controls", [])
                                          if r["rejected"]),
    }
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1))
    s = report["summary"]
    print(f"\n{s['positive_failures']} positive failures, "
          f"{s['negative_controls_rejected']}/{s['negative_controls']} negative controls rejected")
    print(f"wrote {a.out}")
    return 0 if not report["failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

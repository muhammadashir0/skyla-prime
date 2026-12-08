"""M19 §6/§10: paired-seed analysis of the learning-rate confirmation runs.

§10 will not accept a single winning run, and §6 forbids presenting the best seed as the
result. This tool reports every seed, the mean, the sd, the paired per-seed difference, a
t-interval on that difference, and how many seeds individually cleared zero.

Pairing: seeds are shared between the two learning rates, so seed i at lr A and seed i at
lr B differ only in the learning rate (same initial weights, same data order, same
schedule, same evaluation windows). The paired difference is therefore the clean estimate.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRAJ = ROOT / "benchmarks/m19/trajectory"

# two-sided 95% t critical values, df 1..10
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447,
       7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228}


def collect(lr: float, step: int = 8593) -> dict[int, dict]:
    out = {}
    for d in sorted(TRAJ.iterdir()):
        cfg_p, tj_p = d / "config.json", d / "trajectory.json"
        if not (cfg_p.exists() and tj_p.exists()):
            continue
        cfg = json.loads(cfg_p.read_text())
        if abs(cfg["lr"] - lr) > 1e-9 or cfg["horizon"] != 8593:
            continue
        tj = json.loads(tj_p.read_text())
        c = next((x for x in tj["checkpoints"] if x["step"] == step), None)
        if not c:
            continue
        out[cfg["seed"]] = {
            "seed": cfg["seed"],
            "tag": d.name,
            "bits": c["in_distribution"]["model_bpb"],
            "delta": c["in_distribution"]["delta_bits"],
            "ci95": c["in_distribution"]["bootstrap"]["ci95"],
            "verdict": c["in_distribution"]["verdict"],
            "by_source": {k: v["delta"] for k, v in
                          c["in_distribution"]["by_source"].items()},
            "train_loss_bits": round(c["train_loss_final"] / math.log(2), 4),
        }
    return out


def summarise(per_seed: dict[int, dict]) -> dict:
    if not per_seed:
        return {"n": 0}
    seeds = sorted(per_seed)
    bits = [per_seed[s]["bits"] for s in seeds]
    deltas = [per_seed[s]["delta"] for s in seeds]
    out = {
        "n_seeds": len(seeds),
        "seeds": seeds,
        "per_seed_bits": {s: per_seed[s]["bits"] for s in seeds},
        "per_seed_delta": {s: per_seed[s]["delta"] for s in seeds},
        "per_seed_verdict": {s: per_seed[s]["verdict"] for s in seeds},
        "mean_bits": round(statistics.mean(bits), 4),
        "sd_bits": round(statistics.pstdev(bits), 4) if len(bits) > 1 else None,
        "mean_delta": round(statistics.mean(deltas), 4),
        "sd_delta": round(statistics.pstdev(deltas), 4) if len(deltas) > 1 else None,
        "seeds_clearing_zero": sum(1 for s in seeds if per_seed[s]["ci95"][0] > 0),
        "seeds_where_bigram_wins": sum(1 for s in seeds
                                       if per_seed[s]["verdict"] == "BASELINE_WINS"),
    }
    if len(bits) > 1:
        se = statistics.stdev(bits) / math.sqrt(len(bits))
        t = T95.get(len(bits) - 1, 2.0)
        out["mean_bits_ci95"] = [round(statistics.mean(bits) - t * se, 4),
                                 round(statistics.mean(bits) + t * se, 4)]
        out["se_bits"] = round(se, 4)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--champion-lr", type=float, default=0.16)
    ap.add_argument("--comparator-lr", type=float, default=0.02)
    ap.add_argument("--out", default="docs/m19/M19_SEED_ANALYSIS.json")
    a = ap.parse_args(argv)

    champ = collect(a.champion_lr)
    comp = collect(a.comparator_lr)
    common = sorted(set(champ) & set(comp))

    paired = []
    for s in common:
        paired.append({
            "seed": s,
            "champion_bits": champ[s]["bits"],
            "comparator_bits": comp[s]["bits"],
            "paired_improvement_bits": round(comp[s]["bits"] - champ[s]["bits"], 4),
        })

    out = {
        "schema": "m19-seed-analysis-v1",
        "checkpoint_step": 8593,
        "paired_design": "same initial weights, same data order, same cosine schedule over "
                         "the same 8593-step horizon, same evaluation windows; only lr differs",
        "champion": {"lr": a.champion_lr, "summary": summarise(champ),
                     "per_seed": champ},
        "comparator": {"lr": a.comparator_lr, "summary": summarise(comp),
                       "per_seed": comp},
        "paired_difference": {
            "definition": "comparator_bits - champion_bits; positive means the champion is "
                          "better (lower loss)",
            "rows": paired,
            "mean": round(statistics.mean(p["paired_improvement_bits"] for p in paired), 4)
            if paired else None,
            "n": len(paired),
        },
        "reporting_rules_observed": [
            "every seed is reported, not only the best",
            "the mean and sd are the result; no seed is presented as the result",
            "the champion is declared only if it clears zero across paired seeds",
            "per-source results are reported so a losing source cannot hide inside the mean",
        ],
    }
    if len(paired) > 1:
        d = [p["paired_improvement_bits"] for p in paired]
        se = statistics.stdev(d) / math.sqrt(len(d))
        t = T95.get(len(d) - 1, 2.0)
        out["paired_difference"]["sd"] = round(statistics.pstdev(d), 4)
        out["paired_difference"]["se"] = round(se, 4)
        out["paired_difference"]["ci95"] = [round(statistics.mean(d) - t * se, 4),
                                           round(statistics.mean(d) + t * se, 4)]

    # The gate decision, stated as a consequence of the numbers rather than of opinion.
    cs = out["champion"]["summary"]
    gate = {
        "rule": "promote only if the champion beats the baseline in every paired seed, has "
                "a positive mean with a CI excluding zero, and no source is left below the "
                "baseline",
    }
    if cs.get("n_seeds", 0) >= 3:
        losers = {}
        for s, row in champ.items():
            for src, dv in row["by_source"].items():
                if dv < 0:
                    losers.setdefault(src, []).append((s, dv))
        gate["paired_seeds_available"] = True
        gate["seeds_clearing_zero"] = f"{cs['seeds_clearing_zero']}/{cs['n_seeds']}"
        gate["bigram_wins_in_any_seed"] = cs["seeds_where_bigram_wins"] > 0
        gate["sources_below_baseline_in_any_seed"] = {
            k: [{"seed": s, "delta": d} for s, d in v] for k, v in losers.items()}
        gate["no_source_degradation"] = not losers
        gate["decision"] = (
            "PROMOTE_CANDIDATE" if (cs["seeds_clearing_zero"] == cs["n_seeds"]
                                    and not losers
                                    and not gate["bigram_wins_in_any_seed"])
            else "DO_NOT_PROMOTE")
    else:
        gate["paired_seeds_available"] = False
        gate["decision"] = "INSUFFICIENT_SEEDS - §10 requires >= 3 paired seeds"
    out["baseline_victory_gate"] = gate

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(f"wrote {a.out}")
    for name, key in (("champion", "champion"), ("comparator", "comparator")):
        s = out[key]["summary"]
        print(f"{name} lr={out[key]['lr']}: n={s.get('n_seeds')} mean {s.get('mean_bits')} "
              f"sd {s.get('sd_bits')} ci {s.get('mean_bits_ci95')} "
              f"clearing {s.get('seeds_clearing_zero')}/{s.get('n_seeds')}")
    print("paired:", out["paired_difference"].get("mean"), out["paired_difference"].get("ci95"))
    print("gate:", gate["decision"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

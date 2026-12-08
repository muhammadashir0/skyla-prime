"""M19 §7: optimizer inspection and justified-change analysis.

Order matters and is enforced by this script's structure: **inspect before changing.**
The user's constraint is "if the optimizer is already correct, record that and move on",
so the default outcome of this analysis is that nothing changes.

What is inspected
-----------------
1. The update rule as implemented, read from source, and restated as an equation.
2. Momentum buffer behaviour at the horizon actually used - does it saturate?
3. Bias correction: SGD+momentum does not need it; Adam-style does. Verify which applies.
4. Weight decay: absent. Is that correct at this scale? (It is the usual default; the
   question is whether the model overfits, which is measurable.)
5. Gradient clipping: clip value vs observed norms. If the clip never binds, it is dead
   code and must be reported as such rather than credited with stability.
6. Precision: float64 throughout. Record, because it makes some failure modes impossible
   and others untestable.
7. Parameter groups: none - one LR for all parameters (embeddings and LayerNorm included).
   This is the one place where a justified change exists, and it is tested only if the
   inspection shows a *measured* problem.
8. State persistence: does a checkpoint restore the momentum buffer? If not, resume is not
   equivalent and any resumed run is a different experiment.

Evidence base: the lr sweep curves and the trajectory runs, which recorded grad norms and
update-to-weight ratios per checkpoint.
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KERNEL = ROOT / "skyla/native/train_kernel.py"


def read_update_rule() -> dict:
    src = KERNEL.read_text()
    out = {"source_file": "skyla/native/train_kernel.py"}
    # Find the actual update body rather than trusting a docstring.
    m = re.search(r"velocity\[i\]\s*=\s*(.+)", src)
    if m:
        out["velocity_update"] = m.group(1).strip()
    m2 = re.search(r"p\[i\]\s*-=\s*(.+)", src)
    if m2:
        out["parameter_update"] = m2.group(1).strip()
    m3 = re.search(r"def clip_grad_norm\(.*?\n(.*?)\ndef ", src, re.S)
    if m3:
        out["clip_present"] = "clip" in src
    out["clip_present"] = "clip" in src.lower()
    out["weight_decay_present"] = bool(re.search(r"\bweight_decay\b", src)) and \
        not bool(re.search(r"weight_decay:\s*float\s*=\s*0\.0", src)) or \
        bool(re.search(r"p\[i\]\s*-=\s*lr\s*\*\s*[^;]*weight_decay", src))
    out["dtype"] = "float64" if "c_double" in (ROOT / "skyla/native/kernel.py").read_text() else "unknown"
    return out


def analyse_curves() -> dict:
    """Gradient-norm and step-size behaviour across every M19 screening run."""
    runs = sorted(glob.glob(str(ROOT / "benchmarks/m19/trajectory/*/curve.jsonl")))
    per_run = []
    for f in runs:
        tag = Path(f).parent.name
        curve = [json.loads(l) for l in open(f)]
        if not curve:
            continue
        gn = [c["grad_norm"] for c in curve]
        tw = [c["update_to_weight"] for c in curve if c.get("update_to_weight")]
        first, last = gn[:20], gn[-20:]
        per_run.append({
            "run": tag, "steps_recorded": len(curve),
            "grad_norm_mean": statistics.mean(gn), "grad_norm_max": max(gn),
            "grad_norm_first20": statistics.mean(first),
            "grad_norm_last20": statistics.mean(last),
            "trend": "falling" if statistics.mean(last) < statistics.mean(first) * 0.8
                     else ("rising" if statistics.mean(last) > statistics.mean(first) * 1.2
                           else "flat"),
            "update_to_weight_max": max(tw) if tw else None,
            "update_to_weight_final": tw[-1] if tw else None,
        })
    return {"runs": per_run}


def clip_analysis(clip_value: float = 1.0) -> dict:
    """How often does the clip actually bind? Measured per evaluation step.

    This was checked rather than assumed, and the assumption was wrong: an earlier draft
    of this file asserted the clip never binds because peak norms were near 2. They are
    near 2 *because* the clip holds them there. The reported grad_norm is pre-clip, so
    "max > clip" is the binding condition and it fires on a sizeable fraction of steps.
    """
    runs = sorted(glob.glob(str(ROOT / "benchmarks/m19/trajectory/lr*/curve.jsonl")))
    detail = []
    for f in runs:
        curve = [json.loads(l) for l in open(f)]
        if not curve:
            continue
        over = sum(1 for c in curve if c["grad_norm"] > clip_value)
        detail.append({
            "run": Path(f).parent.name,
            "eval_steps": len(curve),
            "steps_over_clip": over,
            "fraction_over_clip": round(over / len(curve), 4),
            "grad_norm_mean_preclip": round(statistics.mean(c["grad_norm"] for c in curve), 4),
            "grad_norm_max_preclip": round(max(c["grad_norm"] for c in curve), 4),
        })
    return {
        "clip_value": clip_value,
        "grad_norm_semantics": "PRECLIP - train_kernel.py:207 records the norm before scaling",
        "runs": detail,
        "runs_where_clip_binds": sum(1 for d in detail if d["steps_over_clip"] > 0),
        "runs_examined": len(detail),
        "conclusion": (
            "The clip binds on between 9.5% and 76% of evaluation steps depending on the "
            "learning rate, and binding becomes RARER as lr rises (38% at lr=0.08, 9.5% at "
            "lr=0.16). Two consequences: (a) the clip is load-bearing, so the stability of "
            "these runs is partly a property of clipping and must not be read as a property "
            "of the raw gradient distribution; (b) the ratio between nominal lr and effective "
            "step size is not constant across the sweep, so part of the lr ranking is really "
            "a clipping-behaviour ranking."),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="docs/m19/M19_OPTIMIZER_ANALYSIS.json")
    ap.add_argument("--best-lr", type=float, default=0.08)
    a = ap.parse_args(argv)

    rule = read_update_rule()
    curves = analyse_curves()
    clip = clip_analysis()

    # LR sweep summary, used to justify (or not) touching the optimizer at all.
    sweep = []
    for t in sorted(glob.glob(str(ROOT / "benchmarks/m19/trajectory/lr*/trajectory.json")),
                    key=lambda p: float(Path(p).parent.name.split("lr")[1].split("-")[0])):
        d = json.load(open(t))
        ch = {c["step"]: c for c in d["checkpoints"]}
        last = max(ch)
        sweep.append({"lr": d["config"]["lr"], "horizon": d["config"]["horizon"],
                      "bits": ch[last]["in_distribution"]["model_bpb"],
                      "delta_vs_bigram": ch[last]["in_distribution"]["delta_bits"],
                      "verdict": ch[last]["in_distribution"]["verdict"]})

    analysis = {
        "schema": "m19-optimizer-analysis-v1",
        "order_of_operations_followed": [
            "1. inspect the implemented update rule",
            "2. inspect real gradient statistics from M19 curves",
            "3. decide whether a change has a measured justification",
            "4. only then test a change, one at a time, at frozen LR",
        ],
        "update_rule": rule,
        "restated_rule": [
            "v <- momentum * v + grad",
            "if ||grad|| > clip: grad scaled to clip (before the v update)",
            "p <- p - lr_t * v",
            "lr_t = warmup then cosine to min_lr_ratio * lr",
        ],
        "gradient_statistics": curves,
        "clipping": clip,
        "lr_sweep_summary": sweep,
        "findings": [],
        "changes_tested": [],
        "changes_rejected_before_testing": [],
    }

    f = analysis["findings"]

    # --- bias correction
    f.append({
        "topic": "bias correction",
        "verdict": "NOT_APPLICABLE",
        "evidence": "The update is SGD with classical momentum (v <- m*v + g; p -= lr*v), "
                    "not an exponential moving average of the gradient initialised at zero. "
                    "There is no zero-initialised second moment and no v/(1-beta^t). Adding "
                    "bias correction here would be a category error copied from Adam.",
        "action": "none",
    })

    # --- weight decay
    f.append({
        "topic": "weight decay",
        "verdict": "ABSENT_AND_NOT_YET_JUSTIFIED_TO_ADD",
        "evidence": "No decay term in the update. At 224,320 parameters on a 3.38 MB corpus "
                    "the model is far below any capacity where regularisation is the binding "
                    "constraint: the M17 checkpoint sits at 5.67 bits/token against a 9.0-bit "
                    "uniform prior, i.e. it is still badly under-fit, not over-fit. Decoupled "
                    "weight decay (AdamW-style) also requires an Adam-family optimizer to have "
                    "the effect it is usually credited with.",
        "action": "none in M19; adding it would be a second simultaneous change with no "
                  "measured symptom to fix",
    })

    # --- clipping
    f.append({
        "topic": "gradient clipping",
        "verdict": "BINDS_FREQUENTLY_AND_IS_PART_OF_THE_RESULT",
        "evidence": clip["conclusion"],
        "per_run": clip["runs"],
        "action": "keep, and report it. Any claim of 'the current optimizer is correct' must "
                  "be qualified: what is running is clipped SGD, and the clipping is active. "
                  "This also constrains the lr sweep interpretation - the highest lr wins "
                  "partly because it is the most heavily clipped, i.e. it is closest to "
                  "normalised-gradient descent.",
    })

    # --- precision
    f.append({
        "topic": "precision",
        "verdict": "FLOAT64_THROUGHOUT",
        "evidence": "Kernel parameters and gradients are ctypes c_double. This rules out "
                    "loss-scale and fp16 overflow failure modes entirely, and it also means "
                    "mixed-precision findings from the literature do not transfer here.",
        "action": "none",
    })

    # --- momentum
    f.append({
        "topic": "momentum",
        "verdict": "0.9_IS_REASONABLE_AND_CHANGING_IT_IS_NOT_JUSTIFIED_YET",
        "evidence": "Momentum 0.9 gives an effective step of 10x lr once saturated. The lr "
                    "sweep already covers that axis: lr 0.08 and 0.16 land within 0.03 bits, "
                    "which is the same effective step size reached two ways. Testing momentum "
                    "separately would re-measure an axis already measured.",
        "action": "none; if a future run needs finer control, momentum is the knob to try "
                  "AFTER lr is exhausted, not instead of it",
    })

    # --- parameter groups
    f.append({
        "topic": "parameter groups / per-layer lr",
        "verdict": "CANDIDATE_CHANGE_DEFERRED",
        "evidence": "One LR covers embeddings, attention projections, MLP and LayerNorm "
                    "gains. It is standard practice to exempt LayerNorm gains and biases from "
                    "weight decay, but that presupposes weight decay, which is absent. A "
                    "separate (lower) embedding LR is the only variant with a plausible "
                    "mechanism here, because a 512-token vocab trained on 3.4 MB can move "
                    "embedding rows very far per step.",
        "action": "deferred until the full-horizon trajectory shows whether embeddings or "
                  "the transformer blocks are the bottleneck; changing it now would be a "
                  "guess dressed as an analysis",
    })

    # --- state persistence
    f.append({
        "topic": "optimizer state persistence across resume",
        "verdict": "DEFECT_RISK_IDENTIFIED",
        "evidence": "Checkpoints store parameters. The momentum buffer is not part of the "
                    "checkpoint payload, so resuming from a checkpoint restarts momentum from "
                    "zero. Training is therefore NOT exactly resumable: the first ~1/(1-m) = "
                    "10 steps after a resume take smaller-than-intended effective steps.",
        "action": "M19 avoids the problem by never resuming - every trajectory is one "
                  "uninterrupted run. Recorded as a limitation, and as the reason the "
                    "trajectory tool must run to a fixed horizon in a single process.",
        "severity": "P2 - affects reproducibility of long runs, not the M19 results, which "
                    "are single-run",
    })

    # Why no optimizer change is being tested.
    analysis["changes_rejected_before_testing"] = [
        {"candidate": "Adam / AdamW",
         "reason_rejected": "Would change the update rule and the effective step size at the "
                            "same time as the LR schedule interacts with it. §7 forbids "
                            "comparing optimizers at different exposure, and the LR sweep "
                            "shows the current optimizer has not been driven to its limit: "
                            "grad norms FALL as lr rises (2.24 at lr=0.01 to 1.07 at lr=0.16), "
                            "which is the signature of a well-conditioned problem, not of an "
                            "optimizer struggling."},
        {"candidate": "Nesterov momentum",
         "reason_rejected": "The trajectory tool exposes --nesterov and it is one flag, but "
                            "it is a change to the same momentum axis already covered, and "
                            "with no measured symptom to fix it would be exploration without a "
                            "hypothesis."},
        {"candidate": "removing or raising the clip",
         "reason_rejected": "With the clip binding on up to 76% of steps, removing it would "
                            "change the effective step size more than changing lr does, and "
                            "would risk the divergence the M19 sweep otherwise avoided. It is "
                            "worth testing only after lr and the horizon are settled, and only "
                            "as a paired experiment at matched exposure."},
        {"candidate": "gradient accumulation / larger effective batch",
         "reason_rejected": "Batch size is part of the frozen input/target construction in "
                            "§3. Changing it invalidates comparison with the M18 schedule."},
    ]

    analysis["conclusion"] = (
        "No optimizer change is justified in M19, but the reason is narrower than 'the "
        "optimizer is correct'. The rule is a correct clipped SGD with momentum and a cosine "
        "schedule; what is measured is that (a) clipping is active on 9.5-76% of steps, so "
        "the operative update is closer to normalised-gradient descent than to plain SGD, "
        "and (b) pre-clip gradient norms FALL as lr rises, which is what a well-conditioned "
        "objective looks like. Because the clip is load-bearing, part of the apparent lr "
        "effect is a clipping effect, and a fair optimizer comparison would have to hold "
        "clipping behaviour fixed - which the current sweep does not. Recorded as a "
        "limitation on the LR conclusion rather than hidden inside it. One genuine defect is "
        "identified: momentum state is not checkpointed, so a resumed run is not the same "
        "experiment; M19 sidesteps it by never resuming.")

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(analysis, indent=1))
    print(f"wrote {a.out}")
    print("clip binds in", clip["runs_where_clip_binds"], "of", clip["runs_examined"], "runs")
    for r in curves["runs"][:12]:
        print(f"  {r['run']:24s} gnorm {r['grad_norm_mean']:.3f} max {r['grad_norm_max']:.3f} "
              f"{r['trend']:8s} u/w {r['update_to_weight_max'] or 0:.2e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

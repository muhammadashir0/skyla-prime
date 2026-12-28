"""Paired multi-seed comparison: does the v0.2 configuration actually help?

Milestone 3 screened six arms on one seed and found gaps of 0.007%-0.24%.
Without seed variance there was no way to say whether those gaps meant anything.
This runs a small set of arms across several seeds and reports the seed spread
alongside the arm difference.

Protocol (as fixed by the brief):
  identical corpus snapshot, training split, validation split, tokenizer,
  evaluation method, token budget and step count across every arm
  seeds held in common, so arms are paired

Models are selected on validation. The test split is not touched.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from freeze_corpus import load as load_corpus  # noqa: E402
from skyla.prime.corpus_policy import build_corpus_version  # noqa: E402
from skyla.prime.experiments import compare, run_arm, write_results  # noqa: E402
from skyla.prime.tokenizer import train_bpe  # noqa: E402
from skyla.prime.v02 import Variant, PrimeConfigV2  # noqa: E402

SEEDS = (1337, 2024, 7)
STEPS = 80
VAL_SCORE_TOKENS = 6000

BASE = dict(vocab_size=512, n_layer=3, n_head=4, n_embd=48, block_size=64)

ARMS = [
    Variant("v0.1-baseline", "original init, clip 1.0, lr 3e-3",
            PrimeConfigV2(**BASE, resid_init_scale=False),
            lr=3e-3, grad_clip=1.0),
    Variant("v0.2-init-clip5", "scaled init, clip 5.0, lr 3e-3",
            PrimeConfigV2(**BASE), lr=3e-3, grad_clip=5.0),
    Variant("v0.2-lr1e-2", "scaled init, clip 5.0, lr 1e-2",
            PrimeConfigV2(**BASE), lr=1e-2, grad_clip=5.0),
]


def main() -> int:
    text, meta = load_corpus()
    tok = train_bpe(text, 512)
    ids = tok.encode(text)
    cut = int(len(ids) * 0.92)
    train_ids, val_ids = ids[:cut], ids[cut:]
    val_text = tok.decode(val_ids[:VAL_SCORE_TOKENS])

    results = []
    for seed in SEEDS:
        for arm in ARMS:
            v = Variant(arm.name, arm.description, arm.config, lr=arm.lr,
                        warmup_frac=arm.warmup_frac, grad_clip=arm.grad_clip,
                        weight_decay=arm.weight_decay, batch_size=arm.batch_size,
                        seed=seed)
            r = run_arm(v, train_ids=train_ids, val_ids=val_ids, steps=STEPS,
                        eval_every=max(10, STEPS // 2), tokenizer=tok,
                        val_text=val_text)
            r.name = f"{arm.name}@seed{seed}"
            r.notes = arm.name
            results.append(r)
            if r.status == "ok":
                print(f"{r.name:28s} bpb={r.val_bits_per_byte:.4f} "
                      f"resid={r.resid_growth_after:8.2f} "
                      f"clip={r.clip_fraction:.2f} {r.seconds:6.1f}s", flush=True)
            else:
                print(f"{r.name:28s} FAILED {r.error}", flush=True)

    # per-arm seed statistics
    stats = {}
    for arm in ARMS:
        vals = [r.val_bits_per_byte for r in results
                if r.status == "ok" and r.notes == arm.name
                and r.val_bits_per_byte is not None]
        if not vals:
            continue
        mean = sum(vals) / len(vals)
        spread = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
        stats[arm.name] = {"values": vals, "mean": mean, "std": spread,
                           "min": min(vals), "max": max(vals),
                           "range": max(vals) - min(vals), "n": len(vals)}

    print("\nPER-ARM SEED STATISTICS")
    for name, s in stats.items():
        print(f"  {name:20s} mean {s['mean']:.4f}  sd {s['std']:.4f}  "
              f"range {s['range']:.4f}  values {[round(v,4) for v in s['values']]}")

    # paired differences against the baseline, per seed
    paired = {}
    base_vals = {r.seed: r.val_bits_per_byte for r in results
                 if r.notes == "v0.1-baseline" and r.status == "ok"}
    for arm in ARMS[1:]:
        diffs = []
        for r in results:
            if r.notes == arm.name and r.status == "ok":
                b = base_vals.get(r.seed)
                if b is not None and r.val_bits_per_byte is not None:
                    diffs.append(r.val_bits_per_byte - b)
        if diffs:
            paired[arm.name] = {"paired_deltas": diffs,
                                "mean_delta": sum(diffs) / len(diffs),
                                "all_same_sign": all(d > 0 for d in diffs) or
                                                 all(d < 0 for d in diffs)}

    print("\nPAIRED DELTAS vs baseline (negative = candidate better)")
    for name, p in paired.items():
        print(f"  {name:20s} mean {p['mean_delta']:+.4f}  "
              f"consistent sign across seeds: {p['all_same_sign']}  "
              f"deltas {[round(d,4) for d in p['paired_deltas']]}")

    out = {
        "schema": "skyla-multiseed/1",
        "corpus_version": meta["corpus_version"],
        "corpus_sha256": meta["text_sha256"],
        "steps": STEPS, "seeds": list(SEEDS),
        "val_scored_tokens_cap": VAL_SCORE_TOKENS,
        "arms": [r.as_dict() for r in results],
        "seed_statistics": stats,
        "paired_deltas": paired,
        "comparison": compare(results),
        "selection_rule": ("Arms are compared on validation bits/byte only. A "
                           "difference is called real only if its sign is "
                           "consistent across every seed AND exceeds the "
                           "per-arm seed range. The test split is not used."),
    }
    p = ROOT / "experiments" / "multiseed.json"
    p.write_text(json.dumps(out, indent=2, sort_keys=True))
    print(f"\nwrote {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

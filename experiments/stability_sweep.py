"""Find the stability envelope: where does training actually break?

Residual growth of 38x turned out to be benign on every observable measure
(loss falls, logits stay small, gradients decline). So the useful question is
not "why did it grow" but "what would real instability look like here, and how
far from it are we?"

This sweeps the learning rate upward, holding everything else fixed, and reports
the point at which divergence appears. A configuration is only defended as
"stable" if the boundary is demonstrated rather than assumed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from freeze_corpus import load as load_corpus  # noqa: E402
from skyla.prime.model import PrimeConfig, init_params  # noqa: E402
from skyla.prime.tokenizer import train_bpe  # noqa: E402
from skyla.prime.trace_training import trace_training  # noqa: E402

CONFIGS = [
    # label,            lr,    clip, weight_decay, resid_init_scale
    ("lr3e-3_clip1_baseline", 3e-3, 1.0, 0.01, False),
    ("lr1e-2_clip1",          1e-2, 1.0, 0.01, False),
    ("lr3e-2_clip1",          3e-2, 1.0, 0.01, False),
    ("lr1e-1_clip1",          1e-1, 1.0, 0.01, False),
    ("lr3e-3_clip0_none",     3e-3, 0.0, 0.01, False),
    ("lr3e-3_wd0",            3e-3, 1.0, 0.0,  False),
]


def main() -> int:
    text, meta = load_corpus()
    tok = train_bpe(text, 512)
    ids = tok.encode(text)
    cut = int(len(ids) * 0.92)
    train_ids, val_ids = ids[:cut], ids[cut:cut + 2000]

    cfg = PrimeConfig(vocab_size=512, n_layer=3, n_head=4, n_embd=48,
                      block_size=64)
    results = []
    for label, lr, clip, wd, _ in CONFIGS:
        params = init_params(cfg, seed=1337)
        r = trace_training(cfg, params, train_ids, val_ids, steps=60, lr=lr,
                           warmup=6, batch_size=2, grad_clip=clip,
                           weight_decay=wd, seed=1337,
                           checkpoints=(0, 10, 25, 60), max_val_windows=8)
        cps = r["checkpoints"]
        first, last = cps[0], cps[-1]
        val0 = next((c["val_loss"] for c in cps if c["val_loss"]), None)
        finite = all(c["resid_out_rms"] == c["resid_out_rms"]
                     and c["grad_norm_pre_clip"] == c["grad_norm_pre_clip"]
                     for c in cps)
        results.append({
            "label": label, "lr": lr, "grad_clip": clip,
            "weight_decay": wd,
            "resid_init": first["resid_out_rms"],
            "resid_final": last["resid_out_rms"],
            "growth_final": last["growth_factor"],
            "logit_rms_final": last["logit_rms"],
            "grad_norm_final": last["grad_norm_pre_clip"],
            "train_loss_first": cps[1]["train_loss"],
            "train_loss_final": last["train_loss"],
            "val_loss_first": val0,
            "val_loss_final": last["val_loss"],
            "clip_events": r["clip_events"],
            "all_finite": finite,
            "per_layer_final": last["per_layer_growth"],
            "diverged": bool(not finite
                             or last["train_loss"] > cps[1]["train_loss"]
                             or last["resid_out_rms"] > 1e3),
        })
        print(f"{label:24s} lr={lr:<7g} resid {first['resid_out_rms']:7.3f}->"
              f"{last['resid_out_rms']:9.3f} logit {last['logit_rms']:7.2f} "
              f"gnorm {last['grad_norm_pre_clip']:7.2f} "
              f"train {cps[1]['train_loss']:.3f}->{last['train_loss']:.3f} "
              f"val {last['val_loss']:.3f} "
              f"{'DIVERGED' if results[-1]['diverged'] else 'ok'}", flush=True)

    out = {"schema": "skyla-stability-sweep/1",
           "corpus_version": meta["corpus_version"],
           "corpus_sha256": meta["text_sha256"],
           "steps": 60, "seed": 1337, "results": results}
    p = ROOT / "experiments" / "stability_sweep.json"
    p.write_text(json.dumps(out, indent=2, sort_keys=True))
    print(f"\nwrote {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

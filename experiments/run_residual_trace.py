"""Produce the residual/diagnostic trace at the milestone's checkpoints.

Records activation and gradient magnitudes at init, step 1, 5, 10, 25 and 60 on
the frozen corpus, so the residual-growth diagnosis is reproducible.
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


def main() -> int:
    text, meta = load_corpus()
    tok = train_bpe(text, 512)
    ids = tok.encode(text)
    cut = int(len(ids) * 0.92)
    train_ids, val_ids = ids[:cut], ids[cut:cut + 4000]

    cfg = PrimeConfig(vocab_size=512, n_layer=3, n_head=4, n_embd=48,
                      block_size=64)
    params = init_params(cfg, seed=1337)
    res = trace_training(cfg, params, train_ids, val_ids, steps=60, lr=3e-3,
                         warmup=6, batch_size=2, grad_clip=1.0,
                         weight_decay=0.01, seed=1337)
    res["corpus_version"] = meta["corpus_version"]
    res["corpus_sha256"] = meta["text_sha256"]
    path = ROOT / "experiments" / "residual_trace.json"
    path.write_text(json.dumps(res, indent=2))

    print(f"{'step':>5s} {'train':>7s} {'val':>7s} {'gnorm':>8s} "
          f"{'resid':>9s} {'growth':>7s} {'l0_amp':>7s}")
    for c in res["checkpoints"]:
        tl = f"{c['train_loss']:.4f}" if c["train_loss"] else "init"
        vl = f"{c['val_loss']:.4f}" if c["val_loss"] else "init"
        print(f"{c['step']:5d} {tl:>7s} {vl:>7s} {c['grad_norm_pre_clip']:8.3f} "
              f"{c['resid_out_rms']:9.4f} {c['growth_factor']:7.2f} "
              f"{c['per_layer_growth'][0]:7.2f}")
    print(f"\nwrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

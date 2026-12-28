"""Test whether residual growth is convergence to an attracting equilibrium.

If the residual stream were settling toward a pre-norm fixed point, starting it
*above* that point would make it shrink back down. This trains two otherwise
identical runs whose residual streams begin at very different magnitudes
(std 0.02, the default, and std 0.50) and traces where each ends up.

Outcome recorded in PRIME_TRAINING_STABILITY.md section 3.1: both grow, the
higher start ends higher, so there is no attracting equilibrium.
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

# The model's residual output projection is initialised at this scale by
# default; the "large" arm asks that specific initialisation question.
INIT_SCALES = (0.02, 0.50)
# "wte" only scales the input embeddings (what the earlier ad-hoc run did);
# "all" also scales every layer's MLP output projection, the dominant residual
# writer. Both are recorded so the weaker intervention stays on the record.
WRITERS = ("all", "wte")
CHECKPOINTS = (0, 1, 5, 10, 25, 60)


def main() -> int:
    text, meta = load_corpus()
    tok = train_bpe(text, 512)
    ids = tok.encode(text)
    cut = int(len(ids) * 0.92)
    train_ids, val_ids = ids[:cut], ids[cut:cut + 4000]

    out = {}
    for writers, scale in [(w, s) for s in INIT_SCALES for w in WRITERS]:
        cfg = PrimeConfig(vocab_size=512, n_layer=3, n_head=4, n_embd=48,
                          block_size=64)
        params = init_params(cfg, seed=1337)
        _rescale_residual(params, scale, writers=writers)
        r = trace_training(cfg, params, train_ids, val_ids, steps=60, lr=3e-3,
                           warmup=6, batch_size=2, grad_clip=1.0,
                           weight_decay=0.01, seed=1337,
                           checkpoints=CHECKPOINTS, trace_tokens=32,
                           max_val_windows=8)
        rows = [{"step": c["step"], "resid": c["resid_out_rms"],
                 "growth": c["growth_factor"], "val": c["val_loss"],
                 "train": c["train_loss"], "per_layer": c["per_layer_growth"]}
                for c in r["checkpoints"]]
        key = f"{writers}_init_{scale}"
        out[key] = {
            "scale": scale,
            "writers": writers,
            "rows": rows,
            "corpus_version": meta["corpus_version"],
            "corpus_sha256": meta["text_sha256"],
        }
        first, last = rows[0], rows[-1]
        print(f"{writers:4s} init std {scale:5.2f}: resid {first['resid']:8.4f} -> "
              f"{last['resid']:9.4f}  growth {last['growth']:8.2f}  "
              f"val {last['val']:.4f}", flush=True)

    p = ROOT / "experiments" / "residual_fixpoint.json"
    p.write_text(json.dumps(out, indent=2))
    print(f"\nwrote {p.relative_to(ROOT)}")
    return 0


def _rescale_residual(params, target_std: float, writers: str = "all") -> None:
    """Rescale every residual writer so its weights sit at `target_std`.

    The residual stream is fed by wte/wpe at the bottom and by each layer's
    ``wout`` (the MLP output projection). Scaling the writers scales what the
    stream accumulates, which is the quantity under test. Direction is
    preserved: every element is multiplied by the same constant.
    """
    import math

    def rms(w):
        flat = [v for row in w for v in row]
        return math.sqrt(sum(v * v for v in flat) / len(flat))

    def scale_w(w, target):
        cur = rms(w)
        if not cur:
            return
        k = target / cur
        for i, row in enumerate(w):
            w[i] = [v * k for v in row]

    scale_w(params["wte"], target_std)
    scale_w(params["wpe"], target_std)
    if writers == "all":
        for layer in params["layers"]:
            scale_w(layer["wout"], target_std)


if __name__ == "__main__":
    raise SystemExit(main())

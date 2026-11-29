"""Show how the trained model responds to a scaled residual stream.

Because every block computes ``x + f(LayerNorm(x))``, LayerNorm strips the
magnitude of its input, so the *writes* are independent of the stream's scale.
Scaling the embeddings by k therefore scales the residual stream by ~k, while
the final LayerNorm output -- the only thing the readout ever sees -- stays put.

This measures that on the preserved v0.1 checkpoint, so the claim is checked
rather than argued. Recorded in PRIME_TRAINING_STABILITY.md section 3.2.
"""

from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from skyla.prime.model import forward, load_params  # noqa: E402
from skyla.prime.tokenizer import train_bpe  # noqa: E402

SCALES = (0.5, 1.0, 2.0, 10.0)


def _rms(xs) -> float:
    xs = list(xs)
    return math.sqrt(sum(v * v for v in xs) / len(xs)) if xs else float("nan")


def main() -> int:
    ckpt = ROOT / "skyla" / "prime" / "artifacts" / "checkpoint" / "params.json"
    cfg, params, meta = load_params(str(ckpt))

    from freeze_corpus import load as load_corpus
    text, cmeta = load_corpus()
    tok = train_bpe(text, cfg.vocab_size)
    ids = tok.encode(text)[:32]

    rows = []
    for k in SCALES:
        p = copy.deepcopy(params)
        p["wte"] = [[v * k for v in row] for row in p["wte"]]
        p["wpe"] = [[v * k for v in row] for row in p["wpe"]]
        logits, cache = forward(cfg, p, ids)
        # The cache stores the final LayerNorm's normalised output (index 0) and
        # the pre-affine value (1), but not the residual that went in, so
        # recover it from the statistics LayerNorm recorded: (x-mu)*inv = pre.
        mu, inv = cache.lnf[2][-1], cache.lnf[3][-1]
        pre = cache.lnf[1][-1]
        resid = [pv / inv + mu for pv in pre]
        lnfinal = cache.lnf[0][-1]        # what the readout actually sees
        rows.append({"scale": k,
                     "resid_rms": _rms(resid),
                     "final_ln_rms": _rms(lnfinal),
                     "logit_rms": _rms(logits[-1])})
        print(f"scale {k:5.1f}x  resid {rows[-1]['resid_rms']:8.4f}  "
              f"ln {rows[-1]['final_ln_rms']:.4f}  "
              f"logit {rows[-1]['logit_rms']:8.4f}", flush=True)

    base = next(r for r in rows if r["scale"] == 1.0)
    print()
    for r in rows:
        print(f"  x{r['scale']:5.1f}: resid/{base['resid_rms']:7.3f} = "
              f"{r['resid_rms']/base['resid_rms']:7.2f}   "
              f"ln/logit deviation = {abs(r['final_ln_rms']-base['final_ln_rms']):.4f}"
              f" / {abs(r['logit_rms']-base['logit_rms']):.4f}")

    out = {"schema": "skyla-ln-invariance/1",
           "checkpoint_fingerprint": meta.get("fingerprint"),
           "corpus_version": cmeta.get("corpus_version"),
           "rows": rows}
    path = ROOT / "experiments" / "ln_invariance.json"
    path.write_text(json.dumps(out, indent=2))
    print(f"\nwrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

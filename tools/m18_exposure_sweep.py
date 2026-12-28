"""M18 Experiment C: fixed corpus, varying total token exposure.

Why this exists
---------------
Experiments A and B (see `tools/m18_volume_study.py`) produced a clean separation:

    matched tokens, 0.48 -> 3.38 MB unique data :  -0.059 bits/token
    matched epochs,   261 -> 1,837 updates      :  -1.406 bits/token

That says the gain from more data at one epoch comes from *gradient updates*, not from
data diversity. But A still lets data and updates vary together, so the claim was
correlational. C removes the confound entirely: **one fixed corpus, varying only the
total token budget.**

    exposure  = tokens_trained          (varied)
    data      = 3.38 MB, identical      (fixed)
    everything else frozen              (see m18_volume_study.ARCH)

If loss falls monotonically with exposure, the exposure hypothesis survives. If it
plateaus, the limiter is something else - capacity or the learning-rate schedule - and
the roadmap changes again. Either outcome is informative, which is what makes it an
experiment rather than a demonstration.

Usage
-----
    /tmp/env4/bin/python tools/m18_exposure_sweep.py                 # 1.1-8.8 M
    /tmp/env4/bin/python tools/m18_exposure_sweep.py --tokens 1100000 2200000
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from skyla.native.tokenizer import NativeTokenizer  # noqa: E402
from tools.m18_volume_study import (OUT, TOK, load_corpora,  # noqa: E402
                                    run_one, stratified_subset)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tokens", type=int, nargs="*",
                    default=[1_100_000, 2_200_000, 4_400_000, 8_800_000])
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)

    train_by_source, va_in, va_ood, te_in, te_ood, fp = load_corpora()
    tok = NativeTokenizer.load(TOK)
    val_in_ids = tok.encode("\n".join(va_in))
    val_ood_ids = tok.encode("\n".join(va_ood))
    te_in_ids = tok.encode("\n".join(te_in))

    total = sum(len(d.text.encode()) for ds in train_by_source.values() for d in ds)
    # 1.02x so the stratified quotas round to the whole corpus rather than dropping docs.
    docs = stratified_subset(train_by_source, int(total * 1.02), seed=a.seed)
    corpus_ids = tok.encode("\n".join(d.text for d in docs))
    print(f"fixed corpus: {len(docs)} docs, {total/1e6:.2f} MB, "
          f"{len(corpus_ids):,} unique tokens, fingerprint {fp[:16]}")

    out = []
    for mt in a.tokens:
        lab = f"C-{mt//1000}k"
        print(f"  {lab}: {mt:,} tokens "
              f"({mt/len(corpus_ids):.2f} epochs)...", flush=True)
        r = run_one(lab, docs, tok, val_in_ids, val_ood_ids, te_in_ids,
                    epochs=0.0, max_tokens=mt, seed=a.seed)
        print(f"    {r['epochs']:.2f} ep, {r['optimizer_updates']} upd, "
              f"val_in {r['val_in_dist_bits']:.3f} bits, "
              f"gap {r['generalisation_gap']:+.3f}, {r['duration_s']:.0f}s", flush=True)
        out.append(r)

    p = OUT / "results.json"
    if p.exists():
        d = json.loads(p.read_text())
    else:
        d = {"schema": "m18-volume-study-v1", "runs": []}
    known = {(r["label"], r["seed"]) for r in d["runs"]}
    for r in out:
        if (r["label"], r["seed"]) not in known:
            d["runs"].append(r)
    d["corpus_fingerprint"] = fp
    d["available_train_bytes"] = total
    p.write_text(json.dumps(d, indent=1))
    print(f"wrote {p} ({len(d['runs'])} runs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

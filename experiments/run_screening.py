"""Reproduce the v0.2 screening experiment.

Six arms, 60 steps each, one seed, on the controlled corpus. Results are written
to experiments/screening.json, which is tracked: an experiment result that is
not in version control is not reproducible, and skyla/prime/artifacts/ is
gitignored.

Runtime: ~42 minutes at 2 vCPU pure Python. Bounded by construction -- 60 steps
per arm, and the scored validation region is capped at 8,000 tokens.
"""

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from skyla.prime.corpus_policy import build_corpus_version  # noqa: E402
from skyla.prime.experiments import run_arm, write_results  # noqa: E402
from skyla.prime.tokenizer import train_bpe  # noqa: E402
from skyla.prime.v02 import default_variants  # noqa: E402

STEPS = int(sys.argv[1]) if len(sys.argv) > 1 else 60

# Bound the scored validation region. A full 46k-token pure-Python pass costs
# ~30 min per arm, which would make a six-arm screening run ~3 h. The first
# 8,000 tokens is a fixed, contiguous, document-ordered region: identical for
# every arm, and large enough that bits/byte has three significant figures.
VAL_SCORE_TOKENS = 8000


def main() -> int:
    cv = build_corpus_version(".", commit="HEAD")
    text = cv.text()
    print(f"corpus {cv.version}: {cv.n_docs} docs, {cv.n_chars:,} chars", flush=True)

    tok = train_bpe(text, 512)
    ids = tok.encode(text)
    print(f"tokenized: {len(ids):,} tokens", flush=True)

    val_cut = int(len(ids) * 0.92)
    train_ids, val_ids = ids[:val_cut], ids[val_cut:]
    val_text = tok.decode(val_ids[:VAL_SCORE_TOKENS])
    print(f"train {len(train_ids):,} / val {len(val_ids):,} tokens "
          f"({len(val_text.encode()):,} bytes scored)", flush=True)

    results = []
    for variant in default_variants():
        r = run_arm(variant, train_ids=train_ids, val_ids=val_ids, steps=STEPS,
                    eval_every=max(10, STEPS // 3), tokenizer=tok,
                    val_text=val_text)
        if r.status == "ok":
            print(f"{r.name:14s} {r.seconds:6.1f}s  bpb={r.val_bits_per_byte}  "
                  f"loss {r.train_loss_first:.3f}->{r.train_loss_last:.3f}  "
                  f"clip={r.clip_fraction:.2f}  "
                  f"resid {r.resid_growth_before:.2f}->{r.resid_growth_after:.2f}",
                  flush=True)
        else:
            print(f"{r.name:14s} FAILED: {r.error}", flush=True)
        results.append(r)

    path = write_results(results, "experiments/screening.json",
                         corpus_version=cv.version,
                         extra={"steps": STEPS,
                                "val_tokens": len(val_ids),
                                "val_scored_tokens_cap": VAL_SCORE_TOKENS,
                                "train_tokens": len(train_ids),
                                "n_params": 112560})
    print("wrote", path, flush=True)

    data = json.loads(path.read_text())
    for row in data["comparison"]["rows"]:
        print(f"  {row['name']:14s} bpb={row['val_bits_per_byte']:.4f} "
              f"delta={row['delta_vs_baseline']}", flush=True)
    print("failed:", data["comparison"]["failed_arms"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

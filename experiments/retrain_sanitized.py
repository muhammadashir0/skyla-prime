"""Train a fresh checkpoint on the sanitized corpus, from random initialisation.

The v0.1 checkpoint is permanently marked as having been trained on a corpus
that contained a staging credential value (see
`checkpoints/v0.1/DO_NOT_DISTRIBUTE.json`). This produces the replacement.

Guarantees, each checked rather than asserted:

  * the corpus is the frozen snapshot `v2-65079d9e8791`, not the live tree;
  * that snapshot is scanned for the known credential value before training
    starts, and the run aborts if it is present;
  * the resulting checkpoint carries its own provenance record naming the
    corpus version, text hash and sanitization check.

It does NOT make v0.2 good. 80 steps is 0.12 epochs; the expected held-out
result is indistinguishable from v0.1. This exists so that the next campaign
has a clean starting point and so that "sanitized" is a claim with evidence
behind it rather than a habit of speech.

Run:  python experiments/retrain_sanitized.py [--steps N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from freeze_corpus import load as load_corpus  # noqa: E402
from skyla.prime.corpus_policy import known_secret_scan  # noqa: E402
from skyla.prime.model import PrimeConfig, params_fingerprint  # noqa: E402
from skyla.prime.tokenizer import train_bpe  # noqa: E402
from skyla.prime.train import TrainConfig, train  # noqa: E402

# One directory per (steps, seed) so a re-run can never overwrite the record of
# an earlier checkpoint. Overwriting would make PROVENANCE.json describe weights
# it was not written for -- which happened once during this milestone.
def _out_dir(steps: int, seed: int) -> Path:
    return ROOT / "checkpoints" / f"v0.2-sanitized-{steps}steps-s{seed}"


def known_values() -> list[str]:
    """Recover the credential literal from git history, in memory only."""
    blob = subprocess.run(
        ["git", "log", "--all", "-p", "--", "STAGING_ACCEPTANCE_REPORT.md"],
        capture_output=True, text=True, cwd=ROOT).stdout
    return sorted({m for m in re.findall(
        r"SKYLA_ADMIN_PASSWORD\s*[=:]\s*[\"'`]([^\"'`\n]{6,})[\"'`]", blob)})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=80)
    ap.add_argument("--seed", type=int, default=1337)
    args = ap.parse_args()

    text, meta = load_corpus()
    print(f"corpus      {meta['corpus_version']}  ({meta['n_docs']} docs)")
    print(f"text sha256 {meta['text_sha256'][:32]}...")

    vals = known_values()
    if not vals:
        print("ABORT: could not recover the known value, so cannot prove absence")
        return 2
    hits = known_secret_scan(text, vals)
    print(f"known-secret scan: {len(hits)} hits "
          f"({'CLEAN' if not hits else 'CONTAMINATED - ABORTING'})")
    if hits:
        return 1

    tok = train_bpe(text, 512)
    ids = tok.encode(text)
    # The split MUST match experiments/canonical_eval.py exactly (90/95/100).
    # An earlier revision used 92/8, which trained on the first 2% of the
    # canonical val region and validated on the whole canonical test region.
    # That is the exact leak this milestone is supposed to be eliminating, and
    # it was introduced by the script meant to fix it.
    cut_train = int(len(ids) * 0.90)
    cut_val = int(len(ids) * 0.95)
    train_ids, val_ids = ids[:cut_train], ids[cut_train:cut_val]

    cfg = PrimeConfig(vocab_size=512, n_layer=3, n_head=4, n_embd=48,
                      block_size=64)
    tc = TrainConfig(steps=args.steps, batch_size=2, lr=3e-3, warmup=6,
                     seed=args.seed, eval_every=max(10, args.steps // 2),
                     log_every=1000)

    out = _out_dir(args.steps, args.seed)
    if (out / "PROVENANCE.json").exists():
        print(f"ABORT: {out.relative_to(ROOT)} already exists; refusing to "
              f"overwrite a recorded checkpoint")
        return 3
    started = time.perf_counter()
    print(f"training    {args.steps} steps, seed {args.seed}")
    print(f"output      {out.relative_to(ROOT)}")
    res = train(cfg, train_ids, val_ids, tc, out_dir=out, verbose=True,
                require_manifest=False)  # pre-foundation experiment; see PROVENANCE.json
    elapsed = time.perf_counter() - started

    params_path = out / "params.json"
    prov = {
        "checkpoint": out.name,
        "purpose": "clean replacement for the contaminated v0.1 checkpoint",
        "corpus_version": meta["corpus_version"],
        "corpus_text_sha256": meta["text_sha256"],
        "corpus_documents": meta["n_docs"],
        "known_secret_scan_hits": 0,
        "sanitization_verified": True,
        "steps": args.steps,
        "seed": args.seed,
        "optimizer_updates": sum(1 for h in res["history"] if h["lr"] > 0),
        "schedule": "linear warmup then cosine decay, denominator steps+1-warmup",
        "split": "train [0, 90%) / val [90%, 95%) / test [95%, 100%) — "
                 "identical to experiments/canonical_eval.py",
        "trained_on_canonical_val_or_test": False,
        "fingerprint": res["fingerprint"],
        "params_sha256": hashlib.sha256(params_path.read_bytes()).hexdigest(),
        "elapsed_s": round(elapsed, 1),
        # NOTE: train.py records "val_bpb" from evaluate(...)["bits_per_token"],
        # which is bits per *token*, not per byte. Stored under an honest name so
        # it cannot be compared to the canonical bits/byte figure by mistake.
        "val_bits_per_token": res["history"][-1].get("val_bpb"),
        "val_loss_nats_per_token": res["history"][-1].get("val_loss"),
        "not_a_performance_claim": (
            "Trained at 0.12 epochs. Expected held-out performance is "
            "indistinguishable from v0.1. Do not cite this as an improvement."),
    }
    (out / "PROVENANCE.json").write_text(json.dumps(prov, indent=2) + "\n")

    print()
    for k in ("optimizer_updates", "steps", "fingerprint", "params_sha256",
              "val_bits_per_token", "val_loss_nats_per_token"):
        v = prov[k]
        print(f"  {k:20s} {v}")
    print(f"\nwrote {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

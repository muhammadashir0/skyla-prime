"""Run the M14 training experiment.

Bounded by construction: the step count is fixed, wall clock and RSS are checked
every evaluation, and the process exits and reports rather than running longer.

    python tools/m14_train.py --steps 600 --out checkpoints/m14-v1
"""
from __future__ import annotations

import argparse
import hashlib
import json
import resource
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native.model import NativeModel
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train import (SGD, TrainConfig, evaluate, save_checkpoint, train)

MANIFEST = Path("skyla/native/manifests/m14-split-v1.json")
VOCAB = Path("skyla/native/manifests/nvtok-v1.json")

WALL_LIMIT_S = 5 * 3600
RSS_LIMIT_MB = 2500


def rss_mb() -> float:
    # ru_maxrss is KiB on Linux.
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=600)
    ap.add_argument("--out", default="checkpoints/m14-native-v1")
    ap.add_argument("--seed", type=int, default=1337)
    ap.add_argument("--lr", type=float, default=0.05)
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--ctx", type=int, default=128)
    ap.add_argument("--d-model", type=int, default=64)
    ap.add_argument("--n-layer", type=int, default=3)
    ap.add_argument("--warmup", type=int, default=100)
    ap.add_argument("--eval-every", type=int, default=50)
    ap.add_argument("--resume", default=None)
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    manifest = D.SplitManifest.load(MANIFEST)
    docs, corpus_fp = D.load_documents(manifest.corpus_fingerprint)
    D.verify_manifest(manifest, docs)
    by_id = {d.doc_id: d for d in docs}

    def text_of(split: str) -> str:
        return "\n".join(by_id[i].text for i in manifest.split_docs(split))

    tokenizer = NativeTokenizer.load(VOCAB)
    train_text = text_of("train")
    val_text = text_of("val")
    train_ids = tokenizer.encode(train_text)
    val_ids = tokenizer.encode(val_text)
    print(f"train tokens {len(train_ids):,}  val tokens {len(val_ids):,}")
    print(f"vocab fp {tokenizer.fingerprint()}")
    print(f"split fp {manifest.fingerprint()}")

    cfg = TrainConfig(vocab_size=tokenizer.vocab_size, d_model=args.d_model,
                      n_layer=args.n_layer, ctx=args.ctx, seed=args.seed,
                      batch_size=args.batch_size, steps=args.steps,
                      lr=args.lr, warmup=args.warmup,
                      eval_every=args.eval_every)

    model = NativeModel(vocab_size=cfg.vocab_size, d_model=cfg.d_model,
                        n_layer=cfg.n_layer, ctx=cfg.ctx, seed=cfg.seed)
    print(f"parameters {model.n_params():,}")

    t0 = time.perf_counter()
    seed_history: list[dict] = []
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    opt = SGD(model, lr=cfg.lr, momentum=cfg.momentum,
              nesterov=cfg.nesterov, weight_decay=cfg.weight_decay)
    result = train(model, train_ids, cfg, val_ids=val_ids,
                   history=seed_history,
                   opt=opt, log=lambda m: (print(m, flush=True), _guard(t0)))
    # train() copies the list it is given, so the returned result is the
    # authoritative history; the seeded object stays empty. Use the result.
    history = result["history"]

    val = evaluate(model, val_ids, cfg.ctx, max_batches=20,
                   batch_size=cfg.batch_size, seed=cfg.seed)
    digest = save_checkpoint(out / "params.json", model, opt, cfg,
                             result["steps"], history,
                             extra={"corpus_fingerprint": corpus_fp,
                                    "split_fingerprint": manifest.fingerprint(),
                                    "vocab_fingerprint": tokenizer.fingerprint(),
                                    "started_at": started_at,
                                    "wall_s": round(result["duration_s"], 1)})

    meta = {
        "corpus_fingerprint": corpus_fp,
        "split_fingerprint": manifest.fingerprint(),
        "vocab_fingerprint": tokenizer.fingerprint(),
        "config": cfg.__dict__,
        "config_fingerprint": cfg.fingerprint(),
        "parameters": model.n_params(),
        "train_tokens": len(train_ids),
        "val_tokens": len(val_ids),
        "steps": result["steps"],
        "duration_s": round(result["duration_s"], 1),
        "peak_rss_mb": round(rss_mb(), 1),
        "final_train_loss": result["final_loss"],
        "val_loss": val["loss"],
        "val_bits_per_token": val["bits_per_token"],
        "weights_sha256": digest,
        "started_at": started_at,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    (out / "run.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(json.dumps({k: meta[k] for k in
                      ("steps", "duration_s", "val_loss", "weights_sha256")},
                     indent=1))
    return 0


def _guard(t0: float) -> None:
    if time.perf_counter() - t0 > WALL_LIMIT_S:
        raise SystemExit(f"wall clock limit {WALL_LIMIT_S}s exceeded; aborting")
    if rss_mb() > RSS_LIMIT_MB:
        raise SystemExit(f"RSS limit {RSS_LIMIT_MB}MB exceeded; aborting")


if __name__ == "__main__":
    raise SystemExit(main())

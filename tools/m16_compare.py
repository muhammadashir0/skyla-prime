"""M16 Stage 2: representation comparison under EQUAL ORIGINAL-TEXT EXPOSURE.

The fairness problem this tool exists to solve
----------------------------------------------
Comparing tokenizers at an equal *token* budget is meaningless: the reference
tokenizer spends 1.12 bytes of Chinese per token and the SPM tokenizer spends
1.02, so the same 2M tokens means a different amount of text. The comparison here
fixes the amount of **original UTF-8 text** each model sees, and lets the token
count, step count and compute fall out of the representation.

Design
------
For a given (tokenizer, seed) pair:
  1. Take the train split once, as text.
  2. Truncate it to EXPOSURE_BYTES on a UTF-8 character boundary. Identical bytes
     for every tokenizer, so data order and content are controlled.
  3. Encode with that tokenizer. Token count differs by design.
  4. Train on that token stream for exactly one pass (the stream is consumed in
     order, so exposure is the truncated text and nothing else).
  5. Record tokens, steps, original bytes, compute, wall clock, parameters split
     into embedding and non-embedding.

Regime B (equal compute) is NOT run. At ~4.5K tok/s in the reference
configuration, an equal-compute comparison that spanned the token-count range
these tokenizers produce would take longer than the remaining milestone budget,
and §7 of the brief requires stopping rather than forcing a run. That limitation
is reported instead of hidden.

Usage:
    python tools/m16_compare.py --tokenizer nvtok-v1 --seed 1
    python tools/m16_compare.py --all --seeds 1,2,3
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native import kernel as K
from skyla.native.kernel import NativeKernel
from skyla.native.spm_bpe import MultilingualBPE
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train_kernel import (RunSpec, evaluate, init_kernel_weights,
                                       save_weights, train)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "skyla/native/manifests/m14-split-v1.json"
OUT = ROOT / "benchmarks/m16/runs"
TOKENIZERS = {
    "nvtok-v1": ROOT / "skyla/native/manifests/nvtok-v1.json",
    "nvspm-v1-1024": ROOT / "skyla/native/manifests/nvspm-v1-1024.json",
    "nvspm-v1-1536": ROOT / "skyla/native/manifests/nvspm-v1-1536.json",
    "nvspm-q50-1024": ROOT / "skyla/native/manifests/nvspm-q50-1024.json",
}
# Architecture is held at the M15 reference for every arm: d=64, L=3, T=128.
# Only V follows the tokenizer, so the parameter difference is exactly and only
# the embedding/head rows the brief says must be made visible.
ARCH = dict(d=64, L=3, T=128)
EXPOSURE_BYTES = 3_000_000


def load_tokizer(name: str):
    path = TOKENIZERS[name]
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("schema") == "skyla-m16-spm-v1":
        return MultilingualBPE.load(path)
    return NativeTokenizer.load(path)


def utf8_slice(text: str, n_bytes: int) -> str:
    """First ``n_bytes`` of UTF-8, cut on a character boundary."""
    b = text.encode("utf-8")[:n_bytes]
    while b:
        try:
            return b.decode("utf-8")
        except UnicodeDecodeError:
            b = b[:-1]
    return ""


def param_split(V: int) -> dict:
    d, L, T = ARCH["d"], ARCH["L"], ARCH["T"]
    emb = V * d + V          # tok_emb + Whead + bhead rows
    tot = K.total_params(V, d, L, T)
    return {"vocab_size": V, "total": tot, "embedding": emb,
            "non_embedding": tot - emb}


def run(tokenizer: str, seed: int, exposure_bytes: int = EXPOSURE_BYTES) -> dict:
    docs, corpus_fp = D.load_documents()
    manifest = D.SplitManifest.load(MANIFEST)
    by = {x.doc_id: x for x in docs}
    tok = load_tokizer(tokenizer)
    V = tok.vocab_size

    full = "\n".join(by[i].text for i in manifest.split_docs("train"))
    text = utf8_slice(full, exposure_bytes)
    ids = tok.encode(text)
    n_bytes = len(text.encode("utf-8"))

    T = ARCH["T"]
    batch = 8
    per_step = batch * T
    steps = max(1, len(ids) // per_step)
    used = steps * per_step          # tokens actually consumed by whole steps

    run_id = f"{tokenizer}-s{seed}"
    d = OUT / run_id
    d.mkdir(parents=True, exist_ok=True)
    print(f"[{run_id}] V={V} bytes={n_bytes:,} tokens={len(ids):,} "
          f"steps={steps} (consumes {used:,} tok)", flush=True)

    m = NativeKernel(V=V, d=ARCH["d"], L=ARCH["L"], T=T)
    init_kernel_weights(m, seed=seed)
    spec = RunSpec(model_id=run_id, seed=seed, steps=steps, batch_size=batch,
                   ctx=T, lr=0.05, warmup=max(1, int(steps * 0.02)),
                   schedule="cosine", min_lr_ratio=0.1, momentum=0.9, clip=1.0,
                   eval_every=max(1, steps // 8), eval_batches=10,
                   dataset="m14-split-v1 train, truncated to exposure bytes",
                   split_fingerprint=manifest.fingerprint(),
                   tokenizer_fingerprint=tok.fingerprint(),
                   notes="M16 regime A: equal original-text exposure")

    val_ids = tok.encode("\n".join(by[i].text for i in manifest.split_docs("val")))
    t0 = time.time()
    hist = train(m, ids, val_ids, spec)
    dur = time.time() - t0

    val_loss = evaluate(m, val_ids, T, 20)

    rec = {
        "run_id": run_id, "tokenizer": tokenizer, "seed": seed,
        "tokenizer_fingerprint": tok.fingerprint(),
        "vocab_size": V,
        "parameters": param_split(V),
        "architecture": dict(ARCH),
        "data": {"corpus_fingerprint": corpus_fp,
                 "split_fingerprint": manifest.fingerprint(),
                 "exposure_bytes": n_bytes,
                 "train_text_sha256": __import__("hashlib").sha256(
                     text.encode()).hexdigest(),
                 "regime": "A: equal original-text exposure"},
        "training": {"tokens_in_stream": len(ids), "tokens_consumed": used,
                     "steps": steps, "batch_size": batch, "ctx": T,
                     "optimizer_updates": steps,
                     "epochs": 1.0,
                     "lr": 0.05, "schedule": "cosine"},
        "compute": {"wall_clock_s": round(dur, 1),
                    "tokens_per_s": round(used / dur, 1),
                    "token_positions_processed": used},
        "eval": {"val_loss": val_loss},
        "final_weights_sha256": save_weights(d / "final.json", m,
                                             {"run_id": run_id, "seed": seed,
                                              "tokenizer": tokenizer})["weights_sha256"],
        "history": hist,
    }
    (d / "run.json").write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    print(f"[{run_id}] done in {dur/60:.1f} min, val_loss={rec['eval']['val_loss']:.4f}",
          flush=True)
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tokenizer", default=None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--exposure-bytes", type=int, default=EXPOSURE_BYTES)
    args = ap.parse_args()

    seeds = [int(s) for s in args.seeds.split(",") if s]
    names = list(TOKENIZERS) if args.all else [args.tokenizer]
    for name in names:
        if name not in TOKENIZERS:
            print(f"unknown tokenizer {name}")
            return 2
        for s in seeds:
            run(name, s, args.exposure_bytes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Final evaluation of an M14 checkpoint against the pre-registered protocol.

This script is meant to be run **once** after training. It:

1. loads the checkpoint and verifies its weight hash;
2. tokenises the held-out test split (the only place in the project that does so);
3. scores the model on val and test;
4. recomputes every baseline on the same text;
5. writes ``benchmarks/m14/eval.json`` and a human-readable summary.

It refuses to run twice unless ``--overwrite`` is passed, because the protocol
says the test set is evaluated once. Refusing is the point: a second run is how a
test number quietly becomes a tuning signal.

It also refuses to run if the checkpoint's recorded split fingerprint does not
match the current manifest, because a model evaluated on a different split than it
was trained on produces a number that means nothing.
"""
from __future__ import annotations

import argparse
import json
import math
import resource
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native.baselines import evaluate_baselines, score_by_bytes
from skyla.native.generate import generate, generate_greedy
from skyla.native.model import NativeModel
from skyla.native.registry import ModelRegistry
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train import bits_per_byte, evaluate, load_checkpoint

MANIFEST = Path("skyla/native/manifests/m14-split-v1.json")
VOCAB = Path("skyla/native/manifests/nvtok-v1.json")
OUT = Path("benchmarks/m14/eval.json")

# Fixed before training, per M14_EXPERIMENT_PROTOCOL.md §11.
PROMPTS = [
    "The cell membrane is composed of",
    "In the third chapter we considered the nature of",
    "def binary_search(items, target):",
    "The quick brown fox",
    "Euclid proves that the angles of a triangle",
    "qqq zzz 1234 !!!",
]


def rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", default="checkpoints/m14-native-v1/params.json")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--samples-per-prompt", type=int, default=3)
    args = ap.parse_args()

    if OUT.exists() and not args.overwrite:
        print(f"{OUT} exists. The test protocol permits one evaluation.\n"
              f"Pass --overwrite only if you are deliberately re-running it, and "
              f"record that decision in the report.")
        return 1

    ckpt = Path(args.checkpoint)
    t_start = time.perf_counter()

    model, _opt, cfg, step, history, meta = load_checkpoint(ckpt)
    tokenizer = NativeTokenizer.load(VOCAB)
    print(f"checkpoint {ckpt}  step {step}  params {model.n_params():,}")
    print(f"weights sha256 {meta['weights_sha256'][:16]}")

    manifest = D.SplitManifest.load(MANIFEST)
    docs, corpus_fp = D.load_documents(manifest.corpus_fingerprint)
    D.verify_manifest(manifest, docs)

    extra = meta.get("extra", {})
    if extra.get("split_fingerprint") and \
            extra["split_fingerprint"] != manifest.fingerprint():
        print("REFUSING: checkpoint was trained on a different split manifest")
        return 2
    if extra.get("vocab_fingerprint") and \
            extra["vocab_fingerprint"] != tokenizer.fingerprint():
        print("REFUSING: checkpoint was trained with a different tokenizer")
        return 2

    by_id = {d.doc_id: d for d in docs}
    text = {s: "\n".join(by_id[i].text for i in manifest.split_docs(s))
            for s in ("train", "val", "test")}

    n_bytes = {s: len(t.encode("utf-8")) for s, t in text.items()}
    ids = {s: tokenizer.encode(t) for s, t in text.items()}
    bpt = {s: n_bytes[s] / len(ids[s]) for s in ids}

    print(f"bytes: train {n_bytes['train']:,}  val {n_bytes['val']:,}  "
          f"test {n_bytes['test']:,}")
    print(f"tokens: train {len(ids['train']):,}  val {len(ids['val']):,}  "
          f"test {len(ids['test']):,}")

    results: dict = {
        "checkpoint": str(ckpt),
        "weights_sha256": meta["weights_sha256"],
        "step": step,
        "parameters": model.n_params(),
        "config": cfg.__dict__,
        "corpus_fingerprint": corpus_fp,
        "split_fingerprint": manifest.fingerprint(),
        "vocab_fingerprint": tokenizer.fingerprint(),
        "sizes": {s: {"bytes": n_bytes[s], "tokens": len(ids[s]),
                      "bytes_per_token": bpt[s]} for s in ids},
        "model": {},
        "baselines": {},
    }

    # --- model on val and test (one pass each)
    for split in ("val", "test"):
        t0 = time.perf_counter()
        ev = evaluate(model, ids[split], cfg.ctx, max_batches=10**6,
                      batch_size=cfg.batch_size, seed=cfg.seed)
        dt = time.perf_counter() - t0
        bpb_empirical = bits_per_byte(ev["loss"], bpt[split])
        results["model"][split] = {
            "loss_per_token": ev["loss"],
            "bits_per_token": ev["bits_per_token"],
            "bits_per_byte": bpb_empirical,
            "perplexity_per_token": math.exp(ev["loss"]),
            "tokens_evaluated": ev["tokens"],
            "eval_seconds": round(dt, 1),
            "tokens_per_second": round(ev["tokens"] / dt, 2),
        }
        print(f"  {split}: loss {ev['loss']:.4f}  "
              f"bpt {ev['bits_per_token']:.4f}  bpb {bpb_empirical:.4f}")

    # --- baselines on the same text
    for split in ("val", "test"):
        t0 = time.perf_counter()
        b = evaluate_baselines(text["train"], text[split], tokenizer)
        results["baselines"][split] = b
        print(f"  baselines for {split} [{time.perf_counter() - t0:.0f}s]")

    # --- generation, all samples kept
    samples = []
    for prompt in PROMPTS:
        entry = {"prompt": prompt, "samples": []}
        for label, kwargs in (
                ("greedy", dict(temperature=0.0, top_k=None)),
                ("t=0.8 k=40", dict(temperature=0.8, top_k=40, seed=1)),
                ("t=1.0 k=40", dict(temperature=1.0, top_k=40, seed=2)),
        ):
            r = generate(model, tokenizer, prompt, max_new_tokens=120,
                         stop_at_eos=False, **kwargs)
            entry["samples"].append({"setting": label, "text": r["text"],
                                     "diagnostics": r["diagnostics"]})
        samples.append(entry)
        print(f"  sampled: {prompt[:40]!r}")
    results["generation"] = samples

    results["timing"] = {
        "total_seconds": round(time.perf_counter() - t_start, 1),
        "peak_rss_mb": round(rss_mb(), 1),
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    print(f"\nwrote {OUT}")

    # --- register the evaluated checkpoint
    reg = ModelRegistry("skyla/native/checkpoints/registry.json")
    if meta["weights_sha256"] not in reg.records:
        print("note: checkpoint not in registry; register it with tools/m14_register.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

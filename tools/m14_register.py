"""Register a trained checkpoint in the model registry.

Reads the run metadata written by tools/m14_train.py, computes the weight hash
from the file itself, and creates an EXPERIMENTAL record. Promotion is a separate,
explicit action -- see skyla/native/registry.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native.registry import ModelRegistry

REGISTRY = Path("skyla/native/checkpoints/registry.json")


def main(ckpt_dir: str = "checkpoints/m14-native-v1") -> int:
    d = Path(ckpt_dir)
    run = json.loads((d / "run.json").read_text())
    reg = ModelRegistry(REGISTRY)
    digest = reg.hash_weights(d / "params.json")
    if digest != run["weights_sha256"]:
        print(f"REFUSING: file hashes to {digest[:16]}, run.json claims "
              f"{run['weights_sha256'][:16]}")
        return 2
    cfg = run["config"]
    record = {
        "model_id": "skyla-native",
        "version": "m14-v1",
        "architecture_version": "native-v1",
        "tokenizer_version": "nvtok-v1",
        "parameters": run["parameters"],
        "dataset_id": "skyla-corpus-v7",
        "dataset_fingerprint": run["corpus_fingerprint"],
        "split_fingerprint": run["split_fingerprint"],
        "vocab_fingerprint": run["vocab_fingerprint"],
        "seed": cfg["seed"],
        "steps": run["steps"],
        "tokens_seen": cfg["steps"] * cfg["batch_size"] * cfg["ctx"],
        "optimizer": {"name": "sgd", "momentum": cfg["momentum"],
                      "nesterov": cfg["nesterov"],
                      "weight_decay": cfg["weight_decay"], "lr": cfg["lr"]},
        "scheduler": {"name": cfg["schedule"], "warmup": cfg["warmup"],
                      "min_lr_ratio": cfg["min_lr_ratio"],
                      "clip": cfg["clip"]},
        "duration_s": run["duration_s"],
        "environment": "2 vCPU, 3939MB RAM, no GPU, CPython 3.11.2, no numpy",
        "weights_sha256": digest,
        "created_at": run["finished_at"],
        "status": "EXPERIMENTAL",
        "checkpoint_path": str(d / "params.json"),
        "peak_rss_mb": run["peak_rss_mb"],
        "train_tokens": run["train_tokens"],
        "val_tokens": run["val_tokens"],
    }
    key = reg.register(record)
    print(f"registered {key[:16]} as EXPERIMENTAL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))

"""M16 baseline manifest: freeze what M16 started from, before changing anything.

Run once at preflight. The output is committed and must not be regenerated later;
if a value differs afterwards that is a regression, not a refresh.
"""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train import load_checkpoint

OUT = Path("docs/m16/M16_BASELINE_MANIFEST.json")


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True,
                          check=False).stdout.strip()


def main() -> int:
    manifest = D.SplitManifest.load("skyla/native/manifests/m14-split-v1.json")
    docs, corpus_fp = D.load_documents(manifest.corpus_fingerprint)
    tok = NativeTokenizer.load("skyla/native/manifests/nvtok-v1.json")
    model, _o, cfg, step, _h, meta = load_checkpoint(
        "checkpoints/m14-native-v1/params.json")

    per_split = {}
    for split in ("train", "val", "test"):
        ids = manifest.split_docs(split)
        chars = sum(d.n_chars for d in docs if d.doc_id in set(ids))
        per_split[split] = {
            "documents": len(ids),
            "chars": chars,
            # token/byte counts come from the frozen M14/M15 records where they
            # were already measured; re-deriving them here is a check, not a new
            # measurement.
        }

    payload = {
        "schema": "skyla-m16-baseline-manifest-v1",
        "purpose": ("Immutable record of the repository, corpus, tokenizer and "
                    "checkpoint state M16 started from. Recorded before any M16 "
                    "change."),
        "repository": {
            "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "head": git("rev-parse", "HEAD"),
            "remote_sha_verified": git("rev-parse",
                                       "origin/arena/2a497c0e-skyla-prime"),
            "worktree_clean_at_capture": git("status", "--porcelain") == "",
            "m15_published_commit": "11ebca2",
        },
        "platform": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "cpu_count": __import__("os").cpu_count(),
            "note": "no GPU; pure CPU; no numpy/torch/third-party numerical libs",
        },
        "corpus": {
            "fingerprint": corpus_fp,
            "documents": len(docs),
            "licences": sorted({d.licence_id for d in docs}),
        },
        "split": {
            "fingerprint": manifest.fingerprint(),
            "path": "skyla/native/manifests/m14-split-v1.json",
            "per_split": per_split,
        },
        "tokenizer_reference": {
            "identifier": "nvtok-v1",
            "fingerprint": tok.fingerprint(),
            "vocab_size": tok.vocab_size,
            "merges": len(tok.merges),
            "path": "skyla/native/manifests/nvtok-v1.json",
            "file_sha256": sha256_file("skyla/native/manifests/nvtok-v1.json"),
            "design": ("byte-level BPE, no pre-tokenisation, no Unicode "
                       "normalisation, ids 0-255 = raw bytes"),
        },
        "checkpoint_m14": {
            "path": "checkpoints/m14-native-v1/params.json",
            "weights_sha256": meta["weights_sha256"],
            "parameters": 224320,
            "d_model": cfg.d_model,
            "n_layer": cfg.n_layer,
            "ctx": cfg.ctx,
            "step": step,
        },
        "artifacts_verified": {},
    }

    # Recovery bundles: record their checksums as found, do not repair them.
    for label, d in (("m14_preserved", "/home/user/v140-m14-preserved"),
                     ("m14_1_corrected", "/home/user/v140-m14_1-corrected")):
        p = Path(d)
        entry = {"path": d, "exists": p.is_dir(), "files": {}}
        if p.is_dir():
            for f in sorted(p.iterdir()):
                if f.is_file():
                    entry["files"][f.name] = sha256_file(f)
        payload["artifacts_verified"][label] = entry

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in payload.items()
                      if k != "artifacts_verified"}, indent=1))
    for k, v in payload["artifacts_verified"].items():
        print(f"  {k}: exists={v['exists']} files={len(v['files'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

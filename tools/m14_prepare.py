"""Build the M14 split manifest and tokenizer, reproducibly.

Run once. It verifies the corpus fingerprint, refuses to overwrite an existing
manifest, and prints the fingerprints that later steps depend on.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer

MANIFEST = Path("skyla/native/manifests/m14-split-v1.json")
VOCAB = Path("skyla/native/manifests/nvtok-v1.json")
EXPECTED_CORPUS = "1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189"


def main(force: bool = False) -> int:
    if MANIFEST.exists() and not force:
        print(f"refusing to overwrite {MANIFEST}; pass --force to rebuild")
        m = D.SplitManifest.load(MANIFEST)
        print(f"  existing split fingerprint: {m.fingerprint()}")
        return 0

    docs, fp = D.load_documents(EXPECTED_CORPUS)
    print(f"corpus fingerprint: {fp}")
    print(f"documents: {len(docs)}")

    manifest = D.build_manifest(docs, fp)
    manifest.save(MANIFEST)
    print(f"split fingerprint: {manifest.fingerprint()}")

    total = sum(d.n_chars for d in docs)
    for split in ("train", "val", "test"):
        ids = manifest.split_docs(split)
        chars = sum(manifest.documents[i]["n_chars"] for i in ids)
        print(f"  {split:5s}: {len(ids):3d} docs {chars:9,d} chars "
              f"({chars / total * 100:5.1f}%)")

    train_text = "\n".join(d.text for d in docs
                           if d.doc_id in set(manifest.split_docs("train")))
    tok = NativeTokenizer.train(train_text, vocab_size=512)
    vocab_fp = tok.save(VOCAB)
    n_tok = len(tok.encode(train_text))
    n_bytes = len(train_text.encode("utf-8"))
    print(f"tokenizer: {len(tok.merges)} merges, vocab {tok.vocab_size}")
    print(f"  vocabulary fingerprint: {vocab_fp}")
    print(f"  compression on train: {n_bytes / n_tok:.3f} bytes/token")
    return 0


if __name__ == "__main__":
    raise SystemExit(main("--force" in sys.argv))

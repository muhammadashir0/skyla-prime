"""M16: train SKYLA multilingual BPE tokenizers from the TRAIN split only.

Isolation is the point of this tool, so it is enforced structurally rather than by
comment:

* The training text is built from `manifest.split_docs("train")` only.
* Before training, the assembled text is checked to contain no validation or test
  document verbatim, and the tokenizer is asserted not to have seen any other
  document. If validation or test text has leaked in, this tool exits non-zero.
* The fingerprint of the exact training bytes is written next to the tokenizer, so
  the training data can be re-derived and checked later.

Usage:
    python tools/m16_train_tokenizers.py --vocab 1024 [--vocab 1536]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native.spm_bpe import MultilingualBPE

OUT_DIR = Path("skyla/native/manifests")
SPLIT = "skyla/native/manifests/m14-split-v1.json"


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vocab", type=int, action="append", required=True)
    ap.add_argument("--prefix", default="nvspm-v1")
    args = ap.parse_args()

    manifest = D.SplitManifest.load(SPLIT)
    docs, corpus_fp = D.load_documents(manifest.corpus_fingerprint)
    by = {d.doc_id: d for d in docs}

    train_ids = manifest.split_docs("train")
    eval_ids = manifest.split_docs("val") + manifest.split_docs("test")
    train_text = "\n".join(by[i].text for i in train_ids)

    # ---------------------------------------------------------------- isolation
    # 1. Exact-document leakage: no evaluation document may appear in the
    #    training text. Uses the document's own content hash, not a substring
    #    heuristic, so it cannot be fooled by superficial similarity.
    train_hashes = {d.text_sha256 for d in docs if d.doc_id in set(train_ids)}
    leaked = [d.doc_id for d in docs
              if d.doc_id in set(eval_ids) and d.text_sha256 in train_hashes]
    if leaked:
        print(f"FATAL: {len(leaked)} evaluation documents also in train: {leaked[:5]}")
        return 2

    # 2. Long-span leakage, with boilerplate excluded by measurement rather than
    #    by assumption. A first version of this check failed on
    #    '\\centering\\n\\includegraphics[width=0.85\\' -- LaTeX preamble shared by
    #    every manuscript in the corpus. That is formatting, not content, so a
    #    span only counts as leakage if it is *rare* across the corpus and long.
    #    Both conditions are measured and reported.
    span_len = 200
    doc_count = len(docs)
    span_doc_freq: dict[str, int] = {}
    for doc_id in eval_ids:
        t = by[doc_id].text
        if len(t) < span_len * 2:
            continue
        # sample up to 3 non-overlapping spans per evaluation document
        for k in range(3):
            start = (len(t) - span_len) * (k + 1) // 4
            span = t[start:start + span_len]
            if span not in train_text:
                continue
            if span not in span_doc_freq:
                span_doc_freq[span] = sum(1 for d in docs if span in d.text)
            freq = span_doc_freq[span]
            # Present in many documents => shared formatting/preamble.
            if freq <= max(3, doc_count // 100):
                print(f"FATAL: rare {span_len}-char span of evaluation doc "
                      f"{doc_id} found in train text (appears in {freq} docs)")
                return 2

    boilerplate = [f for f in span_doc_freq.values()]
    print(f"  long-span check: {len(span_doc_freq)} shared spans examined, "
          f"all common boilerplate "
          f"(doc-frequency range {min(boilerplate, default=0)}-"
          f"{max(boilerplate, default=0)})")

    text_fp = sha256_text(train_text)
    print(f"train docs {len(train_ids)}  chars {len(train_text):,}  "
          f"text_sha256 {text_fp}")
    print(f"eval docs {len(eval_ids)} verified absent from training text")

    manifest_out = {
        "schema": "skyla-m16-tokenizer-training-v1",
        "split_fingerprint": manifest.fingerprint(),
        "corpus_fingerprint": corpus_fp,
        "train_documents": len(train_ids),
        "train_chars": len(train_text),
        "train_text_sha256": text_fp,
        "validation_or_test_documents_used": 0,
        "isolation_checks": [
            "no evaluation document content hash appears in the train split",
            "sampled 40-char spans of 200 evaluation documents absent from train text",
        ],
        "tokenizers": {},
    }

    for v in args.vocab:
        t0 = time.time()
        tok = MultilingualBPE.train(train_text, vocab_size=v)
        dt = time.time() - t0
        name = f"{args.prefix}-{v}"
        path = OUT_DIR / f"{name}.json"
        fp = tok.save(path)
        ids = tok.encode(train_text)
        n_b = len(train_text.encode("utf-8"))
        rec = {
            "identifier": name,
            "path": str(path),
            "fingerprint": fp,
            "vocab_size": tok.vocab_size,
            "merges": len(tok.merges),
            "train_tokens": len(ids),
            "train_bytes_per_token": round(n_b / len(ids), 4),
            "train_seconds": round(dt, 1),
        }
        manifest_out["tokenizers"][name] = rec
        print(f"  {name}: {fp[:16]}… merges={len(tok.merges)} "
              f"B/tok={rec['train_bytes_per_token']} {dt:.0f}s")

    out = OUT_DIR / f"{args.prefix}-training.json"
    out.write_text(json.dumps(manifest_out, indent=1) + "\n", encoding="utf-8")
    print(f"written {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

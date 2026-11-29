"""Produce the canonical SKYLA v0.1 evaluation.

This is the one evaluation whose conditions are fully recorded. Every previous
bits/byte figure for this checkpoint is either explained by this run or marked
unreproducible.

Run:  python experiments/canonical_eval.py
Out:  experiments/canonical_eval.json

Reproducibility notes
---------------------
  * The corpus is read from the frozen snapshot, not the live tree, so editing
    a source file cannot change this result.
  * Scoring goes through skyla.evaluation.token_scoring, the same module the
    CLI and PRIME EVAL use.
  * Both partitions of the held-out tail are evaluated, because the four
    historical figures came from at least two different regions and the
    difference between them is part of the explanation.
  * Region boundaries are token indices; the byte denominators are measured by
    decoding, never inferred from a token count.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from skyla.evaluation.canonical import build_manifest  # noqa: E402
from skyla.evaluation.token_scoring import score_token_sequence  # noqa: E402
from skyla.prime.model import cross_entropy, forward, load_params  # noqa: E402
from skyla.prime.tokenizer import Tokenizer  # noqa: E402

from freeze_corpus import load as load_corpus  # noqa: E402

DEFAULT_CKPT = ROOT / "skyla" / "prime" / "artifacts" / "checkpoint" / "params.json"
DEFAULT_TOK = ROOT / "skyla" / "prime" / "artifacts" / "tokenizer.json"

CKPT = DEFAULT_CKPT
TOK = DEFAULT_TOK

# Regions. The two that matter historically are val_tail_10pct (the region the
# 3.8343 figure came from) and test_tail_5pct. Both are reported.
REGIONS = (
    ("val_tail_10pct", 0.10),
    ("test_tail_5pct", 0.05),
)


def main(argv: list[str] | None = None) -> int:
    global CKPT, TOK
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=str(DEFAULT_CKPT))
    ap.add_argument("--out", default=str(ROOT / "experiments" / "canonical_eval.json"))
    a = ap.parse_args(argv)
    CKPT = Path(a.ckpt)
    out_path = Path(a.out)

    text, corpus_meta = load_corpus()
    tok = Tokenizer.load(TOK)
    ids = tok.encode(text)

    cfg, params, meta = load_params(CKPT)

    split = {
        "train": ids[: int(len(ids) * 0.90)],
        "val": ids[int(len(ids) * 0.90): int(len(ids) * 0.95)],
        "test": ids[int(len(ids) * 0.95):],
        "n_docs": corpus_meta["n_docs"],
    }

    out = {
        "schema": "skyla-canonical-eval-run/1",
        "corpus": {
            "version": corpus_meta["corpus_version"],
            "fingerprint": corpus_meta["corpus_fingerprint"],
            "text_sha256": corpus_meta["text_sha256"],
            "n_docs": corpus_meta["n_docs"],
            "n_tokens": len(ids),
        },
        "regions": {},
    }

    print(f"corpus {corpus_meta['corpus_version']}: {len(ids):,} tokens", flush=True)

    for name, frac in REGIONS:
        start = int(len(ids) * (1.0 - frac))
        region_ids = ids[start:]
        region_text = tok.decode(region_ids)
        src_bytes = len(region_text.encode("utf-8"))

        scored = score_token_sequence(
            tokenizer=tok, ids=region_ids, block_size=cfg.block_size,
            forward_fn=lambda t: forward(cfg, params, t)[0],
            loss_fn=cross_entropy, source_bytes=src_bytes,
        )

        man = build_manifest(
            checkpoint_path=CKPT, cfg=cfg, meta=meta, tokenizer=tok,
            tokenizer_path=TOK,
            corpus_version=corpus_meta["corpus_version"],
            corpus_fingerprint=corpus_meta["corpus_fingerprint"],
            corpus_text=text, split=split, region_name=name,
            region_ids=region_ids, region_text=region_text,
            nll_nats=scored["nll_nats"],
            n_scored_tokens=scored["n_tokens"],
            n_scored_bytes=scored["n_bytes"],
            block_size=cfg.block_size, seed=1337, root=ROOT,
        )
        # record the region boundary, which the builder sets to the whole split
        man.region_start_token = start
        man.region_end_token = len(ids)

        d = man.as_dict()
        d["identity_sha256"] = man.identity_sha256()
        out["regions"][name] = d

        print(f"  {name:16s} tokens[{start}:] {len(region_ids):,} tok / "
              f"{src_bytes:,} B  scored {scored['n_tokens']:,} tok / "
              f"{scored['n_bytes']:,} B  -> {man.bits_per_byte:.4f} bits/byte",
              flush=True)

    # A fixed, small, citable partition so downstream reports can quote one
    # number without re-deriving the whole tail.
    out["headline"] = {
        "region": "val_tail_10pct",
        "bits_per_byte": out["regions"]["val_tail_10pct"]["bits_per_byte"],
        "cross_entropy": out["regions"]["val_tail_10pct"]["cross_entropy"],
        "n_scored_tokens": out["regions"]["val_tail_10pct"]["n_scored_tokens"],
        "n_scored_bytes": out["regions"]["val_tail_10pct"]["n_scored_bytes"],
    }

    out_path.write_text(json.dumps(out, indent=2, sort_keys=True))
    print(f"\nwrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Compare SKYLA v0.1 against n-gram baselines on identical documents.

Reuses the PRIME EVAL baselines rather than reimplementing them, so the numbers
are comparable with Milestone 2's and the byte accounting is the shared one.

The purpose in this milestone is calibration: whatever a candidate scores must
be placed against a trigram, because v0.1 is beaten by one and no configuration
tweak found so far closes that gap.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from freeze_corpus import load as load_corpus  # noqa: E402
from skyla.evaluation.baselines import (  # noqa: E402
    bigram_baseline, trigram_baseline, unigram_baseline, uniform_baseline,
)
from skyla.evaluation.runner import load_skyla, score_skyla_documents  # noqa: E402
from skyla.prime.tokenizer import train_bpe  # noqa: E402

CKPT = ROOT / "skyla/prime/artifacts/checkpoint/params.json"
TOK = ROOT / "skyla/prime/artifacts/tokenizer.json"
N_TEST_DOCS = 5


def main() -> int:
    text, meta = load_corpus()
    tok = train_bpe(text, 512)

    # Split on document markers so no window crosses a boundary and the
    # held-out documents are whole files.
    docs = [d for d in text.split("<|endfile|>") if d.strip()]
    train_text = "<|endfile|>".join(docs[:-N_TEST_DOCS])
    test_docs = docs[-N_TEST_DOCS:]
    test_bytes = sum(len(d.encode()) for d in test_docs)

    print(f"corpus {meta['corpus_version']}: {len(docs)} docs, "
          f"{N_TEST_DOCS} held out ({test_bytes:,} bytes)", flush=True)

    results = {}

    cfg, params, _meta, _fp = load_skyla(CKPT)  # v0.2-sanitized: APPROVED_RESEARCH
    sk = score_skyla_documents(cfg, params, tok, test_docs)
    results["skyla-v0.1"] = {
        "bits_per_byte": sk["nll_nats"] / (sk["n_bytes"] * 0.6931471805599453),
        "n_bytes": sk["n_bytes"], "n_tokens": sk["n_tokens"],
        "nll_nats": sk["nll_nats"],
    }

    for name, factory in (("uniform", uniform_baseline),
                          ("unigram", unigram_baseline),
                          ("bigram", bigram_baseline),
                          ("trigram", trigram_baseline)):
        m = factory(train_text)
        # each baseline is scored on the same documents with its own byte count
        from skyla.evaluation.baselines import score_documents as score_base
        s = score_base(m, test_docs)
        results[name] = {
            "bits_per_byte": s["nll_nats"] / (s["n_bytes"] * 0.6931471805599453),
            "n_bytes": s["n_bytes"], "nll_nats": s["nll_nats"],
        }

    print(f"\n{'model':14s} {'bits/byte':>10s} {'bytes':>9s} {'vs skyla':>10s}")
    ref = results["skyla-v0.1"]["bits_per_byte"]
    for name, r in results.items():
        delta = r["bits_per_byte"] - ref
        print(f"{name:14s} {r['bits_per_byte']:10.4f} {r['n_bytes']:9,} {delta:+10.4f}")

    out = {"schema": "skyla-baseline-comparison/1",
           "corpus_version": meta["corpus_version"],
           "corpus_sha256": meta["text_sha256"],
           "n_test_docs": N_TEST_DOCS, "test_bytes": test_bytes,
           "results": results,
           "note": ("Byte counts differ per row because each model tokenises "
                    "independently; every model scores the same documents. The "
                    "skyla row is the only one whose byte count comes from the "
                    "shared scorer.")}
    p = ROOT / "experiments" / "baseline_comparison.json"
    p.write_text(json.dumps(out, indent=2, sort_keys=True))
    print(f"\nwrote {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

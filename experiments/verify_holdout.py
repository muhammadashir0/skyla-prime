"""Is the "held-out" text actually held out?

A bits/byte figure is only meaningful if the model never saw the scored text.
This milestone spent considerable effort making the *arithmetic* canonical while
never asking whether the *split* was. Checking it is cheap and the answer was
not what the documents assumed.

Checks:

  1. The canonical val/test tail regions of the frozen corpus, against the
     recorded v0.1 training corpus (`skyla/prime/artifacts/corpus.txt`).
  2. The 5-document set used by `baseline_comparison.py`, same question.

A region is reported as leaked if its text appears verbatim in the training
corpus, measured over fixed-size non-overlapping windows so a single shared
boilerplate line cannot decide the verdict.

Run:  python experiments/verify_holdout.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from freeze_corpus import load as load_corpus  # noqa: E402
from skyla.prime.tokenizer import Tokenizer  # noqa: E402

V1_CORPUS = ROOT / "skyla" / "prime" / "artifacts" / "corpus.txt"
TOK = ROOT / "skyla" / "prime" / "artifacts" / "tokenizer.json"
WINDOW = 500


def overlap(text: str, reference: str) -> tuple[int, int]:
    """Non-overlapping windows of `text` found verbatim in `reference`."""
    total = hits = 0
    for i in range(0, len(text) - WINDOW, WINDOW):
        total += 1
        if text[i:i + WINDOW] in reference:
            hits += 1
    return hits, total


def main() -> int:
    text, meta = load_corpus()
    tok = Tokenizer.load(TOK)
    ids = tok.encode(text)

    if not V1_CORPUS.exists():
        print(f"v0.1 training corpus not present at {V1_CORPUS}")
        print("cannot check; refusing to report 'clean'")
        return 2
    v1 = V1_CORPUS.read_text(encoding="utf-8")
    print(f"frozen corpus      {meta['corpus_version']}")
    print(f"v0.1 training text {len(v1):,} chars")
    print()

    leaked = {}
    for name, frac in (("val_tail_10pct", 0.10), ("test_tail_5pct", 0.05)):
        start = int(len(ids) * (1.0 - frac))
        region = tok.decode(ids[start:])
        h, t = overlap(region, v1)
        pct = 100.0 * h / t if t else 0.0
        leaked[name] = {"hits": h, "windows": t, "percent": round(pct, 1)}
        print(f"  {name:16s} {len(region.encode()):>8,} B   "
              f"{h:4d}/{t:4d} windows in v0.1 training text = {pct:5.1f}%")
        if t and pct > 10:
            print(f"      LEAKED: the model trained on the text it was "
                  f"evaluated on")

    # The baseline-comparison document set. baseline_comparison.py takes the
    # last N_TEST_DOCS documents of the frozen corpus, so reconstruct exactly
    # that rather than trusting a field that may not exist.
    bc = ROOT / "experiments" / "baseline_comparison.json"
    if bc.exists():
        n_test = json.loads(bc.read_text()).get("n_test_docs", 5)
        # `if d.strip()` is not cosmetic: without it the trailing empty chunk
        # becomes a "document" and the set silently differs from the one
        # baseline_comparison.py actually scored.
        docs = [d for d in text.split("<|endfile|>") if d.strip()][-n_test:]
        print(f"\n  baseline_comparison held out the last {n_test} documents "
              f"({sum(len(d.encode()) for d in docs):,} bytes)")
        tot = hits = 0
        fully = 0
        for d in docs:
            h, t = overlap(d, v1)
            tot += t
            hits += h
            if t and h == t:
                fully += 1
        pct = 100.0 * hits / tot if tot else 0.0
        leaked["baseline_comparison_docs"] = {
            "hits": hits, "windows": tot, "percent": round(pct, 1),
            "documents_fully_present": fully, "documents": len(docs)}
        print(f"      {hits}/{tot} windows in v0.1 training text = {pct:5.1f}%")
        if pct > 10:
            print("      LEAKED: v0.1 was scored here on text it had trained on,")
            print("      while every baseline in that comparison had not. The")
            print("      measured gap therefore UNDERstates v0.1's disadvantage.")

    # 3. The split the sanitized retrain used. If this is not disjoint, no
    #    amount of care with the *positional* boundary makes the score held out.
    from skyla.prime.tokenizer import train_bpe
    tok2 = train_bpe(text, 512)
    ids2 = tok2.encode(text)
    cut = int(len(ids2) * 0.90)
    train_region = tok2.decode(ids2[:cut])
    val_region = tok2.decode(ids2[cut:int(len(ids2) * 0.95)])
    h, t = overlap(val_region, train_region)
    pct = 100.0 * h / t if t else 0.0
    leaked["retrain_train_vs_val_internal"] = {
        "hits": h, "windows": t, "percent": round(pct, 1)}
    print(f"\n  retrain internal check: val-region windows also in the "
          f"training region")
    print(f"      {h}/{t} = {pct:5.1f}%")
    print("      " + ("CLEAN — the positional split is genuinely disjoint"
                      if pct <= 1 else "LEAKED — documents repeat across the "
                      "positional boundary"))

    out = ROOT / "experiments" / "holdout_check.json"
    out.write_text(json.dumps({"schema": "skyla-holdout-check/1",
                               "corpus_version": meta["corpus_version"],
                               "window_chars": WINDOW,
                               "regions": leaked}, indent=2) + "\n")
    print(f"\nwrote {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

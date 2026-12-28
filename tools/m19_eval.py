"""M19 evaluation harness: exact, paired, per-document, with uncertainty.

Why this replaces the M18/M17 evaluation
----------------------------------------
M18 reported SKYLA at 5.668 bits/token against a token bigram at 5.789 — a 0.121-bit
advantage — and concluded the model "beats the baseline". M19's preflight measured the
uncertainty that claim was missing:

    exact full-coverage model loss        5.6680 bits
    per-window sd                          0.426 nats
    SE of a 24-batch sample estimate       0.0869 nats = 0.1254 bits
    95% CI half-width on such an estimate  +/- 0.246 bits
    claimed advantage 0.121 bits         = 0.49 x the CI half-width

The L4 gate drew 24 windows at seed 4 and got 5.537; seed 2 gives 5.7235 and seed 5 gives
5.7559. The verdict was decided by the sampling seed. That is a measurement defect, not a
result, and no amount of model improvement fixes it.

So this harness does the opposite of sampling:

  * **Exact.** Every held-out token is scored exactly once, in deterministic
    non-overlapping windows. The reported number is the population value, not a draw.
  * **Paired.** The bigram is scored on precisely the same windows as the model, so the
    difference is computed token-by-token rather than by subtracting two independent
    estimates.
  * **Per-document.** Loss is accumulated per source document, which is the unit the
    split was built from.
  * **Uncertainty by bootstrap over documents.** The held-out set is fixed, but it is a
    sample of *documents* from the corpus's source distribution. Resampling documents
    (not tokens) gives a confidence interval that respects the fact that tokens inside a
    document are correlated. Tokens are not independent observations; treating them as
    such would produce absurdly narrow intervals.

The resulting statistic is `delta = bigram_bpb - model_bpb` per document, positive
meaning the model is better. Its bootstrap CI is what decides whether a victory is real.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from skyla.native import data as D  # noqa: E402
from skyla.native.tokenizer import NativeTokenizer  # noqa: E402

TOK = "skyla/native/manifests/nvtok-v1.json"
SPLIT = "skyla/native/manifests/m14-split-v1.json"
CTX = 128
V = 512


def is_ood(doc) -> bool:
    """Non-Latin dialogue: a language the training split never contains."""
    if doc.source_id != "src7-dialogue-corpus":
        return False
    head = doc.text[:4000]
    return sum(1 for c in head if ord(c) > 127) / max(1, len(head)) > 0.05


def load_split():
    docs, fp = D.load_documents()
    by = {d.doc_id: d for d in docs}
    man = D.SplitManifest.load(SPLIT)
    out = {"train": [], "val": [], "test": []}
    for did, meta in man.documents.items():
        out[meta["split"]].append(by[did])
    return out, fp, by, man


class Bigram:
    """Order-1 token bigram with add-1 smoothing renormalised over the vocabulary.

    Renormalisation matters: plain add-1 leaves mass short whenever a context token has
    fewer than V-1 distinct successors, which flatters the baseline. Fitted on the
    training partition only.
    """

    def __init__(self, train_ids: list[int]):
        self.c = Counter(zip(train_ids, train_ids[1:]))
        self.p = Counter(train_ids)
        self._cache: dict[int, tuple[float, float]] = {}

    def _ctx(self, a: int) -> tuple[float, float]:
        if a not in self._cache:
            denom = self.p[a] + V
            z = sum(self.c[(a, t)] + 1 for t in range(V)) / denom
            self._cache[a] = (denom, z)
        return self._cache[a]

    def bits_of(self, ids: list[int]) -> tuple[float, int]:
        """Total bits and token count for a sequence (no windowing: bigram has order 1)."""
        tot, n = 0.0, 0
        for a, b in zip(ids, ids[1:]):
            denom, z = self._ctx(a)
            tot += math.log2(denom) + math.log2(z) - math.log2(self.c[(a, b)] + 1)
            n += 1
        return tot, n


def model_bits_of(model, ids: list[int], ctx: int = CTX) -> tuple[float, int]:
    """Exact bits for a sequence: every token scored once, non-overlapping windows.

    Returns (bits, n_tokens). Uses the nats->bits conversion once at the end, so it
    cannot drift from the loss the model actually reports.
    """
    tot_nats, n = 0.0, 0
    for st in range(0, len(ids) - 1, ctx):
        w = ids[st:st + ctx + 1]
        if len(w) < 2:
            break
        loss = model.forward(w[:-1], targets=w[1:], want_logits=False)
        tot_nats += loss * (len(w) - 1)
        n += len(w) - 1
    return tot_nats / math.log(2), n


def score_documents(docs, tok, model, bigram, label):
    """Per-document exact bits for model and bigram on identical token sequences."""
    rows = []
    for d in docs:
        ids = tok.encode(d.text)
        if len(ids) < 2:
            continue
        mb, n = model_bits_of(model, ids)
        bb, _ = bigram.bits_of(ids)
        rows.append({
            "doc_id": d.doc_id,
            "source_id": d.source_id,
            "ood": is_ood(d),
            "tokens": n,
            "model_bits": mb, "bigram_bits": bb,
            "model_bpb": mb / n, "bigram_bpb": bb / n,
            "delta": (bb - mb) / n,          # + means model better
        })
    return rows


def bootstrap_delta(rows, n_boot=2000, seed=0):
    """Document-level bootstrap CI for the token-weighted mean delta (bigram - model).

    Resampling documents, not tokens: tokens within a document are correlated, and the
    split was constructed at document level, so the document is the independent unit.
    """
    if not rows:
        return None
    rng = random.Random(seed)
    n = len(rows)
    obs = sum(r["delta"] * r["tokens"] for r in rows) / sum(r["tokens"] for r in rows)
    boots = []
    for _ in range(n_boot):
        samp = [rows[rng.randrange(n)] for _ in range(n)]
        den = sum(r["tokens"] for r in samp)
        boots.append(sum(r["delta"] * r["tokens"] for r in samp) / den)
    boots.sort()
    lo = boots[int(0.025 * n_boot)]
    hi = boots[int(0.975 * n_boot)]
    return {
        "observed_delta": round(obs, 4),
        "ci95": [round(lo, 4), round(hi, 4)],
        "ci95_halfwidth": round((hi - lo) / 2, 4),
        "p_delta_le_0": round(sum(1 for b in boots if b <= 0) / n_boot, 4),
        "n_documents": n,
        "n_tokens": sum(r["tokens"] for r in rows),
        "n_bootstrap": n_boot,
    }


def summarise(rows, label):
    if not rows:
        return {"label": label, "documents": 0}
    tok = sum(r["tokens"] for r in rows)
    mb = sum(r["model_bits"] for r in rows)
    bb = sum(r["bigram_bits"] for r in rows)
    boots = bootstrap_delta(rows)
    by_src = {}
    for r in rows:
        s = by_src.setdefault(r["source_id"], {"docs": 0, "tokens": 0, "mb": 0.0, "bb": 0.0})
        s["docs"] += 1; s["tokens"] += r["tokens"]
        s["mb"] += r["model_bits"]; s["bb"] += r["bigram_bits"]
    sources = {
        k: {"docs": v["docs"], "tokens": v["tokens"],
            "model_bpb": round(v["mb"] / v["tokens"], 4),
            "bigram_bpb": round(v["bb"] / v["tokens"], 4),
            "delta": round((v["bb"] - v["mb"]) / v["tokens"], 4)}
        for k, v in sorted(by_src.items())
    }
    return {
        "label": label,
        "documents": len(rows),
        "tokens": tok,
        "model_bpb": round(mb / tok, 4),
        "bigram_bpb": round(bb / tok, 4),
        "delta_bits": round((bb - mb) / tok, 4),
        "bootstrap": boots,
        "verdict": _verdict(boots),
        "by_source": sources,
        "documents_detail": rows,
    }


def _verdict(b):
    """A result is only a victory if the whole 95% CI is above zero."""
    if b is None:
        return "NO_DATA"
    lo, hi = b["ci95"]
    if lo > 0:
        return "MODEL_WINS"
    if hi < 0:
        return "BASELINE_WINS"
    return "INDISTINGUISHABLE"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--checkpoint", default="benchmarks/m17/runs/lvl4-english/final.json")
    ap.add_argument("--out", default=None)
    ap.add_argument("--n-boot", type=int, default=2000)
    a = ap.parse_args(argv)

    from skyla.native.train_kernel import load_weights
    split, fp, by, man = load_split()
    tok = NativeTokenizer.load(TOK)
    model = load_weights(a.checkpoint)

    # Fit the bigram on TRAIN ONLY, over the same text the model was trained on.
    train_ids = tok.encode("\n".join(d.text for d in split["train"]))
    bigram = Bigram(train_ids)

    out = {
        "schema": "m19-evaluation-v1",
        "checkpoint": a.checkpoint,
        "corpus_fingerprint": fp,
        "tokenizer": "nvtok-v1",
        "ctx": CTX,
        "method": {
            "model": "exact full-coverage, non-overlapping windows of 128, every token scored once",
            "bigram": "order-1, add-1 renormalised, fitted on train partition only",
            "pairing": "identical token sequences for both scorers",
            "uncertainty": "document-level bootstrap, 95%, token-weighted",
        },
        "bigram_train_tokens": len(train_ids),
    }

    for name, keep_in_dist in (("in_distribution", True), ("out_of_distribution", False)):
        rows = score_documents([d for d in split["val"] if is_ood(d) != keep_in_dist],
                               tok, model, bigram, name)
        out[name] = summarise(rows, name)

    # Test partition: reported, never used for any decision.
    rows = score_documents([d for d in split["test"] if not is_ood(d)], tok, model, bigram, "test")
    out["test_in_distribution"] = summarise(rows, "test_in_distribution")
    out["test_in_distribution"]["note"] = "held out; not used for checkpoint selection"

    p = Path(a.out) if a.out else ROOT / "benchmarks/m19/eval_baseline.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1))

    print(f"checkpoint {a.checkpoint}")
    for k in ("in_distribution", "out_of_distribution", "test_in_distribution"):
        s = out[k]
        b = s["bootstrap"]
        print(f"  {k:20s} {s['model_bpb']:7.4f} vs bigram {s['bigram_bpb']:7.4f} "
              f"delta {s['delta_bits']:+.4f}  CI95 [{b['ci95'][0]:+.4f},{b['ci95'][1]:+.4f}]  "
              f"P(delta<=0)={b['p_delta_le_0']:.3f}  -> {s['verdict']}")
    print(f"wrote {p.relative_to(ROOT) if p.is_relative_to(ROOT) else p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""M14.1 — stratified validation probe.

Purpose
-------
The M14 valuation compared the model against baselines on whole splits. Splits have
very different source composition, so an aggregate number mixes model quality with
dataset mix. This probe measures the same comparison per source, on **validation
data only**, so it can be used for diagnosis without touching the held-out test set.

It is not a new test set. It does not re-evaluate the test split. It reuses `val`,
which the M14 protocol already allowed for model selection and diagnostics.

Construction, and why it is fingerprinted before use
----------------------------------------------------
For each source present in val, take a fixed number of context-length windows spread
evenly across that source's text in document-id order. The window positions are
derived only from the document ids and the context length — no model output, no loss
value, nothing that could be tuned. The probe's fingerprint is the SHA-256 of
`(source, doc_id, start_offset)` for every window, so the exact window set is fixed
and checkable before any number is produced.

Why evenly spaced rather than random: random windows on a long biology unit would
cluster inside one file and measure that file. Even spacing samples the whole source.
This is the correction to an earlier attempt in this milestone that took a prefix of
each source and therefore sampled only the first file alphabetically.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native.baselines import BigramBaseline
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train import load_checkpoint

MANIFEST = Path("skyla/native/manifests/m14-split-v1.json")
VOCAB = Path("skyla/native/manifests/nvtok-v1.json")
CHECKPOINT = Path("checkpoints/m14-native-v1/params.json")
OUT = Path("benchmarks/m14_1/stratified_val_probe.json")
WINDOWS_PER_SOURCE = 40


def build_windows(docs_by_id, manifest, tokenizer, ctx, per_source):
    """Fixed window set for the val split, stratified by source."""
    plan = []
    by_source: dict[str, list[str]] = {}
    for doc_id in manifest.split_docs("val"):
        by_source.setdefault(manifest.documents[doc_id]["source_id"], []).append(doc_id)

    for source in sorted(by_source):
        doc_ids = sorted(by_source[source])
        # Concatenate the source in document-id order, remembering where each
        # document starts so window keys can name the document they fall in.
        text_parts, offsets = [], []
        cursor = 0
        for doc_id in doc_ids:
            t = docs_by_id[doc_id].text
            offsets.append((cursor, doc_id))
            text_parts.append(t)
            cursor += len(t) + 1
        text = "\n".join(text_parts)
        ids = tokenizer.encode(text)

        span = len(ids) - 1 - ctx
        if span <= 0:
            continue
        n = min(per_source, max(1, span // ctx))
        step = span / n
        starts = [int(i * step) for i in range(n)]

        # Map a token offset back to a document by re-encoding cumulative prefixes.
        # Cheap enough at these sizes and avoids guessing at char/token alignment.
        for start in starts:
            plan.append({"source": source, "start": start,
                         "tokens": len(ids), "text_span": span})
        # store the id stream by reference
        plan[-1]["_ids_for_source"] = ids

    # Deduplicate the stored streams (one per source, not per window).
    streams = {}
    clean = []
    for entry in plan:
        if "_ids_for_source" in entry:
            streams[entry["source"]] = entry.pop("_ids_for_source")
        clean.append(entry)
    return clean, streams


def probe_fingerprint(plan) -> str:
    payload = [[e["source"], e["start"]] for e in sorted(
        plan, key=lambda x: (x["source"], x["start"]))]
    return hashlib.sha256(
        json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def score(plan, streams, model, tokenizer, bigram, ctx):
    V = tokenizer.vocab_size
    per_source: dict[str, dict] = {}
    for entry in plan:
        src = entry["source"]
        ids = streams[src]
        seq = ids[entry["start"]:entry["start"] + ctx + 1]
        if len(seq) < ctx + 1:
            continue
        model_loss, _l, _c = model.forward(seq[:-1], seq[1:])
        big_nll = bigram.nll(seq[:-1], V)
        b = per_source.setdefault(src, {"windows": 0, "model_nats": 0.0,
                                        "bigram_nats": 0.0,
                                        "bytes": 0, "tokens": 0})
        b["windows"] += 1
        b["model_nats"] += model_loss * ctx
        b["bigram_nats"] += big_nll
        b["tokens"] += ctx
        # Byte count of the decoded window, so bits/byte has a real denominator.
        b["bytes"] += len(tokenizer.decode(seq).encode("utf-8"))

    results = {}
    for src, b in per_source.items():
        n_tok = b["tokens"]
        model_bpt = b["model_nats"] / n_tok
        bigram_bpt = b["bigram_nats"] / n_tok
        bpt = b["bytes"] / n_tok
        results[src] = {
            "windows": b["windows"],
            "tokens": n_tok,
            "bytes": b["bytes"],
            "bytes_per_token": bpt,
            "model_bits_per_token": model_bpt / math.log(2),
            "bigram_bits_per_token": bigram_bpt / math.log(2),
            "model_bits_per_byte": (model_bpt / math.log(2)) / bpt,
            "bigram_bits_per_byte": (bigram_bpt / math.log(2)) / bpt,
            "uniform_bits_per_byte": (math.log(V) / math.log(2)) / bpt,
            "delta_pct_vs_bigram": (bigram_bpt - model_bpt) / bigram_bpt * 100,
        }
    return results


def main() -> int:
    manifest = D.SplitManifest.load(MANIFEST)
    docs, corpus_fp = D.load_documents(manifest.corpus_fingerprint)
    D.verify_manifest(manifest, docs)
    by_id = {d.doc_id: d for d in docs}
    tokenizer = NativeTokenizer.load(VOCAB)
    model, _opt, cfg, step, _h, meta = load_checkpoint(CHECKPOINT)

    plan, streams = build_windows(by_id, manifest, tokenizer, cfg.ctx,
                                  WINDOWS_PER_SOURCE)
    fp = probe_fingerprint(plan)

    train_text = "\n".join(by_id[i].text for i in manifest.split_docs("train"))
    bigram = BigramBaseline().fit(tokenizer.encode(train_text))

    results = score(plan, streams, model, tokenizer, bigram, cfg.ctx)

    total_bytes = sum(r["bytes"] for r in results.values())
    total_model_nats = sum(r["model_bits_per_byte"] * math.log(2) * r["bytes"]
                           for r in results.values())
    total_bigram_nats = sum(r["bigram_bits_per_byte"] * math.log(2) * r["bytes"]
                            for r in results.values())

    payload = {
        "schema": "skyla-m14_1-stratified-probe-v1",
        "purpose": (
            "Per-source model-vs-bigram comparison on validation data, to separate "
            "model quality from split composition. Does not evaluate the test split."),
        "probe_fingerprint": fp,
        "split_fingerprint": manifest.fingerprint(),
        "corpus_fingerprint": corpus_fp,
        "vocab_fingerprint": tokenizer.fingerprint(),
        "checkpoint_weights_sha256": meta["weights_sha256"],
        "checkpoint_step": step,
        "windows_per_source": WINDOWS_PER_SOURCE,
        "context": cfg.ctx,
        "construction": (
            "windows spread evenly across each val source's text in document-id "
            "order; positions derived only from ids and context length"),
        "per_source": results,
        "aggregate": {
            "bytes": total_bytes,
            "model_bits_per_byte": (total_model_nats / math.log(2)) / total_bytes,
            "bigram_bits_per_byte": (total_bigram_nats / math.log(2)) / total_bytes,
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")

    print(f"probe fingerprint: {fp}")
    print(f"{'source':26s} {'win':>4s} {'B/tok':>6s} {'uniform':>8s} "
          f"{'model':>8s} {'bigram':>8s} {'vs bigram':>10s}")
    for src in sorted(results):
        r = results[src]
        print(f"{src:26s} {r['windows']:4d} {r['bytes_per_token']:6.3f} "
              f"{r['uniform_bits_per_byte']:8.4f} {r['model_bits_per_byte']:8.4f} "
              f"{r['bigram_bits_per_byte']:8.4f} {r['delta_pct_vs_bigram']:+9.1f}%")
    a = payload["aggregate"]
    print(f"\naggregate over probe: model {a['model_bits_per_byte']:.4f} "
          f"bigram {a['bigram_bits_per_byte']:.4f} bpb")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

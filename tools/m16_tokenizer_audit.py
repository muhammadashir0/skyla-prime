"""M16 Stage 1: complete per-language audit of a tokenizer.

Measures, per language and per split, everything §3 of the M16 brief asks for.
Statistical distributions (fertility percentiles) are computed on a fixed
deterministic sample of tokens per language so the audit is affordable; the
sample size and stride are recorded in the output so the numbers are
reproducible rather than mysterious.

Usage:  python tools/m16_tokenizer_audit.py <tokenizer-path-or-'bytes'> [out.json]
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics as st
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.spm_bpe import MultilingualBPE
from skyla.native import token_analysis


def load_any(path: str):
    import json
    schema = json.loads(Path(path).read_text(encoding="utf-8")).get("schema", "")
    if schema == "skyla-m16-spm-v1":
        return MultilingualBPE.load(path)
    return NativeTokenizer.load(path)

SPLITS = ("train", "val", "test")
FERTILITY_SAMPLE = 2000     # token-onset samples per language for percentiles


def pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    k = (len(xs) - 1) * p / 100.0
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return xs[int(k)]
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def utf8_len(s: str) -> int:
    return len(s.encode("utf-8"))


def gather(manifest, docs_by_id):
    """language -> split -> concatenated text. Language comes from the corpus
    group path; non-dialogue sources get their source name as the language."""
    out: dict[str, dict[str, list[str]]] = {}
    for doc_id, meta in manifest.documents.items():
        group = meta["group"]
        if meta["source_id"] == "src7-dialogue-corpus":
            lang = group.split("/")[-1]
        else:
            lang = "english"        # biology/euclid/algorithms are all English
            lang = f"{lang} ({meta['source_id'].split('-')[1]})"
        out.setdefault(lang, {}).setdefault(meta["split"], []).append(
            docs_by_id[doc_id].text)
    return out


def measure(tok, texts: list[str], vocab_size: int) -> dict:
    text = "\n".join(texts)
    if not text:
        return {}
    t0 = time.perf_counter()
    ids = tok.encode(text)
    enc_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    back = tok.decode(ids)
    dec_s = time.perf_counter() - t0

    n_tok, n_char, n_byte = len(ids), len(text), utf8_len(text)

    # Round trip: byte-exact, not just character-equal.
    rt_ok = back.encode("utf-8") == text.encode("utf-8")

    # Token -> byte strings, for fertility distributions.
    # NOTE: token_bytes, not decode([id]). A continuation byte is valid UTF-8 as a
    # single byte, so a validity test reports 0% fragmentation for every language
    # and is meaningless. Fragmentation is measured per *character*, below.
    piece = [token_analysis.token_bytes(tok, i) for i in ids]
    single = sum(1 for b in piece if len(b) == 1)
    fr = token_analysis.fragment_stats(tok, text)

    # Token fertility: UTF-8 bytes covered by each token when each multi-byte
    # character is attributed to the token containing its first byte.
    # (Needed for per-character fertility percentiles.)
    char_bytes = [len(c.encode("utf-8")) for c in text]
    fert = []
    acc = 0
    for c_len in char_bytes:
        acc += c_len
        while acc > 0:
            need = acc
            b = len(piece[len(fert)]) if len(fert) < len(piece) else 0
            if need <= b:
                fert.append(b)
                acc = 0
            else:
                acc -= b
                fert.append(b)
                break
        if len(fert) >= FERTILITY_SAMPLE:
            break

    counts = Counter(ids)
    distinct = len(counts)

    return {
        "chars": n_char,
        "utf8_bytes": n_byte,
        "tokens": n_tok,
        "bytes_per_token": round(n_byte / n_tok, 4) if n_tok else None,
        "tokens_per_char": round(n_tok / n_char, 4) if n_char else None,
        "tokens_per_word": _tokens_per_word(text, n_tok),
        "fertility_median": pct(fert, 50),
        "fertility_p90": pct(fert, 90),
        "fertility_p99": pct(fert, 99),
        "fertility_sample": len(fert),
        "vocab_size": vocab_size,
        "vocab_used": distinct,
        "vocab_unused": vocab_size - distinct,
        "vocab_coverage_pct": round(100 * distinct / vocab_size, 2),
        "single_byte_tokens_pct": round(100 * single / n_tok, 2) if n_tok else None,
        "char_split_pct": fr["char_split_pct"],
        "tokens_per_char_measured": fr["mean_tokens_per_char"],
        "replacement_chars": text.count("\ufffd"),
        "roundtrip_byte_exact": rt_ok,
        "encode_tokens_per_s": round(n_tok / enc_s) if enc_s > 0 else None,
        "decode_tokens_per_s": round(n_tok / dec_s) if dec_s > 0 else None,
        "max_token_bytes": max((len(b) for b in piece), default=0),
        "mean_token_bytes": round(n_byte / n_tok, 4) if n_tok else None,
    }


def _valid_utf8(b: bytes) -> bool:
    try:
        b.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _tokens_per_word(text: str, n_tok: int):
    words = len(text.split())
    return round(n_tok / words, 4) if words else None


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else "skyla/native/manifests/nvtok-v1.json"
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(
        "benchmarks/m16/tokenizer_audit_nvtok_v1.json")

    manifest = D.SplitManifest.load("skyla/native/manifests/m14-split-v1.json")
    docs, corpus_fp = D.load_documents(manifest.corpus_fingerprint)
    by = {d.doc_id: d for d in docs}
    tok = load_any(arg)

    per_lang = gather(manifest, by)
    result = {
        "schema": "skyla-m16-tokenizer-audit-v1",
        "tokenizer": {
            "path": arg,
            "fingerprint": tok.fingerprint(),
            "vocab_size": tok.vocab_size,
            "merges": len(tok.merges),
            "design": "byte-level BPE, no pre-tokenisation, no normalisation",
        },
        "corpus_fingerprint": corpus_fp,
        "split_fingerprint": manifest.fingerprint(),
        "measurement_definitions": {
            "bytes_per_token": "len(text.encode('utf-8')) / len(encode(text))",
            "tokens_per_char": "len(encode(text)) / len(text) in codepoints",
            "fertility_percentiles": (
                "UTF-8 bytes covered by each token, sampled at token onsets, "
                f"first {FERTILITY_SAMPLE} tokens"),
            "char_split_pct": (
                "percent of CHARACTERS whose UTF-8 bytes span more than one token; "
                "the real fragmentation measure"),
            "roundtrip_byte_exact": (
                "decode(encode(text)).encode() == text.encode() exactly"),
        },
        "languages": {},
        "by_split": {},
    }

    print(f"{'language':26s} {'B/tok':>7s} {'tok/ch':>7s} {'split%':>7s} {'used':>5s} {'RT':>4s}")
    for lang in sorted(per_lang):
        per_split = {}
        for split in SPLITS:
            texts = per_lang[lang].get(split)
            if not texts:
                continue
            m = measure(tok, texts, tok.vocab_size)
            if m:
                per_split[split] = m
        if not per_split:
            continue
        all_m = measure(tok, [t for s in SPLITS for t in per_lang[lang].get(s, [])],
                        tok.vocab_size)
        result["languages"][lang] = {"all_splits": all_m, "per_split": per_split}
        result["by_split"].setdefault("all", {})[lang] = {
            "bytes_per_token": all_m["bytes_per_token"],
            "tokens": all_m["tokens"],
            "char_split_pct": all_m["char_split_pct"],
        }
        print(f"{lang:26s} {all_m['bytes_per_token']:7.3f} "
              f"{all_m['tokens_per_char']:7.3f} "
              f"{all_m['char_split_pct']:6.2f} "
              f"{all_m['vocab_used']:5d} "
              f"{'OK' if all_m['roundtrip_byte_exact'] else 'FAIL':>4s}", flush=True)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")

    ok = all(v["all_splits"]["roundtrip_byte_exact"]
             for v in result["languages"].values())
    print(f"\nround-trip byte-exact for every language: {ok}")
    print(f"written: {out_path}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

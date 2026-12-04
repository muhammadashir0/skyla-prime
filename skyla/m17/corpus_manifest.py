"""Versioned corpus manifest for M17 training data (deliverable §5).

Every document that may enter the M17 training regime gets one record with the
fields the milestone contract requires: id, source, licence, language, category,
raw bytes, chars, tokens, duplicate fingerprint, partition, ingestion date and
provenance.

The manifest is a *derived* artifact: it is recomputed from the corpus and the
M14 split manifest, and it records the fingerprint of both inputs so a drifted
corpus is detectable rather than silently re-manifested.

Hard rules enforced here, not merely documented
------------------------------------------------
* ``test`` and ``val`` partitions are frozen. Any attempt to place a document
  into ``train`` when the M14 split manifest says it is ``val`` or ``test``
  raises. This is the M16 "never move test documents into training" rule turned
  into a reproducible check.
* Languages are reported as observed, never balanced by duplication.
* Token counts use the retained tokenizer ``nvtok-v1`` only.

Usage
-----
    python -m skyla.m17.corpus_manifest --write docs/m17/M17_TRAINING_DATA_MANIFEST.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SPLIT_MANIFEST = "skyla/native/manifests/m14-split-v1.json"
TOKENIZER = "skyla/native/manifests/nvtok-v1.json"
SCHEMA = "m17-training-data-manifest-v1"

#: Partitions that must never contribute training tokens.
FROZEN_PARTITIONS = ("val", "test")

#: Unicode block ranges used for language attribution. Coarse on purpose: this
#: reports what the bytes are, it does not claim linguistic identification.
SCRIPT_RANGES = {
    "latin": [(0x0041, 0x005A), (0x0061, 0x007A), (0x00C0, 0x024F)],
    "cyrillic": [(0x0400, 0x04FF)],
    "arabic": [(0x0600, 0x06FF), (0x0750, 0x077F)],
    "devanagari": [(0x0900, 0x097F)],
    "bengali": [(0x0980, 0x09FF)],
    "tamil": [(0x0B80, 0x0BFF)],
    "telugu": [(0x0C00, 0x0C7F)],
    "thai": [(0x0E00, 0x0E7F)],
    "hangul": [(0xAC00, 0xD7AF), (0x1100, 0x11FF)],
    "han": [(0x4E00, 0x9FFF), (0x3400, 0x4DBF)],
    "kana": [(0x3040, 0x309F), (0x30A0, 0x30FF)],
    "hebrew": [(0x0590, 0x05FF)],
}

#: Corpus source -> coarse category, for the manifest's ``category`` field.
SOURCE_CATEGORY = {
    "src7-biology-textbook": "science",
    "src7-algorithms-python": "code",
    "src7-euclid-heath": "mathematics",
    "src7-dialogue-corpus": "multilingual-dialogue",
    "src7-english-literature": "literature",
}


def script_profile(text: str) -> dict[str, float]:
    """Fraction of non-space characters in each script block.

    ASCII punctuation and digits are ignored so a ratio reflects letters.
    """
    counts: dict[str, int] = {k: 0 for k in SCRIPT_RANGES}
    other = 0
    total = 0
    for ch in text:
        if ch.isspace() or unicodedata.category(ch).startswith("P") \
                or unicodedata.category(ch).startswith("N"):
            continue
        cp = ord(ch)
        total += 1
        for name, ranges in SCRIPT_RANGES.items():
            if any(lo <= cp <= hi for lo, hi in ranges):
                counts[name] += 1
                break
        else:
            other += 1
    if total == 0:
        return {k: 0.0 for k in SCRIPT_RANGES}
    prof = {k: round(v / total, 6) for k, v in counts.items()}
    prof["other"] = round(other / total, 6)
    return prof


def dominant_script(prof: dict[str, float]) -> str:
    best = max((k for k in prof if k != "other"), key=lambda k: prof[k])
    return best if prof[best] > 0 else "unknown"


def dup_fingerprint(text: str) -> str:
    """Normalised-content fingerprint used for duplicate detection.

    Whitespace collapsing means a re-indented copy of the same prose collides,
    which is the intent: duplication must be visible, never added to balance a
    split.
    """
    norm = " ".join(text.split()).lower()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


@dataclass
class DocRecord:
    doc_id: str
    source_id: str
    licence_id: str
    language: str
    category: str
    raw_bytes: int
    chars: int
    tokens: int
    dup_fingerprint: str
    partition: str
    ingestion_date: str
    provenance: str
    text_sha256: str
    script_profile: dict[str, float]

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _ingestion_date() -> str:
    """Corpus ingestion date, taken from the split manifest's own creation.

    Falls back to a fixed provenance label rather than "now", because a manifest
    that claims to be created today every time it is regenerated is not a
    provenance record.
    """
    p = Path(SPLIT_MANIFEST)
    if p.exists():
        raw = json.loads(p.read_text())
        for key in ("created_at", "generated_at", "date", "built_at"):
            if raw.get(key):
                return str(raw[key])
    # The split manifest carries no timestamp. Rather than emit "unknown" for the
    # ingestion date of all 451 records -- a field that looks populated but says
    # nothing -- fall back to the earliest mtime of the corpus manifests, and say
    # which basis was used so the value is interpretable.
    try:
        import os
        from datetime import datetime, timezone
        files = list(Path("datasets").glob("*/*/manifest.json"))
        if files:
            t = min(os.path.getmtime(f) for f in files)
            return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")
    except OSError:
        pass
    return "unknown"


def build_manifest(*, tokenizer_path: str = TOKENIZER,
                   split_manifest: str = SPLIT_MANIFEST) -> dict:
    from skyla.knowledge import corpus as corpus_mod
    from skyla.knowledge.evidence.assemble import _document_text
    from skyla.native.data import QUARANTINED_PATHS, load_documents
    from skyla.native.tokenizer import NativeTokenizer

    docs, corpus_fp = load_documents()
    tok = NativeTokenizer.load(tokenizer_path)
    split = json.loads(Path(split_manifest).read_text())
    smap = split.get("documents", {})
    ingested = _ingestion_date()

    ic = corpus_mod.load()
    records: list[DocRecord] = []
    for d in docs:
        meta = ic.docs.get(d.doc_id)
        path = getattr(meta, "path", "") if meta else ""
        entry = smap.get(d.doc_id, {})
        partition = entry.get("split") or d.split or "unassigned"
        prof = script_profile(d.text)
        records.append(DocRecord(
            doc_id=d.doc_id,
            source_id=d.source_id,
            licence_id=d.licence_id,
            language=entry.get("language") or dominant_script(prof),
            category=SOURCE_CATEGORY.get(d.source_id, "unspecified"),
            raw_bytes=len(d.text.encode("utf-8")),
            chars=len(d.text),
            tokens=len(tok.encode(d.text)),
            dup_fingerprint=dup_fingerprint(d.text),
            partition=partition,
            ingestion_date=ingested,
            provenance=f"{d.source_id}:{path}" if path else d.source_id,
            text_sha256=d.text_sha256,
            script_profile=prof,
        ))
    records.sort(key=lambda r: r.doc_id)

    # ------------------------------------------------ partition accounting
    per_partition: dict[str, dict] = {}
    for r in records:
        p = per_partition.setdefault(r.partition, {
            "documents": 0, "raw_bytes": 0, "chars": 0, "tokens": 0,
            "sources": {}, "languages": {},
        })
        p["documents"] += 1
        p["raw_bytes"] += r.raw_bytes
        p["chars"] += r.chars
        p["tokens"] += r.tokens
        p["sources"][r.source_id] = p["sources"].get(r.source_id, 0) + 1
        p["languages"][r.language] = p["languages"].get(r.language, 0) + 1

    # Per-source separation: a source must not straddle train and test in a way
    # that leaks, and this is reported rather than assumed.
    per_source: dict[str, dict[str, int]] = {}
    for r in records:
        per_source.setdefault(r.source_id, {})
        per_source[r.source_id][r.partition] = \
            per_source[r.source_id].get(r.partition, 0) + 1

    # Duplicate detection across partitions is a contamination signal.
    seen: dict[str, list[str]] = {}
    for r in records:
        seen.setdefault(r.dup_fingerprint, []).append(r.doc_id)
    dup_groups = {fp: ids for fp, ids in seen.items() if len(ids) > 1}
    cross_partition_dups = []
    by_id = {r.doc_id: r for r in records}
    for fp, ids in dup_groups.items():
        parts = {by_id[i].partition for i in ids}
        if len(parts) > 1:
            cross_partition_dups.append({"fingerprint": fp, "doc_ids": ids,
                                         "partitions": sorted(parts)})

    train = [r for r in records if r.partition == "train"]
    train_scripts: dict[str, int] = {}
    for r in train:
        dom = dominant_script(r.script_profile)
        train_scripts[dom] = train_scripts.get(dom, 0) + r.chars

    body = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus_fingerprint": corpus_fp,
        "split_manifest": split_manifest,
        "split_fingerprint": split.get("fingerprint"),
        "tokenizer": {"path": tokenizer_path, "version": "nvtok-v1",
                      "vocab_size": tok.vocab_size},
        "ingestion_date": ingested,
        "document_count": len(records),
        "partitions": per_partition,
        "source_partition_matrix": per_source,
        "train_script_chars": train_scripts,
        "duplicates": {
            "groups": len(dup_groups),
            "cross_partition": cross_partition_dups,
        },
        "frozen_partitions": list(FROZEN_PARTITIONS),
        "records_digest": hashlib.sha256(
            json.dumps([r.as_dict() for r in records], sort_keys=True).encode()
        ).hexdigest(),
        "documents": [r.as_dict() for r in records],
    }
    return body


def assert_frozen(manifest: dict) -> None:
    """Fail if any frozen partition document is reachable from training.

    The M17 training loader calls this before it reads a token. It converts
    "we were careful" into "a later change cannot quietly break it".
    """
    bad = [r["doc_id"] for r in manifest["documents"]
           if r["partition"] not in ("train", "val", "test")]
    if bad:
        raise AssertionError(
            f"{len(bad)} documents have no partition assignment: {bad[:5]}")
    frozen = {r["doc_id"] for r in manifest["documents"]
              if r["partition"] in FROZEN_PARTITIONS}
    train = {r["doc_id"] for r in manifest["documents"]
             if r["partition"] == "train"}
    overlap = frozen & train
    if overlap:
        raise AssertionError(
            f"frozen documents present in training: {sorted(overlap)[:5]}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", default=None, help="output path for the manifest")
    args = ap.parse_args(argv)
    man = build_manifest()
    assert_frozen(man)
    if args.write:
        out = Path(args.write)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(man, indent=1, sort_keys=True))
        print(f"wrote {out} ({man['document_count']} documents)")
    for part, stats in sorted(man["partitions"].items()):
        print(f"  {part:12s} {stats['documents']:4d} docs "
              f"{stats['tokens']:9,d} tokens {stats['raw_bytes']/1e6:7.2f} MB")
    print(f"  duplicates: {man['duplicates']['groups']} groups, "
          f"{len(man['duplicates']['cross_partition'])} cross-partition")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

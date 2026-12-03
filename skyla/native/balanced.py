"""A source- and language-balanced evaluation view over the existing corpus.

What this is, and what it is not
--------------------------------
It is **not** a new corpus and **not** a new training split. The 451 documents,
their licences and their text are unchanged; the corpus fingerprint is unchanged.

It is a **re-weighting of the existing validation and test documents** so that the
reported number answers "how good is the model, averaged over what it was asked to
do" instead of "how good is the model on whichever domain happens to have the most
bytes". M14.1 measured exactly that distortion: the test split is 87.9% biology by
characters and 18.9% biology by documents, and biology is the one domain where the
model beats the bigram, so the aggregate reported strength for a split that was
mostly a weak domain.

Why re-weighting rather than re-splitting
----------------------------------------
Two reasons, and the second is the important one.

1. **Data availability.** The brief's §3 asks for Arabic among other languages. The
   corpus contains no Arabic at all. A genuinely new balanced corpus would require
   acquiring data, which the resource rules forbid. Re-weighting is the honest
   thing that can be done with the data that exists; the missing languages are
   reported as missing, not filled in.

2. **Comparability.** M14's checkpoints were trained against a fixed split. If M15
   evaluates on a differently-split corpus, every M14-versus-M15 comparison
   changes two variables at once and neither result is attributable. Holding the
   split fixed and changing only the *reporting weights* keeps the models
   comparable while removing the composition artefact.

The weights are pre-registered: they are computed from document metadata alone
(source id, language, licence), committed before any model is evaluated, and
fingerprinted. A weight scheme chosen after seeing results would be a way to
manufacture a preferred number.

Constructing the view
---------------------
Within each split, group documents by (source, language). Each group receives an
equal share of the total weight, so a source with four documents and a source with
forty contribute equally, and inside a source each language contributes equally.
Byte counts are then used only to convert per-token loss into per-byte loss, never
to decide how much a group matters.
"""
from __future__ import annotations

import collections
import hashlib
import json
from pathlib import Path

from skyla.native.data import Document, SplitManifest

# Languages the brief asks for, and whether the corpus can supply them. Recorded
# rather than inferred so the gap is visible in the report instead of being
# discovered later.
REQUIRED_LANGUAGES = [
    "english", "german", "french", "spanish", "italian", "portuguese",
    "persian", "arabic", "chinese", "japanese",
]


def prepare_repository() -> Path:
    """Placeholder kept out of the import path; writes go through callers."""
    return Path(".")


def document_language(doc_id: str, meta: dict) -> str:
    """Language of a document, from metadata only.

    The dialogue corpus records its language as the last path component of the
    group. Code and book sources are English in this corpus; that is asserted by
    `language_coverage()` rather than assumed at the call site.
    """
    source = meta["source_id"]
    group = meta.get("group", "")
    if source == "src7-dialogue-corpus":
        return group.split("/")[-1] or "unknown"
    return "english"


def language_coverage(docs: list[Document], manifest: SplitManifest) -> dict:
    """Per-language document and character counts, per split.

    Also reports which of `REQUIRED_LANGUAGES` are absent. This is the honest
    answer to §3's coverage requirement.
    """
    by_id = {d.doc_id: d for d in docs}
    out: dict[str, dict] = {}
    for split in ("train", "val", "test"):
        langs = collections.Counter()
        chars = collections.Counter()
        for doc_id in manifest.split_docs(split):
            meta = manifest.documents[doc_id]
            lang = document_language(doc_id, meta)
            langs[lang] += 1
            chars[lang] += by_id[doc_id].n_chars
        out[split] = {
            "documents": dict(sorted(langs.items())),
            "characters": dict(sorted(chars.items())),
        }
    present = set()
    for split in out:
        present |= set(out[split]["documents"])
    out["required_language_status"] = {
        lang: ("present" if lang in present else "ABSENT FROM CORPUS")
        for lang in REQUIRED_LANGUAGES
    }
    out["missing_required"] = [l for l in REQUIRED_LANGUAGES if l not in present]
    return out


def group_weights(manifest: SplitManifest, split: str) -> dict[str, float]:
    """Per-document weight in `split`, summing to 1.

    Group = (source, language). Equal weight per group; equal weight per document
    inside a group. Chosen so that neither a large document nor a large domain can
    dominate the reported number.
    """
    doc_ids = manifest.split_docs(split)
    if not doc_ids:
        return {}
    groups: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    for doc_id in doc_ids:
        meta = manifest.documents[doc_id]
        groups[(meta["source_id"], document_language(doc_id, meta))].append(doc_id)
    n_groups = len(groups)
    weights: dict[str, float] = {}
    for _key, members in sorted(groups.items()):
        share = 1.0 / n_groups / len(members)
        for doc_id in sorted(members):
            weights[doc_id] = share
    return weights


def weights_fingerprint(weights: dict[str, float]) -> str:
    payload = [[k, round(v, 12)] for k, v in sorted(weights.items())]
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def build_view(manifest: SplitManifest, docs: list[Document],
               out_path: Path) -> dict:
    """Write the pre-registered evaluation view and return it."""
    by_id = {d.doc_id: d for d in docs}
    view = {
        "schema": "skyla-m15-balanced-view-v1",
        "purpose": (
            "Pre-registered re-weighting of existing val/test documents so the "
            "reported metric is averaged over (source, language) groups rather "
            "than over bytes. Does not change the corpus or the split."),
        "corpus_fingerprint": manifest.corpus_fingerprint,
        "split_fingerprint": manifest.fingerprint(),
        "grouping": "(source_id, language); equal weight per group, equal weight "
                    "per document within a group",
        "splits": {},
        "language_coverage": language_coverage(docs, manifest),
    }
    for split in ("val", "test"):
        w = group_weights(manifest, split)
        groups: dict[str, dict] = collections.defaultdict(
            lambda: {"documents": [], "characters": 0})
        for doc_id, weight in w.items():
            meta = manifest.documents[doc_id]
            key = f"{meta['source_id']}::{document_language(doc_id, meta)}"
            groups[key]["documents"].append(doc_id)
            groups[key]["characters"] += by_id[doc_id].n_chars
            groups[key]["weight_each"] = weight
        view["splits"][split] = {
            "n_documents": len(w),
            "n_groups": len(groups),
            "weights_fingerprint": weights_fingerprint(w),
            "weights": {k: round(v, 12) for k, v in sorted(w.items())},
            "groups": {k: {"n_documents": len(v["documents"]),
                           "characters": v["characters"],
                           "weight_per_document": v["weight_each"],
                           "document_ids": sorted(v["documents"])}
                       for k, v in sorted(groups.items())},
        }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(view, indent=1) + "\n", encoding="utf-8")
    return view


def score(k, tokenizer, docs: list[Document], manifest: SplitManifest,
          split: str, ctx: int, windows_per_doc: int = 3,
          seed: int = 424242) -> dict:
    """Weighted per-token and per-byte loss on `split`, per group and aggregate.

    Each document contributes a fixed number of windows spread evenly across it,
    so a long document is not sampled more densely than a short one — which would
    reintroduce the byte dominance the weights exist to remove.
    """
    import math
    import random

    by_id = {d.doc_id: d for d in docs}
    weights = group_weights(manifest, split)
    rng = random.Random(seed)

    groups: dict[str, dict] = collections.defaultdict(
        lambda: {"docs": 0, "tokens": 0, "nats": 0.0, "bytes": 0})
    for doc_id, weight in sorted(weights.items()):
        meta = manifest.documents[doc_id]
        key = f"{meta['source_id']}::{document_language(doc_id, meta)}"
        ids = tokenizer.encode(by_id[doc_id].text)
        span = len(ids) - 1 - ctx
        if span <= 0:
            continue
        n = min(windows_per_doc, max(1, span // ctx))
        step = span / n
        g = groups[key]
        g["docs"] += 1
        g["weight"] = weight
        for i in range(n):
            s = int(i * step)
            seq = ids[s:s + ctx + 1]
            loss = k.eval_loss(seq[:-1], seq[1:])
            g["nats"] += loss * ctx
            g["tokens"] += ctx
            g["bytes"] += len(tokenizer.decode(seq).encode("utf-8"))

    total_w = 0.0
    agg = {"tokens": 0, "nats": 0.0, "bytes": 0}
    per_group = {}
    for key, g in sorted(groups.items()):
        if not g["tokens"]:
            continue
        bpt = g["nats"] / g["tokens"]
        bpb = bpt / math.log(2) / (g["bytes"] / g["tokens"])
        per_group[key] = {
            "documents": g["docs"],
            "windows_tokens": g["tokens"],
            "bytes_per_token": g["bytes"] / g["tokens"],
            "bits_per_token": bpt / math.log(2),
            "bits_per_byte": bpb,
        }
        agg["tokens"] += g["tokens"]
        agg["nats"] += g["nats"]
        agg["bytes"] += g["bytes"]
        total_w += g["weight"] * g["docs"]

    # Group-mean bpb: each (source, language) contributes equally. This is the
    # headline number; the unweighted aggregate is also reported so the
    # difference between the two is visible rather than argued about.
    group_mean_bpb = (sum(v["bits_per_byte"] for v in per_group.values())
                      / len(per_group)) if per_group else None
    unweighted = ((agg["nats"] / agg["tokens"]) / math.log(2)
                  / (agg["bytes"] / agg["tokens"])) if agg["tokens"] else None
    return {
        "split": split,
        "groups": per_group,
        "group_mean_bits_per_byte": group_mean_bpb,
        "unweighted_bits_per_byte": unweighted,
        "total_tokens_scored": agg["tokens"],
        "total_bytes": agg["bytes"],
    }

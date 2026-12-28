"""Load approved datasets into the retrieval engine.

This module is the only place that knows about `skyla.data`. It reads the
immutable registry, applies the trust gate, and produces `IndexedCorpus`.

It builds **no registry of its own**. `skyla.data.registry` already stores
versions by content fingerprint and refuses to mutate them; a second catalogue
would drift from the first and there would be two answers to "what is in this
corpus".
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from ..data import holdout as holdout_mod
from ..data import knowledge as K
from ..data import registry as reg
from ..data import review as review_mod
from ..data import secrets as secrets_mod
from ..data import acquired_sources as acq_src
from . import chunk as chunk_mod
from . import text as text_mod
from .metadata import DocMeta
from .retrieval.index import InvertedIndex

# Domains this milestone can serve. `general_knowledge` is absent because no
# approved source exists -- it is reported as empty, not offered as an empty
# collection that returns nothing.
SERVED_DOMAINS = ("mathematics", "science", "language", "multilingual")


@dataclass
class IndexedCorpus:
    """An index plus the metadata needed to cite from it."""
    version: str
    fingerprint: str
    index: InvertedIndex
    chunks: list
    docs: dict[str, DocMeta]
    domains: dict[str, str] = field(default_factory=dict)   # doc_id -> domain
    languages: dict[str, str] = field(default_factory=dict)
    stats: dict = field(default_factory=dict)

    def chunk_by_ord(self, ordn: int):
        """The chunk at index `ordn`, in O(1).

        Built lazily because it duplicates the chunk list references; the index
        and the chunk list are parallel arrays by construction, so this is a
        mapping, not a copy of the text.
        """
        by_ord = self.__dict__.get("_by_ord")
        if by_ord is None:
            by_ord = {c.global_ord: c for c in self.chunks}
            self.__dict__["_by_ord"] = by_ord
        return by_ord.get(ordn)

    def doc_domain(self, doc_id: str) -> str:
        return self.domains.get(doc_id, "")

    def doc_language(self, doc_id: str) -> str:
        return self.languages.get(doc_id, "")

    def coverage(self) -> dict:
        """Per-domain and per-language counts, reported separately.

        Requirement 8: measure language coverage independently and do not infer
        competence from it. One dialogue file in Thai is counted as one file.
        """
        by_domain: dict[str, int] = {}
        by_language: dict[str, int] = {}
        for d in self.docs:
            by_domain[self.doc_domain(d)] = by_domain.get(self.doc_domain(d), 0) + 1
            by_language[self.doc_language(d)] = by_language.get(self.doc_language(d), 0) + 1
        return {"by_domain": by_domain, "by_language": by_language,
                "n_documents": len(self.docs)}


def _domain_for(doc_id: str, dataset_version: str) -> str:
    """Which served domain a document belongs to.

    Derived from the dataset version name, not guessed from content. A version
    is `skyla-<domain>-v7-<fp>`, so the domain is a recorded fact.
    """
    for d in SERVED_DOMAINS:
        if dataset_version.startswith(f"skyla-{d}-"):
            return d
    if dataset_version.startswith("skyla-knowledge-"):
        # The combined corpus mixes domains; each record's doc_id still names
        # its origin source, and the source's primary domain decides.
        src = doc_id.split("#", 1)[0]
        try:
            return acq_src.by_id(src).primary_domain
        except KeyError:
            return ""
    return ""


def _quarantine_for(dv, record, reviews, scans: dict) -> tuple[str, ...]:
    """Reasons a document must not be served.

    Mirrors `skyla.data.selection.select` deliberately. Retrieval has a
    different threat model from training -- a training exclusion can be fixed by
    retraining, a served document has already been read by a user -- so the
    check is duplicated rather than imported. If the two ever disagree, the
    stricter one is correct and the disagreement is a bug worth seeing.
    """
    reasons: list[str] = []
    scan = scans[record.doc_id]
    if scan.blocked:
        reasons.append("blocking_secret")
    if scan.needs_review:
        rec = reviews.for_document(record.doc_id,
                                   reg.sha256_text(record.text))
        if rec is None:
            reasons.append("unreviewed_quarantine")
        elif rec.disposition is review_mod.Disposition.REJECTED:
            reasons.append("rejected_by_review")
        elif rec.disposition is review_mod.Disposition.REDACTED:
            reasons.append("redacted_pending")
        else:
            reasons.append("reviewed_cleared")
    return tuple(reasons)


def load(versions: list[str] | None = None, *,
         root: str = "datasets",
         holdouts: holdout_mod.HoldoutRegistry | None = None,
         reviews: review_mod.ReviewRegistry | None = None,
         with_positions: bool = True,
         include_titles: bool = True) -> IndexedCorpus:
    """Load dataset versions and build one index over them.

    Default versions are the four v7 domain corpora, not the combined one: the
    combined corpus contains the same 454 documents, and indexing both would
    duplicate every chunk.
    """
    reviews = reviews if reviews is not None else review_mod.ReviewRegistry(autoload=False)
    holdouts = holdouts if holdouts is not None else holdout_mod.HoldoutRegistry()

    if versions is None:
        versions = [
            "skyla-mathematics-v7-c8b4ff0b5f5d",
            "skyla-science-v7-91be3fbd0ed1",
            "skyla-language-v7-6cc5f70696c7",
            "skyla-multilingual-v7-7728a31858c5",
        ]

    chunks: list = []
    docs: dict[str, DocMeta] = {}
    domains: dict[str, str] = {}
    languages: dict[str, str] = {}
    scripts: list[str | None] = []
    rejected: dict[str, list[str]] = {}
    protected = holdouts.all_doc_ids()

    for v in versions:
        path = f"{root}/{v.rsplit('-', 1)[0]}/{v}"
        dv = reg.load(path)
        # Scan once per record, not once per gate.
        scans = {r.doc_id: secrets_mod.scan(r.text, path=r.path) for r in dv.records}

        for r in dv.records:
            # A protected benchmark document must never be retrievable: serving
            # it would leak the evaluation set into answers.
            if r.doc_id in protected or reg.sha256_text(r.text) in holdouts.all_text_hashes():
                rejected.setdefault("protected_benchmark", []).append(r.doc_id)
                continue

            q = _quarantine_for(dv, r, reviews, scans)
            if q:
                rejected.setdefault(q[0], []).append(r.doc_id)
                continue

            src = r.doc_id.split("#", 1)[0]
            try:
                info = acq_src.by_id(src)
            except KeyError:
                info = None
            meta = DocMeta(
                doc_id=r.doc_id,
                dataset_version=dv.version,
                dataset_fingerprint=dv.fingerprint,
                source_id=src,
                path=r.path,
                url=(info.origin if info else ""),
                licence_id=r.licence_id,
                licence_verified=bool(r.licence_id) and r.licence_id != "UNKNOWN",
                domain=_domain_for(r.doc_id, dv.version),
                language=_language_for_source(src, r.path),
                script=text_mod.dominant_script(r.text),
                trust="verified",
                collected=(acq_src.COLLECTED_ON if info else ""),
                text_sha256=reg.sha256_text(r.text),
            )
            ok, why = meta.admits()
            if not ok:
                rejected.setdefault(why.split(":")[0], []).append(r.doc_id)
                continue

            docs[r.doc_id] = meta
            domains[r.doc_id] = meta.domain
            languages[r.doc_id] = meta.language
            doc_chunks = chunk_mod.chunk_document(r.doc_id, r.text, r.path)
            for c in doc_chunks:
                chunks.append(replace(c, global_ord=len(chunks)))
                scripts.append(meta.script)

    index = InvertedIndex(with_positions=with_positions).build(chunks, doc_meta=scripts)
    version = ",".join(versions)
    return IndexedCorpus(
        version=version,
        fingerprint=_combined_fingerprint(versions, docs),
        index=index, chunks=chunks, docs=docs, domains=domains,
        languages=languages,
        stats={
            "n_documents": len(docs),
            "n_chunks": len(chunks),
            "rejected": {k: len(v) for k, v in sorted(rejected.items())},
            "rejected_ids": {k: v for k, v in sorted(rejected.items())},
            "chunk_sizes": chunk_mod.chunk_statistics(chunks),
            "index": index.memory_bytes(),
        },
    )


_LANGUAGE_BY_SOURCE = {
    "src7-euclid-heath": "en",
    "src7-biology-textbook": "en",
    "src7-algorithms-python": "en",
}

# The dialogue corpus is per-language, and the language is in the path:
# `chatterbot_corpus/data/<language>/<category>.yml`. Read from the layout
# rather than detecting it -- the source states the language, and a detector
# guess would replace a fact with an estimate. M7 established the same rule.
_LANGUAGE_BY_DIR = {
    "chinese": "zh", "traditionalchinese": "zh-Hant", "japanese": "ja",
    "korean": "ko", "thai": "th", "italian": "it", "dutch": "nl",
    "portuguese": "pt", "spanish": "es", "turkish": "tr", "bengali": "bn",
    "french": "fr", "german": "de", "swedish": "sv", "indonesian": "id",
    "hebrew": "he", "hindi": "hi", "oriya": "or", "russian": "ru",
    "marathi": "mr", "tamil": "ta", "telugu": "te", "urdu": "ur",
    "yoruba": "yo", "hinglish": "hi-Latn", "ukrainian": "uk",
    "persian": "fa", "english": "en",
}


def _language_for_source(source_id: str, path: str = "") -> str:
    """Language of a document.

    For per-language sources the directory is authoritative; for single-language
    sources the source is. Returns "unknown" rather than guessing -- an
    `unknown` label is a fact about the metadata, and a wrong label is a wrong
    fact about the document.
    """
    if source_id in _LANGUAGE_BY_SOURCE:
        return _LANGUAGE_BY_SOURCE[source_id]
    parts = path.replace("\\", "/").split("/")
    for part in reversed(parts[:-1]):
        if part in _LANGUAGE_BY_DIR:
            return _LANGUAGE_BY_DIR[part]
    return "unknown"


def _combined_fingerprint(versions: list[str], docs: dict[str, DocMeta]) -> str:
    """A fingerprint of what was actually indexed -- not of what was requested.

    Two corpora built from the same versions but a different quarantine registry
    have different contents and must not share a fingerprint.
    """
    import hashlib
    h = hashlib.sha256()
    for v in sorted(versions):
        h.update(v.encode()); h.update(b"\0")
    for doc_id in sorted(docs):
        h.update(doc_id.encode()); h.update(b"\0")
        h.update(docs[doc_id].text_sha256.encode()); h.update(b"\0")
    return h.hexdigest()

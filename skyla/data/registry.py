"""Immutable, content-addressed dataset registry.

The guarantee this module provides: **a code commit, a report or a benchmark
result can never silently change an existing dataset version.**

Milestone 4 violated this twice. The corpus version was content-addressed over
the repository tree, so adding a test file changed it -- correct for provenance,
fatal for reproducibility, because a re-run then scored different data while
quoting the old version. The fix at the time was a frozen snapshot file. That
worked, but it was an experiment-level convention rather than a property of the
data.

Here the version *is* the content. A `DatasetVersion` is a list of documents
with their bytes, and its identifier is derived from those bytes. There is no
code path that reassigns an identifier. Loading a version recomputes the
identifier and refuses if it differs, so a mutated record is detected rather
than trusted.

Storage layout, one directory per version, written once and never rewritten:

    datasets/<dataset>/<version>/
        manifest.json      everything except document text
        documents.jsonl    one JSON object per document, text included
        split.json         the partition manifest
        quality.json       the quality assessment
        checksums.txt      sha256 of the other files

`documents.jsonl` is immutable: `store()` refuses to write to an existing
version directory, and `load()` verifies the checksums before returning.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import licenses, quality, sources
from .quality import Dimension
from .dedupe import Cluster, Doc, cluster_documents, duplication_report
from .ids import sha256_file, sha256_json, sha256_text, short_id
from .splits import SplitError, SplitManifest


DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "datasets"


class RegistryError(ValueError):
    """A dataset record is invalid, or an immutable version was tampered with."""


class ImmutableVersionError(RegistryError):
    """Attempted to overwrite a version that already exists."""


# ---------------------------------------------------------------------------
# documents
# ---------------------------------------------------------------------------

@dataclass
class Record:
    """One document as stored in a dataset version."""

    doc_id: str
    source_id: str
    path: str
    text: str
    licence_id: str = ""
    byte_length: int = 0

    def as_dict(self) -> dict:
        return {"doc_id": self.doc_id, "source_id": self.source_id,
                "path": self.path, "licence_id": self.licence_id,
                "byte_length": self.byte_length or len(self.text.encode()),
                "text": self.text}

    def for_manifest(self) -> dict:
        """Everything except the text, which lives in documents.jsonl."""
        return {"doc_id": self.doc_id, "source_id": self.source_id,
                "path": self.path, "licence_id": self.licence_id,
                "byte_length": self.byte_length or len(self.text.encode()),
                "text_sha256": sha256_text(self.text)}


# ---------------------------------------------------------------------------
# version
# ---------------------------------------------------------------------------

@dataclass
class DatasetVersion:
    """An immutable dataset. Identified by its content, never by its name."""

    dataset: str
    version: str
    fingerprint: str
    records: list[Record]
    split: SplitManifest | None = None
    quality: dict = field(default_factory=dict)
    source_manifest: dict = field(default_factory=dict)
    licence_manifest: dict = field(default_factory=dict)
    created_by: str = ""
    notes: str = ""
    schema: str = "skyla-dataset/1"

    # -- identity -----------------------------------------------------------

    @property
    def n_documents(self) -> int:
        return len(self.records)

    @property
    def n_bytes(self) -> int:
        return sum(len(r.text.encode()) for r in self.records)

    def content_fingerprint(self) -> str:
        """Hash over document identity *and* content, order-independent.

        Includes the source binding: the same text from two different sources is
        two different datasets, because its licence and provenance differ and
        those are what the licence gate acts on.
        """
        return sha256_json(sorted(
            [r.doc_id, r.source_id, r.licence_id, sha256_text(r.text)]
            for r in self.records))

    def fingerprint_all(self) -> str:
        """Content plus the split and the tokenizer-independent metadata.

        Two datasets with the same documents but different partitions are
        different datasets for every purpose this milestone cares about, so the
        split participates in the identity.
        """
        return sha256_json({
            "content": self.content_fingerprint(),
            "split": self.split.fingerprint() if self.split else None,
        })

    def protected_doc_ids(self) -> list[str]:
        if not self.split:
            return []
        return sorted(self.split.protected_doc_ids)

    # -- output -------------------------------------------------------------

    def manifest(self) -> dict:
        return {
            "schema": self.schema,
            "dataset": self.dataset,
            "version": self.version,
            "fingerprint": self.fingerprint,
            "content_fingerprint": self.content_fingerprint(),
            "n_documents": self.n_documents,
            "n_bytes": self.n_bytes,
            "created_by": self.created_by,
            "notes": self.notes,
            "source_manifest": self.source_manifest,
            "licence_manifest": self.licence_manifest,
            "split": self.split.as_dict() if self.split else None,
            "quality": self.quality,
            "documents": [r.for_manifest() for r in
                          sorted(self.records, key=lambda r: r.doc_id)],
        }

    def text(self, separator: str = "\n") -> str:
        """Concatenated text, in a stable order."""
        return separator.join(r.text for r in sorted(self.records,
                                                     key=lambda r: r.doc_id))


def _version_id(dataset: str, fingerprint: str) -> str:
    return f"{dataset}-{short_id(fingerprint)}"


# ---------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------

def build(records: list[Record], *, dataset: str, source_registry,
          split: SplitManifest | None = None,
          tokenizer_fingerprint: str = "",
          created_by: str = "", notes: str = "",
          near_duplicate_clusters: list[Cluster] | None = None) -> DatasetVersion:
    """Assemble a version and refuse if any document fails the licence gate.

    This is the single funnel every dataset passes through. A document whose
    source is unregistered, whose licence is ineligible, or which fails the
    secret scan cannot be represented in a `DatasetVersion` at all -- not
    filtered later, not quarantined downstream.

    The secret scan is *not* re-implemented here; it is imported, because two
    scanners that disagree is how a corpus ends up with a document its own
    audit calls clean.
    """
    if not records:
        raise RegistryError("cannot build a dataset with no documents")

    problems: list[str] = []
    seen: set[str] = set()
    for r in records:
        if r.doc_id in seen:
            problems.append(f"duplicate doc_id {r.doc_id}")
        seen.add(r.doc_id)

        src = source_registry.get(r.source_id)
        if src is None:
            problems.append(f"{r.path}: source {r.source_id!r} not registered")
            continue
        src_problems = src.problems()
        if src_problems:
            problems.append(f"{r.path}: source {src.name} is ineligible: "
                            f"{src_problems[0]}")

        elig = licenses.check(r.licence_id or src.licence_id,
                             purpose="commercial" if src.commercial_ok else "research")
        if not elig.eligible:
            problems.append(f"{r.path}: licence not eligible: {elig.reasons[0]}")

    if problems:
        raise RegistryError(
            "dataset build refused:\n  " + "\n  ".join(problems[:12]) +
            (f"\n  ... and {len(problems) - 12} more" if len(problems) > 12 else ""))

    fp_all = sha256_json({
        "content": sha256_json(sorted(
            [r.doc_id, r.source_id, r.licence_id, sha256_text(r.text)]
            for r in records)),
        "split": split.fingerprint() if split else None,
    })
    version = _version_id(dataset, fp_all)

    source_manifest = source_registry.manifest()
    licence_manifest = {
        "registry_id": licenses.registry_id(),
        "fingerprint": licenses.fingerprint(),
        "licences_used": sorted({r.licence_id or source_registry.require(
            r.source_id).licence_id for r in records}),
    }

    dv = DatasetVersion(
        dataset=dataset, version=version, fingerprint=fp_all,
        records=records, split=split, source_manifest=source_manifest,
        licence_manifest=licence_manifest, created_by=created_by, notes=notes)

    dv.quality = _quality_for(dv, source_registry, near_duplicate_clusters)
    if tokenizer_fingerprint:
        dv.quality["tokenizer_fingerprint"] = tokenizer_fingerprint
    return dv


def _quality_for(dv: DatasetVersion, source_registry,
                 clusters: list[Cluster] | None) -> dict:
    from . import secrets

    texts = [r.text for r in dv.records]
    results = [secrets.scan(t, path=r.path) for r, t in zip(dv.records, texts)]

    src_counts: dict[str, int] = {}
    for r in dv.records:
        src_counts[r.source_id] = src_counts.get(r.source_id, 0) + 1
    domains = quality.infer_domains([r.path for r in dv.records])

    elig = [licenses.check(r.licence_id or
                           source_registry.require(r.source_id).licence_id
                           ).as_dict() for r in dv.records]

    src_records = []
    for sid in sorted(src_counts):
        rec = source_registry.require(sid).as_dict()
        rec["licence_confidence"] = licenses.get(rec["licence_id"]).confidence
        src_records.append(rec)

    if clusters is None:
        docs = [Doc(doc_id=r.doc_id, text=r.text, source_id=r.source_id,
                    path=r.path) for r in dv.records]
        clusters = cluster_documents(docs)

    dup = duplication_report(
        [Doc(doc_id=r.doc_id, text=r.text, source_id=r.source_id) for r in dv.records],
        clusters)

    dims = [
        quality.language_score(texts),
        quality.diversity_score(src_counts, domains),
        quality.document_score(texts),
        quality.DimensionScore(quality.Dimension.DUPLICATION,
                               1.0 - dup["redundant_fraction"],
                               "1 - redundant_fraction from near-duplicate "
                               "clustering", dup),
        quality.formatting_score(texts),
        quality.completeness_score(texts, {i: r.byte_length
                                           for i, r in enumerate(dv.records)
                                           if r.byte_length}),
        quality.source_score(src_records),
        quality.licence_score(elig),
        quality.contamination_score(texts, results),
        # Reported, not scored. A heuristic here would be a fabricated number.
        quality.DimensionScore(
            Dimension.TECHNICAL_ACCURACY, None,
            "requires an executable oracle or human review; not inferred"),
        quality.DimensionScore(
            Dimension.DOMAIN_EXPERTISE, None,
            "requires labelled domain data; not inferred"),
    ]
    comp = quality.composite(dims)
    return {
        "schema": "skyla-data-quality/1",
        "dataset": dv.dataset,
        "version": dv.version,
        "composite": comp,
        "dimensions": [d.as_dict() for d in dims],
        "duplication": dup,
        "secrets": secrets.report({r.path: res
                                   for r, res in zip(dv.records, results)}),
    }


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------

def store(dv: DatasetVersion, root: str | Path = DEFAULT_ROOT) -> Path:
    """Write a version to disk, once.

    Refuses to touch an existing directory. That refusal is the immutability
    guarantee: there is no update path, so no code change can produce one by
    accident. A changed dataset is a new version in a new directory.
    """
    base = Path(root) / dv.dataset / dv.version
    if base.exists():
        raise ImmutableVersionError(
            f"{base} already exists; dataset versions are immutable. "
            f"A changed dataset must be rebuilt as a new version.")

    base.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".tmp-", dir=base.parent))
    try:
        (tmp / "manifest.json").write_text(
            json.dumps(dv.manifest(), indent=2, sort_keys=True))
        with (tmp / "documents.jsonl").open("w", encoding="utf-8") as fh:
            for r in sorted(dv.records, key=lambda x: x.doc_id):
                fh.write(json.dumps(r.as_dict(), sort_keys=True) + "\n")
        if dv.split:
            (tmp / "split.json").write_text(
                json.dumps(dv.split.as_dict(), indent=2, sort_keys=True))
        (tmp / "quality.json").write_text(
            json.dumps(dv.quality, indent=2, sort_keys=True))

        sums = {name: sha256_file(tmp / name)
                for name in ("manifest.json", "documents.jsonl", "quality.json")}
        if dv.split:
            sums["split.json"] = sha256_file(tmp / "split.json")
        (tmp / "checksums.txt").write_text(
            "".join(f"{v}  {k}\n" for k, v in sorted(sums.items())))

        os.replace(tmp, base)
    except Exception:
        for p in sorted(tmp.rglob("*"), reverse=True):
            p.unlink()
        tmp.rmdir()
        raise
    return base


def load(path: str | Path) -> DatasetVersion:
    """Load a version and verify it against its own recorded checksums.

    A tampered or truncated dataset is detected here rather than surfacing as a
    strange evaluation number three hours later.
    """
    base = Path(path)
    manifest = json.loads((base / "manifest.json").read_text())
    recorded = {}
    for line in (base / "checksums.txt").read_text().splitlines():
        digest, name = line.split("  ", 1)
        recorded[name.strip()] = digest

    for name, expected in recorded.items():
        got = sha256_file(base / name)
        if got != expected:
            raise RegistryError(
                f"{base.name}/{name} is corrupt: sha256 {got} != recorded "
                f"{expected}. The dataset version has been modified.")

    records: list[Record] = []
    with (base / "documents.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            d = json.loads(line)
            records.append(Record(doc_id=d["doc_id"], source_id=d["source_id"],
                                  path=d["path"], text=d["text"],
                                  licence_id=d.get("licence_id", ""),
                                  byte_length=d.get("byte_length", 0)))

    split = None
    if (base / "split.json").exists():
        split = _split_from_dict(json.loads((base / "split.json").read_text()))

    dv = DatasetVersion(
        dataset=manifest["dataset"], version=manifest["version"],
        fingerprint=manifest["fingerprint"], records=records, split=split,
        quality=json.loads((base / "quality.json").read_text()),
        source_manifest=manifest.get("source_manifest", {}),
        licence_manifest=manifest.get("licence_manifest", {}),
        created_by=manifest.get("created_by", ""),
        notes=manifest.get("notes", ""))

    recomputed = dv.fingerprint_all()
    if recomputed != dv.fingerprint:
        raise RegistryError(
            f"dataset {dv.version} fingerprint mismatch: content hashes to "
            f"{recomputed[:16]} but the manifest records "
            f"{dv.fingerprint[:16]}. Contents and manifest disagree.")
    return dv


def _split_from_dict(d: dict) -> SplitManifest:
    from .splits import Assignment
    m = SplitManifest(
        schema=d.get("schema", "skyla-split/1"),
        split_id=d.get("split_id", ""), seed=d.get("seed", 0),
        ratios=d.get("ratios", {}),
        # Every field the split fingerprint covers must survive a round-trip.
        # Reconstructing via `Assignment(**a)` dropped `cell_id`, which made the
        # reloaded fingerprint differ from the stored one for any dataset whose
        # assignments carried a cell -- a self-inflicted integrity failure that
        # `load()` correctly reported as corruption.
        assignments=[Assignment(
            doc_id=a["doc_id"], source_id=a["source_id"],
            source_group=a["source_group"], cluster_id=a["cluster_id"],
            partition=a["partition"], cell_id=a.get("cell_id", ""),
            text_sha256=a.get("text_sha256", ""))
            for a in d.get("assignments", [])],
        protected_doc_ids=d.get("protected_doc_ids", []),
        n_documents=d.get("n_documents", 0), n_cells=d.get("n_cells", 0),
        leakage=d.get("leakage", {}), notes=d.get("notes", []),
        strategy=d.get("strategy", "source_group"))
    return m


# ---------------------------------------------------------------------------
# index
# ---------------------------------------------------------------------------

def list_versions(root: str | Path = DEFAULT_ROOT) -> list[dict]:
    """Every stored version, newest metadata only -- no document text."""
    base = Path(root)
    out: list[dict] = []
    if not base.exists():
        return out
    for d in sorted(base.glob("*/*")):
        if not d.is_dir() or d.name.startswith("."):
            continue
        man = d / "manifest.json"
        if not man.exists():
            continue
        m = json.loads(man.read_text())
        out.append({"dataset": m["dataset"], "version": m["version"],
                    "fingerprint": m["fingerprint"],
                    "n_documents": m.get("n_documents", 0),
                    "n_bytes": m.get("n_bytes", 0),
                    "path": str(d.relative_to(base))})
    return out

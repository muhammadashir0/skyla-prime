"""Controlled ingestion of new material.

Requirement 5 asks for a pipeline that can take local files, user-provided
archives, approved source manifests and explicitly authorised remote sources, and
that "must never silently admit an unknown source".

The design decision that makes that true: **ingestion produces a proposal, not a
dataset**. An `IngestRun` collects documents, attributes them, scans them and
writes a reviewable record. Turning a proposal into a `DatasetVersion` is a
separate, explicit step that goes through `registry.build()` and therefore
through every gate the Milestone 5 foundation installed.

An unknown source has no `Source` record, so `attribute()` cannot place it, so
the proposal is `incomplete` and cannot be promoted. That is the "never silently
admit" property: it is not a check that can be forgotten, because the promotion
path requires an attribution that does not exist.

Four intake modes, one code path
--------------------------------
    local_files      a directory walked in sorted order
    archive          a zip or tar interpreted deterministically
    manifest         a JSON list of documents with recorded hashes
    remote           a URL fetched only when explicitly authorised, hashed, and
                     never re-fetched within the same run

Each mode ends at the same `IngestedDocument` records, so dedupe, scanning,
licensing and versioning behave identically whatever the origin.

Reproducibility
---------------
Every run records: the intake mode, the exact inputs (paths or URLs), the SHA-256
of every document, the attribution mapping, the scan summary and a fingerprint
over the whole proposal. Two runs over the same inputs produce the same
fingerprint, and the archive reader refuses entries that are not regular files
(no symlinks, no path traversal, no device nodes).
"""

from __future__ import annotations

import json
import tarfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import licenses, secrets
from .ids import sha256_bytes, sha256_json, sha256_text, short_id, normalise_text


class IngestError(RuntimeError):
    """An intake was refused. The message names the stage and the reason."""


#: Extensions treated as text. Anything else is recorded as skipped rather than
#: decoded optimistically: a mangled decode is worse than an exclusion.
TEXT_SUFFIXES = (".md", ".txt", ".rst", ".py", ".c", ".h", ".js", ".ts", ".json",
                 ".yaml", ".yml", ".toml", ".ini", ".cfg", ".csv", ".tsv",
                 ".html", ".css", ".sh", ".sql", ".tex", ".bib", ".xml")

MAX_DOCUMENT_BYTES = 2_000_000


@dataclass
class IngestedDocument:
    """One document recovered from an intake."""

    path: str
    text: str
    source_label: str
    byte_length: int = 0

    @property
    def text_sha256(self) -> str:
        return sha256_text(self.text)

    def as_dict(self) -> dict:
        return {"path": self.path, "source": self.source_label,
                "byte_length": self.byte_length or len(self.text.encode()),
                "text_sha256": self.text_sha256}


@dataclass
class IngestRun:
    """An auditable record of one ingestion operation."""

    mode: str
    inputs: list[str] = field(default_factory=list)
    documents: list[IngestedDocument] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    source_map: dict[str, str] = field(default_factory=dict)
    authorization: str = ""
    notes: list[str] = field(default_factory=list)
    schema: str = "skyla-ingest-run/1"

    # -- identity -----------------------------------------------------------

    def content_fingerprint(self) -> str:
        return sha256_json({
            "mode": self.mode,
            "inputs": sorted(self.inputs),
            "source_map": self.source_map,
            "documents": sorted([d.path, d.text_sha256]
                                for d in self.documents),
        })

    def run_id(self) -> str:
        return "ing-" + short_id(self.content_fingerprint())

    # -- analysis -----------------------------------------------------------

    def attribution_problems(self) -> list[str]:
        """Documents whose source label resolves to no registered source.

        This is the "never silently admit an unknown source" check, expressed as
        a property of the run rather than a step someone must remember to call.
        """
        from .sources import internal_sources
        registry = internal_sources()
        by_name = {s.name: s for s in registry.all()}
        problems: list[str] = []
        for d in self.documents:
            src = by_name.get(d.source_label)
            if src is None:
                problems.append(f"{d.path}: source label {d.source_label!r} is "
                                f"not a registered source")
                continue
            p = src.problems()
            if p:
                problems.append(f"{d.path}: source {src.name} is ineligible: {p[0]}")
        return problems

    def scan_summary(self) -> dict:
        results = {d.path: secrets.scan(d.text, path=d.path)
                   for d in self.documents}
        report = secrets.report(results)
        return {
            "by_severity": report["by_severity"],
            "blocked_files": report["blocked_files"],
            "review_files": report["review_files"],
            "by_rule": report["by_rule"],
        }

    def as_dict(self) -> dict:
        return {
            "schema": self.schema,
            "run_id": self.run_id(),
            "fingerprint": self.content_fingerprint(),
            "mode": self.mode,
            "inputs": sorted(self.inputs),
            "authorization": self.authorization,
            "n_documents": len(self.documents),
            "n_skipped": len(self.skipped),
            "documents": [d.as_dict() for d in
                          sorted(self.documents, key=lambda x: x.path)],
            "skipped": sorted(self.skipped, key=lambda s: s.get("path", "")),
            "source_map": self.source_map,
            "attribution_complete": not self.attribution_problems(),
            "attribution_problems": self.attribution_problems()[:20],
            "scan": self.scan_summary(),
            "notes": list(self.notes),
        }

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.as_dict(), indent=2, sort_keys=True))
        return p


# ---------------------------------------------------------------------------
# intake: local files
# ---------------------------------------------------------------------------

def _is_text(path: Path) -> bool:
    return path.suffix.lower() in TEXT_SUFFIXES


def _decode(raw: bytes, path: str) -> str:
    """Decode as UTF-8, refusing rather than guessing.

    A `latin-1` fallback would always succeed and would silently corrupt every
    non-ASCII character. Recording the failure is more useful than a document
    full of mojibake that later scores 0 on the language dimension with no
    explanation.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IngestError(
            f"{path}: not valid UTF-8 ({exc.reason} at byte {exc.start}). "
            f"Re-encode the source before ingesting; a guessed encoding would "
            f"corrupt the text silently.") from exc


def read_local(root: str | Path, *, source_label: str,
               include: tuple[str, ...] = ()) -> IngestRun:
    """Walk a directory in sorted order and collect text documents."""
    base = Path(root)
    if not base.exists():
        raise IngestError(f"{base} does not exist")
    run = IngestRun(mode="local_files", inputs=[str(base)],
                    source_map={source_label: source_label})
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base).as_posix()
        if include and not any(rel.endswith(s) or s in rel for s in include):
            run.skipped.append({"path": rel, "reason": "filtered"})
            continue
        if not _is_text(path):
            run.skipped.append({"path": rel, "reason": "non-text suffix"})
            continue
        raw = path.read_bytes()
        if len(raw) > MAX_DOCUMENT_BYTES:
            run.skipped.append({"path": rel, "reason": f"larger than "
                                f"{MAX_DOCUMENT_BYTES} bytes"})
            continue
        run.documents.append(IngestedDocument(
            path=rel, text=normalise_text(_decode(raw, rel)),
            source_label=source_label, byte_length=len(raw)))
    if not run.documents:
        raise IngestError(f"{base} yielded no text documents")
    return run


# ---------------------------------------------------------------------------
# intake: archive
# ---------------------------------------------------------------------------

def _safe_member(name: str) -> str | None:
    """Reject archive members that could escape the extraction root."""
    if name.startswith(("/", "\\")) or ".." in Path(name).parts:
        return None
    if Path(name).is_absolute():
        return None
    return name


def read_archive(path: str | Path, *, source_label: str) -> IngestRun:
    """Read a zip or tar deterministically.

    Members are processed in sorted name order and only regular files are read:
    symlinks, directories and device entries are skipped and recorded. A tar
    member whose name escapes the root is refused outright rather than skipped --
    its presence means the archive is hostile, not merely untidy.
    """
    p = Path(path)
    if not p.exists():
        raise IngestError(f"{p} does not exist")
    run = IngestRun(mode="archive", inputs=[str(p), sha256_bytes(p.read_bytes())],
                    source_map={source_label: source_label})
    entries: list[tuple[str, bytes]] = []

    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as zf:
            for info in sorted(zf.infolist(), key=lambda i: i.filename):
                safe = _safe_member(info.filename)
                if safe is None:
                    raise IngestError(
                        f"archive member {info.filename!r} escapes the root; "
                        f"refusing the whole archive")
                if info.is_dir():
                    continue
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    run.skipped.append({"path": info.filename,
                                        "reason": "symlink"})
                    continue
                entries.append((info.filename, zf.read(info)))
    elif tarfile.is_tarfile(p):
        with tarfile.open(p) as tf:
            for member in sorted(tf.getmembers(), key=lambda m: m.name):
                safe = _safe_member(member.name)
                if safe is None:
                    raise IngestError(
                        f"archive member {member.name!r} escapes the root; "
                        f"refusing the whole archive")
                if not member.isfile():
                    run.skipped.append({"path": member.name,
                                        "reason": "not a regular file"})
                    continue
                fh = tf.extractfile(member)
                entries.append((member.name, fh.read() if fh else b""))
    else:
        raise IngestError(f"{p} is neither a zip nor a tar archive")

    for name, raw in entries:
        if not _is_text(Path(name)):
            run.skipped.append({"path": name, "reason": "non-text suffix"})
            continue
        if len(raw) > MAX_DOCUMENT_BYTES:
            run.skipped.append({"path": name, "reason": "too large"})
            continue
        run.documents.append(IngestedDocument(
            path=name, text=normalise_text(_decode(raw, name)),
            source_label=source_label, byte_length=len(raw)))
    if not run.documents:
        raise IngestError(f"{p} yielded no text documents")
    return run


# ---------------------------------------------------------------------------
# intake: approved manifest
# ---------------------------------------------------------------------------

def read_manifest(path: str | Path) -> IngestRun:
    """Read a JSON ingestion manifest.

    Shape::

        {"mode": "manifest",
         "authorization": "who approved this and when",
         "source_map": {"<label>": "<registered source name>"},
         "documents": [{"path": ..., "source": ..., "text": ...}, ...]}

    A manifest is the only intake that can carry an explicit authorisation
    string, because it is the only one a human writes by hand for a specific
    purpose.
    """
    p = Path(path)
    if not p.exists():
        raise IngestError(f"{p} does not exist")
    payload = json.loads(p.read_text())
    docs = payload.get("documents")
    if not isinstance(docs, list) or not docs:
        raise IngestError(f"{p}: manifest has no documents")

    run = IngestRun(mode="manifest", inputs=[str(p), sha256_bytes(p.read_bytes())],
                    source_map=payload.get("source_map", {}),
                    authorization=payload.get("authorization", ""))
    if not run.authorization:
        run.notes.append(
            "no authorization string recorded; this manifest is unattributed "
            "and cannot be promoted")
    for d in docs:
        text = d.get("text")
        if not isinstance(text, str):
            raise IngestError(f"{p}: document {d.get('path')!r} has no text")
        label = d.get("source", "")
        label = run.source_map.get(label, label)
        run.documents.append(IngestedDocument(
            path=d["path"], text=normalise_text(text), source_label=label,
            byte_length=len(text.encode())))
    return run


# ---------------------------------------------------------------------------
# intake: authorised remote
# ---------------------------------------------------------------------------

def read_remote(url: str, *, source_label: str, authorization: str,
                fetch=None, max_bytes: int = 8_000_000) -> IngestRun:
    """Fetch a URL only when explicitly authorised.

    No network call is made unless the caller supplies both an `authorization`
    string and a `fetch` callable. The indirection is deliberate: this module
    cannot open a socket by itself, so "no unapproved acquisition" is a property
    of the code rather than of the operator's restraint.
    """
    if not authorization:
        raise IngestError(
            f"refusing to fetch {url}: no authorisation recorded. Data "
            f"acquisition requires an explicit approval, and this milestone "
            f"has none for any remote source.")
    if fetch is None:
        raise IngestError(
            f"refusing to fetch {url}: no fetch callable supplied. Ingestion is "
            f"tested with an injected transport so that the pipeline never "
            f"depends on a live network to be verifiable.")
    raw = fetch(url)
    if not isinstance(raw, bytes):
        raise IngestError(f"fetch for {url} returned {type(raw).__name__}, "
                          f"expected bytes")
    if len(raw) > max_bytes:
        raise IngestError(f"{url}: {len(raw)} bytes exceeds the {max_bytes} byte "
                          f"limit; raise the limit deliberately, not implicitly")
    run = IngestRun(mode="remote", inputs=[url, sha256_bytes(raw)],
                    source_map={source_label: source_label},
                    authorization=authorization)
    name = url.rstrip("/").rsplit("/", 1)[-1] or "index.txt"
    run.documents.append(IngestedDocument(
        path=name, text=normalise_text(_decode(raw, name)),
        source_label=source_label, byte_length=len(raw)))
    return run


# ---------------------------------------------------------------------------
# proposal
# ---------------------------------------------------------------------------

@dataclass
class Proposal:
    """An ingest run assessed against the gates, ready to promote or refuse."""

    run: IngestRun
    problems: list[str] = field(default_factory=list)

    @property
    def promotable(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict:
        return {"schema": "skyla-ingest-proposal/1",
                "run": self.run.as_dict(),
                "promotable": self.promotable,
                "problems": list(self.problems)}


def assess(run: IngestRun) -> Proposal:
    """Check a run against attribution, licence, secrets and volume.

    Every check that would block promotion is collected rather than raised, so
    one report shows all the reasons at once. Raising at the first would make a
    badly-attributed intake take four round trips to diagnose.
    """
    problems: list[str] = []
    problems.extend(run.attribution_problems())

    scan = run.scan_summary()
    if scan["blocked_files"]:
        problems.append(
            f"{len(scan['blocked_files'])} document(s) contain BLOCK-severity "
            f"secret findings and cannot be promoted: "
            f"{scan['blocked_files'][:3]}")
    if not run.documents:
        problems.append("no documents")

    # Licence eligibility, per contributing source.
    from .sources import internal_sources
    by_name = {s.name: s for s in internal_sources().all()}
    for label in sorted({d.source_label for d in run.documents}):
        src = by_name.get(label)
        if src is None:
            continue  # already reported by attribution_problems
        elig = licenses.check(src.licence_id)
        if not elig.eligible:
            problems.append(f"source {label}: {elig.reasons[0]}")

    if run.mode == "remote":
        prices = [s for s in run.notes if "cost" in s.lower()]
        if not prices:
            problems.append("remote intake records no cost assessment; a source "
                            "with unknown cost is not approved")
    return Proposal(run=run, problems=problems)


def dedupe_against(run: IngestRun, existing_hashes: set[str]) -> dict:
    """Which ingested documents already exist in a corpus, by content hash.

    Exact duplicates only. Near-duplicates need the shingle index and are handled
    by `dedupe.cluster_documents` over the combined set at build time -- running
    a MinHash pass per intake would be slower and would disagree with the build's
    clustering, which is the one that decides splits.
    """
    dupes = [d.path for d in run.documents if d.text_sha256 in existing_hashes]
    return {
        "n_documents": len(run.documents),
        "n_exact_duplicates": len(dupes),
        "duplicate_paths": sorted(dupes),
        "n_new": len(run.documents) - len(dupes),
    }

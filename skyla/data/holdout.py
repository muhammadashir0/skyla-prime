"""Protected evaluation sets.

A benchmark holdout has one job: to be unavailable to the training pipeline.
Milestone 4 found that the corpus it had been scoring against was 99% present
in the model's training text -- not because anyone decided to train on the
benchmark, but because nothing was in a position to say no.

This module is that position. A holdout is registered by:

  * document ids, so a document cannot be re-added under a new path;
  * a text fingerprint per document, so a near-identical copy is caught;
  * the dataset version it came from, so provenance is traceable;
  * a password-free, human-readable reason, because "protected" with no reason
    becomes "protected until it is inconvenient".

Training checks against it by both id and content fingerprint. Content is the
part that matters: a re-collected corpus will have new ids for the same text.

The registry is append-only. Deregistering is deliberate and recorded, because
silently un-protecting a benchmark is indistinguishable from leaking it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .ids import sha256_json, sha256_text, short_id


DEFAULT_PATH = Path(__file__).resolve().parents[2] / "datasets" / "holdout.json"


class HoldoutError(ValueError):
    """A holdout document was found where it must not be."""


@dataclass
class ProtectedDoc:
    doc_id: str
    text_sha256: str
    path: str = ""
    source_id: str = ""

    def as_dict(self) -> dict:
        return {"doc_id": self.doc_id, "text_sha256": self.text_sha256,
                "path": self.path, "source_id": self.source_id}


@dataclass
class ProtectedSet:
    """One registered holdout."""

    name: str
    purpose: str
    documents: list[ProtectedDoc] = field(default_factory=list)
    dataset_version: str = ""
    registered_on: str = ""
    registered_by: str = ""
    holdout_id: str = ""
    retired: bool = False
    retirement_reason: str = ""

    def __post_init__(self) -> None:
        if not self.holdout_id:
            self.holdout_id = "hold-" + short_id(sha256_json({
                "name": self.name, "purpose": self.purpose,
                "docs": sorted(d.doc_id for d in self.documents),
            }))

    @property
    def doc_ids(self) -> set[str]:
        return {d.doc_id for d in self.documents}

    @property
    def text_hashes(self) -> set[str]:
        return {d.text_sha256 for d in self.documents}

    def as_dict(self) -> dict:
        return {
            "holdout_id": self.holdout_id,
            "name": self.name,
            "purpose": self.purpose,
            "dataset_version": self.dataset_version,
            "registered_on": self.registered_on,
            "registered_by": self.registered_by,
            "n_documents": len(self.documents),
            "fingerprint": self.fingerprint(),
            "retired": self.retired,
            "retirement_reason": self.retirement_reason,
            "documents": [d.as_dict() for d in
                          sorted(self.documents, key=lambda d: d.doc_id)],
        }

    def fingerprint(self) -> str:
        return sha256_json(sorted([d.doc_id, d.text_sha256]
                                  for d in self.documents))


class HoldoutRegistry:
    """The set of protected evaluation sets. Append-only."""

    def __init__(self, path: str | Path | None = None, *,
                 autoload: bool = True) -> None:
        """Load the registry at `path`.

        Constructing a registry on an existing file reads it. The alternative --
        an empty registry that silently reports "nothing is protected" -- is the
        most dangerous possible default for an access gate, because every check
        against it passes. `autoload=False` exists for tests that deliberately
        want a blank registry in a temporary directory.
        """
        self.path = Path(path) if path else DEFAULT_PATH
        self._sets: list[ProtectedSet] = []
        if autoload and self.path.exists():
            self._read()

    # -- persistence --------------------------------------------------------

    def register(self, ps: ProtectedSet, *, persist: bool = True) -> ProtectedSet:
        for existing in self._sets:
            if existing.name == ps.name and not existing.retired:
                raise HoldoutError(
                    f"a live holdout named {ps.name!r} already exists "
                    f"({existing.holdout_id}); retire it first")
            if existing.holdout_id == ps.holdout_id and not existing.retired:
                raise HoldoutError(f"holdout {ps.holdout_id} already registered")
        self._sets.append(ps)
        if persist:
            self.save()
        return ps

    def retire(self, name: str, *, reason: str) -> ProtectedSet:
        for ps in self._sets:
            if ps.name == name and not ps.retired:
                if not reason.strip():
                    raise HoldoutError("retiring a holdout requires a reason")
                ps.retired = True
                ps.retirement_reason = reason
                self.save()
                return ps
        raise HoldoutError(f"no live holdout named {name!r}")

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": "skyla-holdout-registry/1",
            "sets": [s.as_dict() for s in self._sets],
        }
        payload["fingerprint"] = sha256_json(
            [s.as_dict() for s in self._sets])
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True))
        tmp.replace(self.path)
        return self.path

    def _read(self) -> None:
        self._sets = []
        payload = json.loads(self.path.read_text())
        recorded = payload.get("fingerprint")
        if recorded:
            actual = sha256_json([dict(s) for s in payload.get("sets", [])])
            if actual != recorded:
                raise HoldoutError(
                    f"{self.path} has been modified: recorded fingerprint "
                    f"{recorded[:16]} but contents hash to {actual[:16]}. The "
                    f"protection list is not the one that was registered.")
        for s in payload.get("sets", []):
            self._sets.append(ProtectedSet(
                name=s["name"], purpose=s["purpose"],
                documents=[ProtectedDoc(**d) for d in s.get("documents", [])],
                dataset_version=s.get("dataset_version", ""),
                registered_on=s.get("registered_on", ""),
                registered_by=s.get("registered_by", ""),
                holdout_id=s.get("holdout_id", ""),
                retired=s.get("retired", False),
                retirement_reason=s.get("retirement_reason", "")))

    @classmethod
    def load(cls, path: str | Path | None = None) -> "HoldoutRegistry":
        return cls(path)

    # -- queries ------------------------------------------------------------

    def live(self) -> list[ProtectedSet]:
        return [s for s in self._sets if not s.retired]

    def all_doc_ids(self) -> set[str]:
        out: set[str] = set()
        for s in self.live():
            out |= s.doc_ids
        return out

    def all_text_hashes(self) -> set[str]:
        out: set[str] = set()
        for s in self.live():
            out |= s.text_hashes
        return out

    def fingerprint(self) -> str:
        return sha256_json([s.as_dict() for s in self.live()])

    def summary(self) -> dict:
        return {
            "schema": "skyla-holdout-summary/1",
            "n_sets": len(self.live()),
            "fingerprint": self.fingerprint(),
            "sets": [{"holdout_id": s.holdout_id, "name": s.name,
                      "n_documents": len(s.documents),
                      "dataset_version": s.dataset_version}
                     for s in self.live()],
        }

    # -- the check ----------------------------------------------------------

    def find_contamination(self, doc_ids: list[str],
                           texts: list[str] | None = None) -> dict:
        """Which protected documents appear in this input, by id or by content.

        Both tests run. Ids catch a re-used record; content hashes catch a
        re-collected or re-pathed copy of the same text, which is the case a
        re-freeze would produce.
        """
        ids = set(doc_ids)
        hash_hits: dict[str, str] = {}
        if texts:
            protected_hashes = self.all_text_hashes()
            for t in texts:
                h = sha256_text(t)
                if h in protected_hashes:
                    hash_hits[h] = next(
                        (s.name for s in self.live() if h in s.text_hashes), "")
        id_hits = sorted(ids & self.all_doc_ids())
        return {
            "doc_id_hits": id_hits,
            "content_hash_hits": sorted(hash_hits),
            "sets_involved": sorted({hash_hits[h] for h in hash_hits} |
                                    {s.name for s in self.live()
                                     if s.doc_ids & ids}),
            "contaminated": bool(id_hits or hash_hits),
        }

    def assert_clean(self, doc_ids: list[str], texts: list[str] | None = None,
                     *, context: str = "training") -> None:
        """Raise if any protected document is present."""
        found = self.find_contamination(doc_ids, texts)
        if found["contaminated"]:
            raise HoldoutError(
                f"{context} input contains {len(found['doc_id_hits'])} protected "
                f"document id(s) and {len(found['content_hash_hits'])} protected "
                f"content hash(es) from holdout(s) "
                f"{found['sets_involved']}. A benchmark holdout cannot be used "
                f"for {context}.")

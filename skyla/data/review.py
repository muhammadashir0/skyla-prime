"""Human review and quarantine.

Milestone 5 established that a REVIEW-severity secret finding is *quarantined*,
not dropped. It did not establish that quarantined material stays out of
training, and a check of the shipped dataset showed it did not: 13 of the 34
review findings sat in the `train` partition.

That is the gap this module closes. Quarantine becomes an admission rule rather
than a label in a report:

  * a document whose scan produced a REVIEW finding cannot be trained on until a
    review is recorded;
  * a review is a named human's decision with a disposition, a rationale and a
    timestamp, written to an append-only registry;
  * the admission gate refuses a dataset whose training partition still contains
    an unreviewed document.

Dispositions, and what each permits
-----------------------------------
`accepted`      the finding is benign (a placeholder, a documented test vector).
                The document may be trained on. Rationale required.
`redacted`      the material must be altered before use. The document is
                excluded; a redacted replacement is a new document with a new
                hash.
`rejected`      the material is unsafe. The document is excluded permanently.

There is deliberately no `skip` disposition and no "review later". An unreviewed
document is not in an ambiguous state -- it is excluded, which is the safe
default and the one that requires no trust.

Why a registry rather than a flag in the dataset
------------------------------------------------
Because a review is evidence about a *document*, not about a dataset version. The
same document can appear in a later corpus version, and re-reviewing it every
time would make the review worthless. Keying on the document's content hash means
a disposition follows the text, and a *changed* text inherits nothing.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .ids import sha256_json, short_id


class ReviewError(ValueError):
    """A review was malformed, or a quarantined document reached training."""


class Disposition(str, Enum):
    ACCEPTED = "accepted"
    REDACTED = "redacted"
    REJECTED = "rejected"


#: Dispositions that permit training on the document as-is.
TRAINABLE_DISPOSITIONS = frozenset({Disposition.ACCEPTED})


@dataclass
class ReviewRecord:
    """One named human's disposition on one document."""

    doc_id: str
    text_sha256: str
    disposition: Disposition
    reviewer: str
    rationale: str
    rules: list[str] = field(default_factory=list)
    reviewed_on: str = ""
    path: str = ""
    review_id: str = ""

    def __post_init__(self) -> None:
        if not self.reviewed_on:
            self.reviewed_on = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if not self.review_id:
            self.review_id = "rev-" + short_id(sha256_json({
                "doc_id": self.doc_id, "sha": self.text_sha256,
                "disposition": self.disposition.value,
                "reviewer": self.reviewer}))

    def problems(self) -> list[str]:
        out: list[str] = []
        if not self.reviewer.strip():
            out.append("no reviewer named; an anonymous disposition is not a review")
        if len(self.rationale.strip()) < 20:
            out.append("rationale is too short to be auditable (min 20 chars)")
        if not self.text_sha256:
            out.append("no content hash; a disposition must bind to specific text")
        if self.disposition is not Disposition.ACCEPTED and not self.rationale:
            out.append("exclusion requires a rationale")
        return out

    def as_dict(self) -> dict:
        return {
            "review_id": self.review_id, "doc_id": self.doc_id,
            "text_sha256": self.text_sha256,
            "disposition": self.disposition.value,
            "reviewer": self.reviewer, "rationale": self.rationale,
            "rules": list(self.rules), "reviewed_on": self.reviewed_on,
            "path": self.path,
        }

    @property
    def trainable(self) -> bool:
        return self.disposition in TRAINABLE_DISPOSITIONS


class ReviewRegistry:
    """Append-only record of review dispositions.

    Loading verifies the recorded fingerprint, so a review list cannot be edited
    to convert a `rejected` into an `accepted` without the file failing to load.
    """

    def __init__(self, path: str | Path | None = None, *,
                 autoload: bool = True) -> None:
        self.path = Path(path) if path else None
        self._records: list[ReviewRecord] = []
        if autoload and self.path and self.path.exists():
            self._read()

    # -- persistence --------------------------------------------------------

    def _read(self) -> None:
        payload = json.loads(self.path.read_text())
        recorded = payload.get("fingerprint")
        if recorded:
            actual = sha256_json(payload.get("reviews", []))
            if actual != recorded:
                raise ReviewError(
                    f"{self.path} has been modified: recorded fingerprint "
                    f"{recorded[:16]} but contents hash to {actual[:16]}")
        self._records = []
        for d in payload.get("reviews", []):
            self._records.append(ReviewRecord(
                doc_id=d["doc_id"], text_sha256=d["text_sha256"],
                disposition=Disposition(d["disposition"]),
                reviewer=d["reviewer"], rationale=d["rationale"],
                rules=d.get("rules", []), reviewed_on=d.get("reviewed_on", ""),
                path=d.get("path", ""), review_id=d.get("review_id", "")))

    def save(self, path: str | Path | None = None) -> Path:
        target = Path(path) if path else self.path
        if target is None:
            raise ReviewError("no path for review registry")
        target.parent.mkdir(parents=True, exist_ok=True)
        reviews = [r.as_dict() for r in self._records]
        target.write_text(json.dumps({
            "schema": "skyla-review-registry/1",
            "fingerprint": sha256_json(reviews),
            "n_reviews": len(reviews),
            "reviews": reviews,
        }, indent=2, sort_keys=True))
        return target

    # -- recording ----------------------------------------------------------

    def record(self, rec: ReviewRecord, *, persist: bool = True) -> ReviewRecord:
        problems = rec.problems()
        if problems:
            raise ReviewError(
                f"cannot record a review for {rec.doc_id}: {problems[0]}")
        for existing in self._records:
            if (existing.doc_id == rec.doc_id and
                    existing.text_sha256 == rec.text_sha256 and
                    existing.disposition != rec.disposition):
                raise ReviewError(
                    f"{rec.doc_id} already has a {existing.disposition.value} "
                    f"disposition from {existing.reviewer}. Append-only: a "
                    f"reversal is a new review of a new disposition, recorded "
                    f"as such rather than by overwriting.")
        self._records.append(rec)
        if persist:
            self.save()
        return rec

    # -- queries ------------------------------------------------------------

    def all(self) -> list[ReviewRecord]:
        return list(self._records)

    def for_document(self, doc_id: str, text_sha256: str) -> ReviewRecord | None:
        """The latest disposition binding this exact text."""
        found = [r for r in self._records
                 if r.doc_id == doc_id and r.text_sha256 == text_sha256]
        return found[-1] if found else None

    def fingerprint(self) -> str:
        return sha256_json([r.as_dict() for r in self._records])

    def summary(self) -> dict:
        by_disp: dict[str, int] = {}
        for r in self._records:
            by_disp[r.disposition.value] = by_disp.get(r.disposition.value, 0) + 1
        return {
            "schema": "skyla-review-summary/1",
            "n_reviews": len(self._records),
            "by_disposition": dict(sorted(by_disp.items())),
            "fingerprint": self.fingerprint(),
            "reviewers": sorted({r.reviewer for r in self._records}),
        }


# ---------------------------------------------------------------------------
# the gate
# ---------------------------------------------------------------------------

def unresolved(documents: list[tuple[str, str, object]],
               registry: ReviewRegistry) -> dict:
    """Which documents are quarantined and not yet dispositioned.

    `documents` is (doc_id, text_sha256, ScanResult). A document is unresolved
    when its scan produced a REVIEW finding and no `accepted` review binds its
    exact content hash.

    A review of *different* text does not resolve it -- the hash is the binding,
    so an edited document is a new document and inherits no disposition.
    """
    from .secrets import Severity

    pending: list[dict] = []
    for doc_id, text_sha256, result in documents:
        findings = getattr(result, "findings", [])
        rules = sorted({f.rule for f in findings
                        if f.severity is Severity.REVIEW})
        if not rules:
            continue
        rec = registry.for_document(doc_id, text_sha256)
        if rec is not None and rec.trainable:
            continue
        pending.append({
            "doc_id": doc_id,
            "text_sha256": text_sha256,
            "rules": rules,
            "path": getattr(result, "path", ""),
            "disposition": rec.disposition.value if rec else None,
        })
    return {
        "n_unresolved": len(pending),
        "unresolved": pending,
        "resolved": False if pending else True,
    }


def assert_no_unreviewed(documents: list[tuple[str, str, object]],
                         registry: ReviewRegistry, *, context: str) -> None:
    """Raise if any quarantined document is about to enter training."""
    report = unresolved(documents, registry)
    if report["n_unresolved"]:
        sample = report["unresolved"][:3]
        raise ReviewError(
            f"{context} would train on {report['n_unresolved']} document(s) "
            f"that carry unresolved REVIEW findings. Quarantine is not a "
            f"label; these must be dispositioned by a named reviewer before "
            f"use. First: {[(s['doc_id'], s['rules']) for s in sample]}")

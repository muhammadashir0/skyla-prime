"""Selecting a trainable subset from a dataset version.

Requirement 2 of this milestone: review-quarantined documents must stay out of
training. Requirement 7: protected benchmark material must stay out of training.
Both are statements about *which documents a run reads*, and both were previously
enforced only at the level of "the whole dataset is refused".

A dataset that holds a protected evaluation partition is not unusable -- it is a
dataset with a partition that must not be read. Refusing it wholesale makes
people stop registering benchmarks; admitting it wholesale leaks. This module
computes the readable subset explicitly and returns the reasons for every
exclusion, so the result is a decision with evidence rather than a filter.

The output is a `Selection`: doc ids, the excluded ids with reasons, and a
fingerprint over the readable set. A training run records that fingerprint, so
"which documents did this run actually read" is answerable afterwards even though
the dataset contains more.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import review as review_mod
from .holdout import HoldoutRegistry
from .ids import sha256_json, sha256_text
from .registry import DatasetVersion
from . import secrets as secrets_mod


EXCLUSION_REASONS = (
    "not_in_partition",
    "protected_benchmark",
    "unreviewed_quarantine",
    "rejected_by_review",
    "redacted_pending",
    "blocking_secret",
)


@dataclass
class Selection:
    """The documents a run may read, and why the others may not."""

    dataset_version: str
    dataset_fingerprint: str
    partition: str
    doc_ids: list[str] = field(default_factory=list)
    excluded: dict[str, list[str]] = field(default_factory=dict)
    n_candidates: int = 0

    @property
    def n_selected(self) -> int:
        return len(self.doc_ids)

    def fingerprint(self) -> str:
        return sha256_json({
            "dataset": self.dataset_version,
            "dataset_fingerprint": self.dataset_fingerprint,
            "partition": self.partition,
            "doc_ids": sorted(self.doc_ids),
        })

    def selection_id(self) -> str:
        from .ids import short_id
        return "sel-" + short_id(self.fingerprint())

    def as_dict(self) -> dict:
        return {
            "schema": "skyla-training-selection/1",
            "selection_id": self.selection_id(),
            "fingerprint": self.fingerprint(),
            "dataset_version": self.dataset_version,
            "dataset_fingerprint": self.dataset_fingerprint,
            "partition": self.partition,
            "n_candidates": self.n_candidates,
            "n_selected": self.n_selected,
            "excluded_counts": {k: len(v) for k, v in sorted(self.excluded.items())},
            "excluded": {k: sorted(v) for k, v in sorted(self.excluded.items())},
            "doc_ids": sorted(self.doc_ids),
        }


def select(dv: DatasetVersion, *, partition: str = "train",
           holdouts: HoldoutRegistry | None = None,
           reviews: review_mod.ReviewRegistry | None = None,
           scan: bool = True) -> Selection:
    """Compute the readable subset of `partition`.

    Every exclusion is recorded with the reason it happened, and a document can
    appear under more than one reason -- the first match wins for selection, but
    nothing is hidden.
    """
    if dv.split is None:
        raise ValueError(f"{dv.version} has no split; nothing is selectable")
    holdouts = holdouts if holdouts is not None else HoldoutRegistry()
    reviews = reviews if reviews is not None else review_mod.ReviewRegistry()

    in_partition = set(dv.split.partition_ids(partition))
    protected_ids = holdouts.all_doc_ids()
    protected_hashes = holdouts.all_text_hashes()

    excluded: dict[str, list[str]] = {}
    selected: list[str] = []

    def exclude(reason: str, doc_id: str) -> None:
        excluded.setdefault(reason, []).append(doc_id)

    for r in dv.records:
        if r.doc_id not in in_partition:
            exclude("not_in_partition", r.doc_id)
            continue
        if r.doc_id in protected_ids or sha256_text(r.text) in protected_hashes:
            exclude("protected_benchmark", r.doc_id)
            continue

        if scan:
            result = secrets_mod.scan(r.text, path=r.path)
            if result.blocked:
                exclude("blocking_secret", r.doc_id)
                continue
            if result.needs_review:
                rec = reviews.for_document(r.doc_id, sha256_text(r.text))
                if rec is None:
                    exclude("unreviewed_quarantine", r.doc_id)
                    continue
                if rec.disposition is review_mod.Disposition.REJECTED:
                    exclude("rejected_by_review", r.doc_id)
                    continue
                if rec.disposition is review_mod.Disposition.REDACTED:
                    exclude("redacted_pending", r.doc_id)
                    continue

        selected.append(r.doc_id)

    sel = Selection(
        dataset_version=dv.version, dataset_fingerprint=dv.fingerprint,
        partition=partition, doc_ids=sorted(selected), excluded=excluded,
        n_candidates=len(in_partition))
    return sel


def assert_selected(sel: Selection) -> None:
    """Raise if the selection is empty.

    An empty selection is almost always a mistake -- a partition name typo, or a
    holdout that accidentally covers everything -- and a training run on zero
    documents fails in a confusing place far from the cause.
    """
    if sel.n_selected == 0:
        raise ValueError(
            f"selection {sel.selection_id()} is empty for partition "
            f"{sel.partition!r}; excluded: "
            f"{ {k: len(v) for k, v in sel.excluded.items()} }")

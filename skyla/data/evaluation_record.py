"""PRIME EVAL integration: an evaluation result that carries its own proof.

Milestone 4's headline comparison was reported without any of the following
being checkable from the result itself:

    which dataset version was scored
    which split, which source groups
    which tokenizer, model and scoring fingerprints
    which evaluation configuration
    which commit produced it
    whether the evaluation set was disjoint from the training sources

Each was true, or believed true, in a document. None was a property of the
result. This module makes it one: a `Result` cannot be constructed as *valid*
without all of it, and a result whose disjointness cannot be demonstrated is
recorded as `uncertified` rather than quietly quoted.

The distinction the module enforces
-----------------------------------
`certified`        every field present, and the disjointness check ran and passed.
`uncertified`      the measurement happened but disjointness was not shown.
`refused`          the access gate denied the evaluation; no number is recorded.

An uncertified result is not worthless -- it is a measurement of something. It
is simply not a measurement of generalisation, and the record says so in a field
rather than in a footnote.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .access import Admission
from .ids import sha256_json, short_id


class ResultError(ValueError):
    """An evaluation result was incomplete in a way that makes it unusable."""


REQUIRED_FIELDS = (
    "dataset_version", "dataset_fingerprint", "split_id",
    "source_group_manifest_sha256", "tokenizer_fingerprint",
    "model_fingerprint", "scoring_fingerprint", "eval_config", "commit",
)


@dataclass
class Result:
    """One evaluation measurement with its provenance."""

    dataset_version: str
    dataset_fingerprint: str
    split_id: str
    source_group_manifest_sha256: str
    tokenizer_fingerprint: str
    model_fingerprint: str
    scoring_fingerprint: str
    eval_config: dict = field(default_factory=dict)
    commit: str = ""
    commit_dirty: bool | None = None
    metric: str = ""
    value: float | None = None
    n_documents: int = 0
    n_tokens: int = 0
    disjoint_from_training: bool | None = None
    admission: dict = field(default_factory=dict)
    caveats: list[str] = field(default_factory=list)
    created_at: str = ""
    schema: str = "skyla-eval-result/1"

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    # -- classification -----------------------------------------------------

    def missing_fields(self) -> list[str]:
        out = []
        for name in REQUIRED_FIELDS:
            v = getattr(self, name, None)
            if v in (None, "", {}) :
                out.append(name)
        return out

    def status(self) -> str:
        """certified, uncertified or refused.

        `refused` takes precedence: a number produced by a denied evaluation is
        not a weak result, it is not a result.
        """
        if self.admission and not self.admission.get("admitted", True):
            return "refused"
        if self.missing_fields() or self.disjoint_from_training is not True:
            return "uncertified"
        return "certified"

    def assert_certified(self) -> None:
        s = self.status()
        if s == "certified":
            return
        if s == "refused":
            failed = [c["check"] for c in self.admission.get("checks", [])
                      if not c.get("passed")]
            raise ResultError(
                f"evaluation was refused by the access gate ({failed}); no "
                f"result may be recorded from it")
        raise ResultError(
            f"result is uncertified: missing {self.missing_fields()}, "
            f"disjoint_from_training={self.disjoint_from_training}")

    # -- identity -----------------------------------------------------------

    def fingerprint(self) -> str:
        return sha256_json({
            "dataset_version": self.dataset_version,
            "dataset_fingerprint": self.dataset_fingerprint,
            "split_id": self.split_id,
            "source_group_manifest_sha256": self.source_group_manifest_sha256,
            "tokenizer_fingerprint": self.tokenizer_fingerprint,
            "model_fingerprint": self.model_fingerprint,
            "scoring_fingerprint": self.scoring_fingerprint,
            "eval_config": self.eval_config,
            "commit": self.commit,
            "metric": self.metric,
            "value": self.value,
        })

    def result_id(self) -> str:
        return "eval-" + short_id(self.fingerprint())

    def as_dict(self) -> dict:
        return {
            "schema": self.schema,
            "result_id": self.result_id(),
            "fingerprint": self.fingerprint(),
            "status": self.status(),
            "created_at": self.created_at,
            "dataset_version": self.dataset_version,
            "dataset_fingerprint": self.dataset_fingerprint,
            "split_id": self.split_id,
            "source_group_manifest_sha256": self.source_group_manifest_sha256,
            "tokenizer_fingerprint": self.tokenizer_fingerprint,
            "model_fingerprint": self.model_fingerprint,
            "scoring_fingerprint": self.scoring_fingerprint,
            "commit": self.commit,
            "commit_dirty": self.commit_dirty,
            "eval_config": self.eval_config,
            "metric": self.metric,
            "value": self.value,
            "n_documents": self.n_documents,
            "n_tokens": self.n_tokens,
            "disjoint_from_training": self.disjoint_from_training,
            "admission": self.admission,
            "caveats": list(self.caveats),
            "missing_fields": self.missing_fields(),
        }

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.as_dict(), indent=2, sort_keys=True))
        return p


def record_from_admission(admission: Admission, *, metric: str, value: float,
                          eval_config: dict | None = None, **kw) -> Result:
    """Build a result from a completed evaluation admission.

    The point of routing through the admission is that the disjointness flag is
    taken from the gate's decision rather than passed in by the caller. A
    caller who could set it themselves could certify their own benchmark.
    """
    if admission.denied:
        failed = [c.name for c in admission.failures()]
        raise ResultError(
            f"cannot record a result for a denied evaluation ({failed}). "
            f"Fix the denial, or record it as a pipeline failure -- not as a "
            f"measurement.")

    checks = {c.name: c for c in admission.checks}
    disjoint = checks.get("source_disjoint")
    return Result(
        dataset_version=admission.version,
        dataset_fingerprint=admission.fingerprint,
        split_id=kw.pop("split_id", ""),
        source_group_manifest_sha256=kw.pop("source_group_manifest_sha256", ""),
        tokenizer_fingerprint=kw.pop("tokenizer_fingerprint", ""),
        model_fingerprint=kw.pop("model_fingerprint", ""),
        scoring_fingerprint=kw.pop("scoring_fingerprint", ""),
        eval_config=eval_config or {},
        commit=kw.pop("commit", ""),
        commit_dirty=kw.pop("commit_dirty", None),
        metric=metric, value=value,
        disjoint_from_training=(disjoint.passed if disjoint else None),
        admission=admission.as_dict(),
        **kw)


def compare(a: Result, b: Result) -> dict:
    """Compare two results, refusing the comparison if either is uncertified.

    Milestone 4 compared a contaminated model against a clean one and published
    the gap. That gap was arithmetically correct and analytically meaningless.
    A comparison now has to state whether both sides are eligible for one.
    """
    sa, sb = a.status(), b.status()
    ok = sa == "certified" and sb == "certified"
    out = {
        "schema": "skyla-eval-comparison/1",
        "a": a.result_id(), "b": b.result_id(),
        "a_status": sa, "b_status": sb,
        "comparable": ok,
        "metric": a.metric,
        "delta": None if (a.value is None or b.value is None)
                 else round(b.value - a.value, 6),
    }
    if not ok:
        out["reason"] = (
            "at least one result is not certified, so a difference between "
            "them mixes a measurement with an unknown quantity. Report both "
            "values and this status; do not report the difference as a finding.")
    return out

"""Training manifests, checkpoint provenance and audit records.

A training run has to be reconstructible from what it wrote down. "We trained a
model on the corpus" is not a record; it is a claim. This module produces the
record:

    dataset version + fingerprint   which data, byte for byte
    split manifest id               which partition
    source-group manifest           which origins fed which partition
    tokenizer fingerprint           how text became ids
    model + scoring fingerprints    which architecture, which scorer
    training config fingerprint     steps, batch, lr, seed
    admission decision              which gate said yes, and its checks
    commit provenance               which code
    expected optimizer updates      the exact count, asserted at the end
    audit trail                     append-only events with timestamps

The manifest is also the thing a checkpoint carries. `train()` will not run
without one, and a checkpoint written by `train()` records the manifest
fingerprint it was produced under -- which is what makes "which data was this
model trained on" answerable rather than remembered.

Timestamps use UTC and are recorded, never used for decisions: two runs of the
same manifest must produce the same weights whether they ran on a Tuesday or a
Sunday.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from .access import Admission
from .ids import sha256_json, short_id
from .registry import DatasetVersion


class ManifestError(ValueError):
    """A training manifest is missing, malformed or inconsistent."""


def commit_provenance(root: str | Path | None = None) -> dict:
    """Best-effort record of the code that is running.

    Never raises. A missing git binary or a frozen bundle must not prevent
    training; it must be *recorded* so the run is marked as having unknown code
    provenance rather than silently claiming a commit.
    """
    cwd = str(root) if root else os.getcwd()
    out = {"commit": None, "dirty": None, "branch": None, "source": "git"}
    try:
        def _run(*args: str) -> str:
            return subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                                  text=True, timeout=10).stdout.strip()
        commit = _run("rev-parse", "HEAD")
        if not commit:
            raise RuntimeError("no HEAD")
        out["commit"] = commit
        out["branch"] = _run("rev-parse", "--abbrev-ref", "HEAD")
        out["dirty"] = bool(_run("status", "--porcelain"))
    except Exception:
        out["source"] = "unavailable"
    return out


@dataclass
class AuditEvent:
    """One append-only entry in a run's audit trail."""

    event: str
    at: str = ""
    detail: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.at:
            self.at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def as_dict(self) -> dict:
        return {"event": self.event, "at": self.at, "detail": self.detail}


@dataclass
class TrainingManifest:
    """Everything needed to reproduce and to audit one training run."""

    schema: str = "skyla-training-manifest/1"
    manifest_id: str = ""
    dataset: str = ""
    dataset_version: str = ""
    dataset_fingerprint: str = ""
    split_id: str = ""
    split_fingerprint: str = ""
    source_groups: dict = field(default_factory=dict)
    tokenizer_fingerprint: str = ""
    model_fingerprint: str = ""
    scoring_fingerprint: str = ""
    training_config: dict = field(default_factory=dict)
    expected_updates: int = 0
    admission: dict = field(default_factory=dict)
    code: dict = field(default_factory=dict)
    holdout_fingerprint: str = ""
    events: list[AuditEvent] = field(default_factory=list)
    created_at: str = ""

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if not self.manifest_id:
            self.manifest_id = "tm-" + short_id(self.fingerprint())

    # -- identity -----------------------------------------------------------

    def fingerprint(self) -> str:
        """Hash of the decisions, not of the timestamps.

        `created_at` and the audit trail are deliberately excluded: the same
        manifest rebuilt a minute later must hash the same, or the fingerprint
        is useless as a lookup key.
        """
        return sha256_json({
            "dataset_version": self.dataset_version,
            "dataset_fingerprint": self.dataset_fingerprint,
            "split_id": self.split_id,
            "split_fingerprint": self.split_fingerprint,
            "source_groups": self.source_groups,
            "tokenizer_fingerprint": self.tokenizer_fingerprint,
            "model_fingerprint": self.model_fingerprint,
            "scoring_fingerprint": self.scoring_fingerprint,
            "training_config": self.training_config,
            "expected_updates": self.expected_updates,
            "admission": {k: self.admission.get(k) for k in
                          ("purpose", "admitted", "fingerprint")},
            "holdout_fingerprint": self.holdout_fingerprint,
        })

    def as_dict(self) -> dict:
        return {
            "schema": self.schema,
            "manifest_id": self.manifest_id,
            "fingerprint": self.fingerprint(),
            "created_at": self.created_at,
            "dataset": self.dataset,
            "dataset_version": self.dataset_version,
            "dataset_fingerprint": self.dataset_fingerprint,
            "split_id": self.split_id,
            "split_fingerprint": self.split_fingerprint,
            "source_groups": self.source_groups,
            "tokenizer_fingerprint": self.tokenizer_fingerprint,
            "model_fingerprint": self.model_fingerprint,
            "scoring_fingerprint": self.scoring_fingerprint,
            "training_config": self.training_config,
            "expected_updates": self.expected_updates,
            "admission": self.admission,
            "code": self.code,
            "holdout_fingerprint": self.holdout_fingerprint,
            "events": [e.as_dict() for e in self.events],
        }

    # -- audit --------------------------------------------------------------

    def record(self, event: str, **detail) -> AuditEvent:
        ev = AuditEvent(event=event, detail=detail)
        self.events.append(ev)
        return ev

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.as_dict(), indent=2, sort_keys=True))
        return p

    @classmethod
    def load(cls, path: str | Path) -> "TrainingManifest":
        d = json.loads(Path(path).read_text())
        return cls(
            schema=d.get("schema", "skyla-training-manifest/1"),
            manifest_id=d.get("manifest_id", ""),
            dataset=d.get("dataset", ""),
            dataset_version=d.get("dataset_version", ""),
            dataset_fingerprint=d.get("dataset_fingerprint", ""),
            split_id=d.get("split_id", ""),
            split_fingerprint=d.get("split_fingerprint", ""),
            source_groups=d.get("source_groups", {}),
            tokenizer_fingerprint=d.get("tokenizer_fingerprint", ""),
            model_fingerprint=d.get("model_fingerprint", ""),
            scoring_fingerprint=d.get("scoring_fingerprint", ""),
            training_config=d.get("training_config", {}),
            expected_updates=d.get("expected_updates", 0),
            admission=d.get("admission", {}),
            code=d.get("code", {}),
            holdout_fingerprint=d.get("holdout_fingerprint", ""),
            events=[AuditEvent(event=e["event"], at=e.get("at", ""),
                               detail=e.get("detail", {}))
                    for e in d.get("events", [])],
            created_at=d.get("created_at", ""))

    # -- resume -------------------------------------------------------------

    def verify_resume(self, *, checkpoint_manifest_id: str,
                      dataset_version: str, tokenizer_fingerprint: str) -> None:
        """Refuse to resume unless the run is provably the same run.

        Resuming onto different data is the quiet version of training on an
        evaluation set: the weights were produced from one corpus and continued
        on another, and no record says so.
        """
        problems = []
        if checkpoint_manifest_id != self.manifest_id:
            problems.append(
                f"checkpoint was written under manifest "
                f"{checkpoint_manifest_id}, this run is {self.manifest_id}")
        if dataset_version != self.dataset_version:
            problems.append(
                f"checkpoint used dataset {dataset_version}, this run would "
                f"use {self.dataset_version}")
        if tokenizer_fingerprint != self.tokenizer_fingerprint:
            problems.append(
                f"checkpoint used tokenizer {tokenizer_fingerprint[:16]}, "
                f"this run would use {self.tokenizer_fingerprint[:16]}")
        if problems:
            raise ManifestError("resume refused:\n  " + "\n  ".join(problems))


# ---------------------------------------------------------------------------
# construction
# ---------------------------------------------------------------------------

def build(dv: DatasetVersion, admission: Admission, *,
          tokenizer_fingerprint: str = "",
          model_fingerprint: str = "",
          scoring_fingerprint: str = "",
          training_config: dict | None = None,
          expected_updates: int | None = None,
          holdout_fingerprint: str = "",
          root: str | Path | None = None) -> TrainingManifest:
    """Assemble a manifest, refusing if admission denied the dataset.

    A manifest for a denied dataset would be a document asserting that training
    is permitted; constructing one is exactly the silent-provenance-change the
    milestone forbids.
    """
    if admission.denied:
        lines = [f"cannot build a training manifest for {dv.version}: "
                 f"admission was denied"]
        for c in admission.failures():
            lines.append(f"  - {c.name}: {c.detail}")
        raise ManifestError("\n".join(lines))
    if dv.split is None:
        raise ManifestError(f"{dv.version} has no split; refusal is the point")

    cfg = dict(training_config or {})
    if expected_updates is None:
        expected_updates = int(cfg.get("steps", 0))

    m = TrainingManifest(
        dataset=dv.dataset,
        dataset_version=dv.version,
        dataset_fingerprint=dv.fingerprint,
        split_id=dv.split.split_id,
        split_fingerprint=dv.split.fingerprint(),
        source_groups=dv.split.partition_manifest(),
        tokenizer_fingerprint=tokenizer_fingerprint,
        model_fingerprint=model_fingerprint,
        scoring_fingerprint=scoring_fingerprint,
        training_config=cfg,
        expected_updates=expected_updates,
        admission=admission.as_dict(),
        code=commit_provenance(root),
        holdout_fingerprint=holdout_fingerprint,
    )
    m.record("manifest_built", dataset=dv.dataset, version=dv.version,
             n_documents=dv.n_documents, admission=admission.as_dict()["checks"])
    return m

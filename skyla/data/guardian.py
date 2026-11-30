"""Model provenance states and checkpoint admission control.

Milestone 4 ended with four checkpoints in three different conditions and no
mechanism that knew the difference. `checkpoints/v0.1/DO_NOT_DISTRIBUTE.json`
said "do not distribute" in prose; nothing enforced it. A deployment script that
loaded `params.json` by path would have succeeded.

This module makes the state a property of the artifact, checked wherever a
checkpoint is loaded for production or deployment.

States
------
APPROVED_DEPLOYMENT   passed every gate; may serve traffic.
APPROVED_RESEARCH     clean and usable for experiments; not for deployment.
EXPERIMENTAL          never evaluated; usable for research, not deployable.
WITHDRAWN             had a defect (leaked split, failed audit); evidence kept.
CONTAMINATED          trained on material that should not have been in the
                      corpus (credential-bearing text). Never deployed.

Design decisions worth stating
------------------------------
* **Bytes are never rewritten.** A state is recorded in a sidecar file. The
  checkpoints pinned by SHA-256 in the evaluation records must keep hashing to
  the same value, or every past measurement becomes unverifiable.
* **Deployment is denied by default.** A checkpoint with no registry entry is
  not "probably fine"; it is unregistered, and unregistered cannot deploy.
* **Downgrades are allowed, upgrades require evidence.** A state can always be
  lowered (approval revoked), but raising a state requires the specific
  evidence that state implies -- a clean corpus fingerprint for research
  approval, a verified disjoint evaluation for deployment.
* **Contaminated is terminal for that artifact.** There is no clean-up path for
  a trained checkpoint: the weights saw the data. A replacement is trained from
  a clean corpus, which is a different artifact with a different fingerprint.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .ids import sha256_file, sha256_json, short_id


class State(str, Enum):
    APPROVED_DEPLOYMENT = "APPROVED_DEPLOYMENT"
    APPROVED_RESEARCH = "APPROVED_RESEARCH"
    EXPERIMENTAL = "EXPERIMENTAL"
    WITHDRAWN = "WITHDRAWN"
    CONTAMINATED = "CONTAMINATED"


#: States that may serve production traffic.
DEPLOYABLE = frozenset({State.APPROVED_DEPLOYMENT})

#: States that may be loaded by research tooling.
RESEARCH_USABLE = frozenset({State.APPROVED_DEPLOYMENT, State.APPROVED_RESEARCH,
                             State.EXPERIMENTAL})

#: States that may never be loaded at all.
BLOCKED = frozenset({State.CONTAMINATED, State.WITHDRAWN})

#: Ranking for downgrade/upgrade checks. Lower is less trusted.
_RANK = {
    State.CONTAMINATED: 0,
    State.WITHDRAWN: 1,
    State.EXPERIMENTAL: 2,
    State.APPROVED_RESEARCH: 3,
    State.APPROVED_DEPLOYMENT: 4,
}

#: Evidence each state requires before it can be assigned.
REQUIRED_EVIDENCE: dict[State, tuple[str, ...]] = {
    State.APPROVED_DEPLOYMENT: ("clean_corpus_fingerprint",
                                "disjoint_evaluation",
                                "reviewed_by"),
    State.APPROVED_RESEARCH: ("clean_corpus_fingerprint",),
    State.EXPERIMENTAL: (),
    State.WITHDRAWN: ("withdrawal_reason",),
    State.CONTAMINATED: ("contamination_reason",),
}


class ModelAccessError(PermissionError):
    """A checkpoint was refused for the requested purpose."""


@dataclass
class CheckpointRecord:
    """One checkpoint and its governance state."""

    name: str
    state: State
    params_sha256: str
    fingerprint: str = ""
    steps: int = 0
    path: str = ""
    evidence: dict = field(default_factory=dict)
    notes: str = ""
    record_id: str = ""

    def __post_init__(self) -> None:
        if not self.record_id:
            self.record_id = "ckpt-" + short_id(sha256_json({
                "name": self.name, "sha": self.params_sha256}))

    @property
    def deployable(self) -> bool:
        return self.state in DEPLOYABLE

    def as_dict(self) -> dict:
        return {
            "record_id": self.record_id,
            "name": self.name,
            "state": self.state.value,
            "params_sha256": self.params_sha256,
            "fingerprint": self.fingerprint,
            "steps": self.steps,
            "path": self.path,
            "evidence": dict(self.evidence),
            "notes": self.notes,
        }


class ModelRegistry:
    """The set of known checkpoints and their states."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self._records: dict[str, CheckpointRecord] = {}

    # -- registration -------------------------------------------------------

    def register(self, record: CheckpointRecord) -> CheckpointRecord:
        missing = [k for k in REQUIRED_EVIDENCE[record.state]
                   if not record.evidence.get(k)]
        if missing:
            raise ValueError(
                f"cannot record {record.name} as {record.state.value}: "
                f"missing evidence {missing}")
        self._records[record.record_id] = record
        return record

    def transition(self, record: CheckpointRecord, to: State, *,
                   justification: str, evidence: dict | None = None
                   ) -> CheckpointRecord:
        """Change a checkpoint's state, enforcing the upgrade rules.

        Lowering is always permitted and is recorded, because the situation in
        which an approval must be withdrawn quickly is exactly the situation in
        which a bureaucratic gate would be routed around.
        """
        if to == State.APPROVED_DEPLOYMENT and record.state == State.CONTAMINATED:
            raise ModelAccessError(
                f"{record.name} is CONTAMINATED. A checkpoint that trained on "
                f"contaminated data cannot be approved; train a replacement "
                f"from a clean corpus.")
        if _RANK[to] > _RANK[record.state]:
            merged = dict(record.evidence)
            merged.update(evidence or {})
            missing = [k for k in REQUIRED_EVIDENCE[to] if not merged.get(k)]
            if missing:
                raise ModelAccessError(
                    f"cannot raise {record.name} to {to.value}: missing "
                    f"evidence {missing}")
            record.evidence = merged
        record.notes = (record.notes + "\n" if record.notes else "") + \
            f"{record.state.value} -> {to.value}: {justification}"
        record.state = to
        return record

    # -- queries ------------------------------------------------------------

    def get(self, name_or_id: str) -> CheckpointRecord | None:
        if name_or_id in self._records:
            return self._records[name_or_id]
        for r in self._records.values():
            if r.name == name_or_id:
                return r
        return None

    def by_path(self, relpath: str) -> CheckpointRecord | None:
        """Look a checkpoint up by its recorded relative path.

        Not a substitute for hash lookup -- `admit()` still hashes the file when
        it exists. This is for the clean-clone case where the bytes are absent
        and the record's state is the answer.
        """
        for r in self._records.values():
            if r.path and r.path == relpath:
                return r
        return None

    def by_sha(self, digest: str) -> CheckpointRecord | None:
        for r in self._records.values():
            if r.params_sha256 == digest:
                return r
        return None

    def all(self) -> list[CheckpointRecord]:
        return sorted(self._records.values(), key=lambda r: r.name)

    def by_state(self, state: State) -> list[CheckpointRecord]:
        return [r for r in self.all() if r.state is state]

    def fingerprint(self) -> str:
        return sha256_json({r.record_id: r.as_dict() for r in self.all()})

    def registry_id(self) -> str:
        return "modelreg-" + short_id(self.fingerprint())

    # -- persistence --------------------------------------------------------

    def save(self, path: str | Path | None = None) -> Path:
        target = Path(path) if path else self.path
        if target is None:
            raise ValueError("no path for model registry")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({
            "schema": "skyla-model-registry/1",
            "registry_id": self.registry_id(),
            "fingerprint": self.fingerprint(),
            "checkpoints": [r.as_dict() for r in self.all()],
        }, indent=2, sort_keys=True))
        return target

    @classmethod
    def load(cls, path: str | Path) -> "ModelRegistry":
        reg = cls(path)
        data = json.loads(Path(path).read_text())
        for d in data.get("checkpoints", []):
            reg._records[d["record_id"]] = CheckpointRecord(
                name=d["name"], state=State(d["state"]),
                params_sha256=d["params_sha256"],
                fingerprint=d.get("fingerprint", ""), steps=d.get("steps", 0),
                path=d.get("path", ""), evidence=d.get("evidence", {}),
                notes=d.get("notes", ""), record_id=d["record_id"])
        return reg

    # -- the gate -----------------------------------------------------------

    def admit(self, checkpoint_path: str | Path, *, purpose: str
              ) -> CheckpointRecord:
        """Authorise loading a checkpoint file for `purpose`.

        The file's SHA-256 is computed and looked up. A file whose hash has no
        record is refused, so renaming an approved checkpoint does not launder
        it and editing one -- even to add a comment -- does not preserve its
        approval.

        purpose is "deployment", "research", "evaluation" or "inspection".
        Inspection is always allowed: an auditor must be able to hash and read
        a contaminated artifact, and refusing that would make the evidence
        unauditable.
        """
        path = Path(checkpoint_path)
        if not path.exists():
            # Weights are not version-controlled; the governance record is. In a
            # clean clone the file is absent and the pinned record is the only
            # evidence available. Answering "absent" is more useful than
            # "missing file": the question asked is about the checkpoint, and
            # the registry knows what it was.
            rec = self.by_path(str(Path(checkpoint_path).as_posix()))
            if rec is not None:
                raise ModelAccessError(
                    f"{rec.name} ({rec.state.value}) has no weights in this "
                    f"checkout; the governance record pins sha256 "
                    f"{rec.params_sha256[:16]}… Restore the artifact to load "
                    f"it. Recorded state: {'deployable' if rec.deployable else 'not deployable'}.")
            raise ModelAccessError(f"checkpoint {path} does not exist")
        digest = sha256_file(path)
        rec = self.by_sha(digest)

        if purpose == "inspection":
            return rec or CheckpointRecord(name=path.name,
                                           state=State.EXPERIMENTAL,
                                           params_sha256=digest,
                                           path=str(path),
                                           notes="unregistered; inspection only")

        if rec is None:
            raise ModelAccessError(
                f"{path.name} (sha256 {digest[:16]}…) is not registered. "
                f"An unregistered checkpoint cannot be loaded for {purpose}.")

        if purpose == "deployment":
            if rec.state not in DEPLOYABLE:
                raise ModelAccessError(
                    f"{rec.name} is {rec.state.value} and cannot be deployed. "
                    f"Deployable states: {sorted(s.value for s in DEPLOYABLE)}")
            return rec

        if purpose in ("research", "evaluation"):
            if rec.state in BLOCKED:
                raise ModelAccessError(
                    f"{rec.name} is {rec.state.value} and cannot be loaded for "
                    f"{purpose}. See checkpoints/{rec.name}/ for the record.")
            return rec

        raise ModelAccessError(f"unknown purpose {purpose!r}")


# ---------------------------------------------------------------------------
# the repository's own checkpoints
# ---------------------------------------------------------------------------

REGISTRY_PATH = "datasets/model_registry.json"


def repository_registry(root: str | Path) -> ModelRegistry:
    """Register the checkpoints this repository has, from the committed record.

    The governance record is committed; the weights are not (they are
    reproducible and bulky). That split matters: a clean clone must still be
    able to answer "which checkpoint is contaminated", because that answer is
    the audit trail and does not depend on having the bytes.

    When a checkpoint file is present, its SHA-256 is verified against the
    pinned value. A file that has changed under a pinned record raises rather
    than being silently re-registered -- otherwise "quarantined, hash-pinned"
    would mean nothing.
    """
    base = Path(root)
    reg = ModelRegistry(base / REGISTRY_PATH)
    if reg.path.exists():
        reg = ModelRegistry.load(reg.path)
        for rec in reg.all():
            f = base / rec.path if rec.path else None
            if f and f.exists() and sha256_file(f) != rec.params_sha256:
                raise ModelAccessError(
                    f"{rec.name} at {rec.path} hashes to "
                    f"{sha256_file(f)[:16]} but the governance record pins "
                    f"{rec.params_sha256[:16]}. The artifact has been modified "
                    f"under a pinned record; refusing to treat it as the "
                    f"recorded checkpoint.")
        return reg
    return _registry_from_disk(base)


def _registry_from_disk(base: Path) -> ModelRegistry:
    """Fallback: build the registry by hashing whatever is on disk.

    Used only when the committed record is absent -- for example inside an
    experiment that has already been archived. A checkpoint that is not present
    is skipped rather than invented, because a phantom entry that always fails a
    hash check trains people to ignore the check.
    """
    reg = ModelRegistry()

    v01 = base / "skyla" / "prime" / "artifacts" / "checkpoint" / "params.json"
    if v01.exists():
        reg.register(CheckpointRecord(
            name="v0.1",
            state=State.CONTAMINATED,
            params_sha256=sha256_file(v01),
            fingerprint="14ee6821204c5162b92dc7ac62d8e35d9198d7ff2a3ccb26e1777a05cfec0ff5",
            steps=500, path=str(v01.relative_to(base)),
            evidence={
                "contamination_reason":
                    "trained on corpus v0.1, which contained one instance of a "
                    "staging admin credential value at 29.83% of the text; "
                    "memorisation probe measured 7.38x uniform probability on "
                    "the credential's first token",
                "credential_rotated": False,
                "withdrawal_reason": "",
            },
            notes="Preserved unchanged: its SHA-256 is pinned by every recorded "
                  "v0.1 evaluation. Do not modify the bytes."))

    san = base / "checkpoints" / "v0.2-sanitized-500steps-s1337" / "params.json"
    if san.exists():
        reg.register(CheckpointRecord(
            name="v0.2-sanitized-500steps-s1337",
            state=State.APPROVED_RESEARCH,
            params_sha256=sha256_file(san),
            fingerprint="eef73dd9b48fe5847dadc887d98723d868bdb6f98deea9b13d7b72ec05fb9fd6",
            steps=500, path=str(san.relative_to(base)),
            evidence={
                "clean_corpus_fingerprint":
                    "65079d9e879187ac3dde8d35a00fdc5d4d9ee30f4d8f3b28e86a7ac1692a8a6c",
                "corpus_version": "v2-65079d9e8791",
                "known_secret_scan_hits": 0,
                "train_val_split_disjoint": True,
                "reviewed_by": "milestone-5 data foundation review",
            },
            notes="Clean corpus, disjoint split. Not deployable: no evaluation "
                  "against a protected holdout has been run, and the model is "
                  "not good enough for that to be the limiting factor."))

    for d in sorted((base / "checkpoints").glob("WITHDRAWN-*")):
        p = d / "params.json"
        if not p.exists():
            continue
        reg.register(CheckpointRecord(
            name=d.name, state=State.WITHDRAWN,
            params_sha256=sha256_file(p), steps=500 if "500" in d.name else 80,
            path=str(p.relative_to(base)),
            evidence={"withdrawal_reason":
                      "trained with a 92/8 split instead of canonical's "
                      "90/95/100, leaking 2% of the val region and all of the "
                      "test region into training"},
            notes="Kept on disk as a record of the error, not as a result."))

    return reg

"""Model registry and checkpoint governance.

Required by §12. Every checkpoint carries a record: what it is, what it was
trained on, how, and what state it is in. The state machine is the point. A run
that produced a low loss is still ``EXPERIMENTAL`` until something explicitly
promotes it, and promotion requires evidence that a human or a protocol attached,
not a number that a script produced.

States
------
``EXPERIMENTAL``   produced by a run, not yet evaluated against the baselines.
``EVALUATED``      test-set numbers recorded under the pre-registered protocol.
``REJECTED``       evaluated and not adopted.
``QUARANTINED``    suspected contamination, leakage, or corrupt weights.
``APPROVED``       the only state that may serve as a production candidate.

``APPROVED`` is reachable only through :func:`promote`, which requires an explicit
approver string and a reason. There is no code path from "good number" to
"approved" that does not pass through that call, and that call is auditable.

Integrity
---------
Records are keyed by the checkpoint's weight SHA-256, not by path or by name. A
file can be renamed, moved, or regenerated under the same name; the hash cannot.
:func:`verify` re-hashes the weights and refuses to return a record if the file no
longer matches what was registered.

Immutability
------------
The registry is a JSON file under version control. Every mutation rewrites it in a
canonical form (sorted keys, fixed indent) so a diff shows exactly which record
changed and how. Prior records are never deleted: a checkpoint that is superseded
keeps its record, because deleting it would erase the history that makes the
current state meaningful.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

REGISTRY_SCHEMA = "skyla-native-registry-v1"

STATES = ("EXPERIMENTAL", "EVALUATED", "REJECTED", "QUARANTINED", "APPROVED")
#: States from which a checkpoint may be loaded as a candidate for deployment.
DEPLOYABLE = frozenset({"APPROVED"})
#: States that must never be loaded, not even for research.
BLOCKED = frozenset({"QUARANTINED"})
#: Legal transitions. Anything not listed is refused.
TRANSITIONS = {
    "EXPERIMENTAL": {"EVALUATED", "REJECTED", "QUARANTINED"},
    "EVALUATED": {"APPROVED", "REJECTED", "QUARANTINED", "EXPERIMENTAL"},
    "REJECTED": {"EVALUATED", "QUARANTINED"},
    "QUARANTINED": set(),          # terminal, same as the prior milestone's rule
    "APPROVED": {"QUARANTINED", "REJECTED"},
}

REQUIRED_FIELDS = (
    "model_id", "version", "architecture_version", "tokenizer_version",
    "parameters", "dataset_id", "dataset_fingerprint", "split_fingerprint",
    "seed", "steps", "optimizer", "scheduler", "duration_s", "environment",
    "weights_sha256", "created_at", "status",
)


class RegistryError(RuntimeError):
    """Raised for illegal transitions, missing fields, or integrity failures."""


class ModelRegistry:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.records: dict[str, dict] = {}
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if raw.get("schema") != REGISTRY_SCHEMA:
                raise RegistryError(f"unknown registry schema {raw.get('schema')!r}")
            self.records = raw["records"]

    # ------------------------------------------------------------------ write
    def _flush(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": REGISTRY_SCHEMA,
                   "records": dict(sorted(self.records.items()))}
        self.path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n",
                             encoding="utf-8")

    def register(self, record: dict) -> str:
        """Add an ``EXPERIMENTAL`` record. Returns its key (the weight hash)."""
        missing = [f for f in REQUIRED_FIELDS if f not in record]
        if missing:
            raise RegistryError(f"record is missing required fields: {missing}")
        if record["status"] != "EXPERIMENTAL":
            raise RegistryError(
                f"new records must start EXPERIMENTAL, got {record['status']!r}")
        key = record["weights_sha256"]
        if len(key) != 64:
            raise RegistryError("weights_sha256 must be a 64-character hex digest")
        if key in self.records:
            existing = self.records[key]
            # Compare only the caller-supplied fields: the stored record also
            # carries a history list that the caller never passed in.
            if all(existing.get(k) == v for k, v in record.items()):
                return key
            raise RegistryError(
                f"a different record already exists for weight hash {key[:16]}")
        self.records[key] = dict(record)
        self.records[key]["history"] = [
            {"status": "EXPERIMENTAL", "at": record["created_at"],
             "by": "tools/m14_train.py", "reason": "initial registration"}]
        self._flush()
        return key

    def promote(self, key: str, to: str, *, approver: str, reason: str,
               at: str | None = None) -> None:
        """Transition a checkpoint's state.

        ``approver`` and ``reason`` are mandatory strings with no default, so an
        approval cannot be made accidentally and always carries a name.
        """
        if key not in self.records:
            raise RegistryError(f"no record for {key[:16]}")
        if to not in STATES:
            raise RegistryError(f"unknown state {to!r}")
        if not approver or not approver.strip():
            raise RegistryError("approver is required")
        if not reason or not reason.strip():
            raise RegistryError("reason is required")
        current = self.records[key]["status"]
        if to not in TRANSITIONS[current]:
            raise RegistryError(f"illegal transition {current} -> {to}")
        if current == "QUARANTINED":
            raise RegistryError("QUARANTINED is terminal")
        self.records[key]["status"] = to
        self.records[key].setdefault("history", []).append(
            {"status": to, "at": at or _now(), "by": approver,
             "reason": reason})
        self._flush()

    def attach_evaluation(self, key: str, results: dict) -> None:
        """Record evaluation results against an existing checkpoint."""
        if key not in self.records:
            raise RegistryError(f"no record for {key[:16]}")
        if self.records[key]["status"] == "QUARANTINED":
            raise RegistryError("cannot attach results to a quarantined checkpoint")
        self.records[key]["evaluation"] = results
        self._flush()

    # ------------------------------------------------------------------- read
    def get(self, key: str) -> dict:
        if key not in self.records:
            raise RegistryError(f"no record for {key[:16]}")
        return self.records[key]

    def require_usable(self, key: str) -> dict:
        """Return the record only if the checkpoint may be loaded at all.

        Used by the inference path so a quarantined checkpoint cannot be run by
        accident.
        """
        rec = self.get(key)
        if rec["status"] in BLOCKED:
            raise RegistryError(
                f"checkpoint {key[:16]} is {rec['status']} and must not be loaded")
        return rec

    def by_status(self, status: str) -> list[dict]:
        return [r for r in self.records.values() if r["status"] == status]

    @staticmethod
    def hash_weights(path: str | Path) -> str:
        """Hash the weight payload of a checkpoint file exactly as the trainer
        computes it, so the digest in the registry and the digest inside the file
        agree."""
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        payload = json.dumps(
            {"schema": raw["schema"], "config": raw["config"],
             "step": raw["step"], "params": raw["params"]},
            separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()

    def verify(self, key: str, path: str | Path) -> None:
        """Check that the file on disk is still the checkpoint that was registered."""
        actual = self.hash_weights(path)
        if actual != key:
            raise RegistryError(
                f"checkpoint integrity failure: registry expects {key[:16]}, "
                f"file hashes to {actual[:16]}")


def _now() -> str:
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

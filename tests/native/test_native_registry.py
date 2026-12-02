"""Registry governance: required fields, legal transitions, terminal states,
integrity verification. A checkpoint with a good loss is still not approved."""
from __future__ import annotations

import json

import pytest

from skyla.native.registry import (BLOCKED, DEPLOYABLE, STATES, ModelRegistry,
                                   RegistryError)


def rec(**over):
    base = {
        "model_id": "skyla-native",
        "version": "m14-v1",
        "architecture_version": "native-v1",
        "tokenizer_version": "nvtok-v1",
        "parameters": 224320,
        "dataset_id": "skyla-corpus-v7",
        "dataset_fingerprint": "1bedd64a",
        "split_fingerprint": "b37a12d1",
        "seed": 1337,
        "steps": 600,
        "optimizer": {"name": "sgd", "momentum": 0.9, "lr": 0.05},
        "scheduler": {"name": "cosine", "warmup": 100},
        "duration_s": 14760.0,
        "environment": "2 vCPU, 3939MB, no GPU, CPython 3.11.2",
        "weights_sha256": "a" * 64,
        "created_at": "2026-12-01T00:00:00Z",
        "status": "EXPERIMENTAL",
    }
    base.update(over)
    return base


@pytest.fixture
def reg(tmp_path):
    return ModelRegistry(tmp_path / "registry.json")


def test_new_registry_is_empty(reg):
    assert reg.records == {}


def test_register_and_persist(tmp_path):
    path = tmp_path / "r.json"
    r = ModelRegistry(path)
    key = r.register(rec())
    assert key == "a" * 64
    reloaded = ModelRegistry(path)
    assert reloaded.get(key)["version"] == "m14-v1"


def test_register_requires_all_fields(reg):
    bad = rec()
    del bad["tokenizer_version"]
    with pytest.raises(RegistryError, match="missing required fields"):
        reg.register(bad)


def test_new_records_must_be_experimental(reg):
    with pytest.raises(RegistryError, match="must start EXPERIMENTAL"):
        reg.register(rec(status="APPROVED"))


def test_register_rejects_short_hash(reg):
    with pytest.raises(RegistryError, match="64-character"):
        reg.register(rec(weights_sha256="abc"))


def test_register_is_idempotent(reg):
    a = reg.register(rec())
    b = reg.register(rec())
    assert a == b
    assert len(reg.records) == 1


def test_different_record_for_same_hash_rejected(reg):
    reg.register(rec())
    with pytest.raises(RegistryError, match="different record already exists"):
        reg.register(rec(version="m14-v2"))


def test_full_legal_path_to_approved(reg):
    key = reg.register(rec())
    reg.promote(key, "EVALUATED", approver="qa", reason="test protocol run")
    reg.promote(key, "APPROVED", approver="owner", reason="met criteria")
    assert reg.get(key)["status"] == "APPROVED"
    assert reg.get(key)["status"] in DEPLOYABLE


def test_cannot_skip_evaluation(reg):
    """EXPERIMENTAL -> APPROVED directly must fail: a run is not a result."""
    key = reg.register(rec())
    with pytest.raises(RegistryError, match="illegal transition"):
        reg.promote(key, "APPROVED", approver="x", reason="y")


def test_quarantine_is_terminal(reg):
    key = reg.register(rec())
    reg.promote(key, "QUARANTINED", approver="qa", reason="leak found")
    with pytest.raises(RegistryError):
        reg.promote(key, "EVALUATED", approver="qa", reason="oops")
    assert reg.get(key)["status"] in BLOCKED


def test_quarantined_checkpoint_cannot_be_loaded(reg):
    key = reg.register(rec())
    reg.promote(key, "QUARANTINED", approver="qa", reason="leak")
    with pytest.raises(RegistryError, match="must not be loaded"):
        reg.require_usable(key)


def test_approval_requires_named_approver(reg):
    key = reg.register(rec())
    reg.promote(key, "EVALUATED", approver="qa", reason="done")
    with pytest.raises(RegistryError, match="approver is required"):
        reg.promote(key, "APPROVED", approver="  ", reason="looks fine")


def test_promotion_requires_reason(reg):
    key = reg.register(rec())
    reg.promote(key, "EVALUATED", approver="qa", reason="done")
    with pytest.raises(RegistryError, match="reason is required"):
        reg.promote(key, "APPROVED", approver="owner", reason="")


def test_history_is_recorded(reg):
    key = reg.register(rec())
    reg.promote(key, "EVALUATED", approver="qa", reason="protocol")
    reg.promote(key, "REJECTED", approver="owner", reason="worse than bigram")
    hist = reg.get(key)["history"]
    assert [h["status"] for h in hist] == ["EXPERIMENTAL", "EVALUATED", "REJECTED"]
    assert hist[-1]["reason"] == "worse than bigram"


def test_unknown_key_raises(reg):
    with pytest.raises(RegistryError, match="no record"):
        reg.get("f" * 64)


def test_attach_evaluation(reg):
    key = reg.register(rec())
    reg.attach_evaluation(key, {"test_bits_per_byte": 3.9})
    assert reg.get(key)["evaluation"]["test_bits_per_byte"] == 3.9
    assert reg.get(key)["status"] == "EXPERIMENTAL"


def test_cannot_attach_to_quarantined(reg):
    key = reg.register(rec())
    reg.promote(key, "QUARANTINED", approver="qa", reason="x")
    with pytest.raises(RegistryError, match="quarantined"):
        reg.attach_evaluation(key, {})


def test_by_status_filter(reg):
    a = reg.register(rec())
    b = reg.register(rec(weights_sha256="b" * 64))
    reg.promote(a, "EVALUATED", approver="qa", reason="x")
    assert len(reg.by_status("EVALUATED")) == 1
    assert len(reg.by_status("EXPERIMENTAL")) == 1


def test_states_are_the_documented_five():
    assert STATES == ("EXPERIMENTAL", "EVALUATED", "REJECTED", "QUARANTINED",
                      "APPROVED")
    assert DEPLOYABLE == {"APPROVED"}
    assert "QUARANTINED" in BLOCKED


def test_verify_detects_tampered_weights(reg, tmp_path):
    ckpt = tmp_path / "c.json"
    ckpt.write_text(json.dumps({
        "schema": "skyla-native-ckpt-v1", "config": {}, "step": 1,
        "params": {"b": [1.0]}}))
    key = reg.hash_weights(ckpt)
    reg.records[key] = rec(weights_sha256=key)
    reg.verify(key, ckpt)                       # passes
    raw = json.loads(ckpt.read_text())
    raw["params"]["b"][0] = 2.0
    ckpt.write_text(json.dumps(raw))
    with pytest.raises(RegistryError, match="integrity failure"):
        reg.verify(key, ckpt)


def test_unknown_schema_file_rejected(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"schema": "other", "records": {}}))
    with pytest.raises(RegistryError, match="schema"):
        ModelRegistry(path)


def test_registry_file_is_canonical(tmp_path):
    """Sorted keys and stable indent, so a diff shows only real changes."""
    path = tmp_path / "r.json"
    r = ModelRegistry(path)
    r.register(rec(weights_sha256="b" * 64))
    r.register(rec(weights_sha256="a" * 64))
    text = path.read_text()
    keys = list(json.loads(text)["records"])
    assert keys == sorted(keys)

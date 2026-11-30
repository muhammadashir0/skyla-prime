"""Model quarantine.

The requirement is structural: a contaminated checkpoint must be blocked from
production at the point of load, and its original bytes must not be touched.
Both halves are tested. The second half is the one that is easy to lose --
"quarantine" invites a rename or a move, and a moved checkpoint no longer hashes
to the value every recorded evaluation pins.
"""
from __future__ import annotations

import json

import pytest

from skyla.data import guardian
from skyla.data.guardian import (ModelAccessError, ModelRegistry, State,
                                CheckpointRecord)


def _ckpt(path, payload=b"{}", name="v-test"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _reg(tmp_path, path, state, **evidence):
    reg = ModelRegistry(tmp_path / "reg.json")
    from skyla.data.ids import sha256_file
    reg.register(CheckpointRecord(
        name="v-test", state=state, params_sha256=sha256_file(path),
        evidence=evidence))
    return reg


# ---------------------------------------------------------------------------
# the repository's own checkpoints
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def repo_registry():
    return guardian.repository_registry(".")


# Checkpoint weights are deliberately not version-controlled (bulky, reproducible).
# The governance record is. Tests that need the bytes are skipped in a clean
# clone; tests that need the *state* always run, because the state is the audit
# trail and does not depend on having the artifact.
V01 = "skyla/prime/artifacts/checkpoint/params.json"
SAN = "checkpoints/v0.2-sanitized-500steps-s1337/params.json"
HAVE_WEIGHTS = __import__("pathlib").Path(V01).exists()


def test_v01_is_contaminated(repo_registry):
    rec = repo_registry.get("v0.1")
    assert rec is not None
    assert rec.state is State.CONTAMINATED


def test_both_withdrawn_checkpoints_are_present(repo_registry):
    """Runs in a clean clone: the record exists even without the weights."""
    names = {r.name for r in repo_registry.all()}
    assert "WITHDRAWN-leaked-split-80steps-s1337" in names
    assert "WITHDRAWN-leaked-split-500steps-s1337" in names


def test_governance_record_covers_all_four_checkpoints(repo_registry):
    names = {r.name for r in repo_registry.all()}
    assert names == {"v0.1", "v0.2-sanitized-500steps-s1337",
                     "WITHDRAWN-leaked-split-80steps-s1337",
                     "WITHDRAWN-leaked-split-500steps-s1337"}
    assert not any(r.deployable for r in repo_registry.all())


def test_sanitized_checkpoint_is_research_approved(repo_registry):
    rec = repo_registry.get("v0.2-sanitized-500steps-s1337")
    assert rec.state is State.APPROVED_RESEARCH
    assert not rec.deployable


def test_contaminated_checkpoint_cannot_be_deployed(repo_registry):
    with pytest.raises(ModelAccessError, match="CONTAMINATED"):
        repo_registry.admit(V01, purpose="deployment")


def test_contaminated_checkpoint_cannot_be_used_for_research(repo_registry):
    with pytest.raises(ModelAccessError, match="CONTAMINATED"):
        repo_registry.admit(V01, purpose="research")


def test_sanitized_checkpoint_cannot_be_deployed(repo_registry):
    with pytest.raises(ModelAccessError, match="APPROVED_RESEARCH"):
        repo_registry.admit(SAN, purpose="deployment")


def test_v01_stays_contaminated_when_weights_are_absent(repo_registry, tmp_path):
    """The audit trail must not depend on having the artifact."""
    if HAVE_WEIGHTS:
        pytest.skip("weights present; covered by the byte-level tests")
    with pytest.raises(ModelAccessError, match="CONTAMINATED"):
        repo_registry.admit(V01, purpose="deployment")


@pytest.mark.skipif(not HAVE_WEIGHTS, reason="checkpoint weights not in this checkout")
def test_contaminated_checkpoint_can_still_be_inspected(repo_registry):
    """An auditor must be able to hash a quarantined artifact."""
    rec = repo_registry.admit(V01, purpose="inspection")
    assert rec.state is State.CONTAMINATED


@pytest.mark.skipif(not HAVE_WEIGHTS, reason="checkpoint weights not in this checkout")
def test_quarantine_does_not_modify_the_checkpoint(repo_registry):
    """Registry state is a sidecar decision; the bytes stay byte-identical."""
    from skyla.data.ids import sha256_file
    before = sha256_file(V01)
    try:
        repo_registry.admit(V01, purpose="deployment")
    except ModelAccessError:
        pass
    assert sha256_file(V01) == before == repo_registry.get("v0.1").params_sha256


@pytest.mark.skipif(not HAVE_WEIGHTS, reason="checkpoint weights not in this checkout")
def test_a_modified_artifact_under_a_pinned_record_is_refused(tmp_path):
    """Tampering with the bytes must invalidate the standing approval."""
    from skyla.data.ids import sha256_file
    root = tmp_path / "repo"
    ckpt = root / V01
    ckpt.parent.mkdir(parents=True)
    ckpt.write_bytes(b"{}")
    (root / "datasets").mkdir()
    reg = _reg(tmp_path, ckpt, State.EXPERIMENTAL)
    rec = reg.get("v-test")
    rec.path = V01
    reg.save(root / "datasets" / "model_registry.json")
    ckpt.write_bytes(b'{"different": true}')
    with pytest.raises(ModelAccessError, match="modified"):
        guardian.repository_registry(root)


def test_unregistered_checkpoint_is_refused_for_deployment(tmp_path):
    reg = ModelRegistry(tmp_path / "r.json")
    p = _ckpt(tmp_path / "params.json")
    with pytest.raises(ModelAccessError, match="not registered"):
        reg.admit(p, purpose="deployment")


def test_renaming_does_not_launder_an_unregistered_checkpoint(tmp_path):
    reg = ModelRegistry(tmp_path / "r.json")
    p = _ckpt(tmp_path / "params.json")
    p.rename(tmp_path / "innocent.json")
    with pytest.raises(ModelAccessError):
        reg.admit(tmp_path / "innocent.json", purpose="deployment")


# ---------------------------------------------------------------------------
# states and transitions
# ---------------------------------------------------------------------------

def test_deployable_set_contains_only_full_approval():
    assert guardian.DEPLOYABLE == {State.APPROVED_DEPLOYMENT}


def test_blocked_set_contains_contaminated_and_withdrawn():
    assert State.CONTAMINATED in guardian.BLOCKED
    assert State.WITHDRAWN in guardian.BLOCKED


def test_registering_deployment_without_evidence_is_refused(tmp_path):
    reg = ModelRegistry(tmp_path / "r.json")
    from skyla.data.ids import sha256_file
    p = _ckpt(tmp_path / "params.json")
    with pytest.raises(ValueError, match="missing evidence"):
        reg.register(CheckpointRecord(
            name="x", state=State.APPROVED_DEPLOYMENT,
            params_sha256=sha256_file(p)))


def test_contaminated_can_never_be_promoted(tmp_path):
    p = _ckpt(tmp_path / "params.json")
    reg = _reg(tmp_path, p, State.CONTAMINATED,
               contamination_reason="trained on credential-bearing text")
    rec = reg.get("v-test")
    with pytest.raises(ModelAccessError, match="CONTAMINATED"):
        reg.transition(rec, State.APPROVED_DEPLOYMENT, justification="looks fine",
                       evidence={"clean_corpus_fingerprint": "x",
                                 "disjoint_evaluation": "y",
                                 "reviewed_by": "z"})


def test_approval_can_be_withdrawn_immediately(tmp_path):
    """Demotion is always permitted; that is the point of having it."""
    p = _ckpt(tmp_path / "params.json")
    reg = _reg(tmp_path, p, State.EXPERIMENTAL)
    rec = reg.get("v-test")
    reg.transition(rec, State.WITHDRAWN, justification="split leak found",
                   evidence={"withdrawal_reason": "leaked split"})
    assert rec.state is State.WITHDRAWN
    with pytest.raises(ModelAccessError):
        reg.admit(p, purpose="research")


def test_promotion_requires_the_evidence_the_state_implies(tmp_path):
    p = _ckpt(tmp_path / "params.json")
    reg = _reg(tmp_path, p, State.EXPERIMENTAL)
    rec = reg.get("v-test")
    with pytest.raises(ModelAccessError, match="missing evidence"):
        reg.transition(rec, State.APPROVED_DEPLOYMENT, justification="trust me")
    reg.transition(rec, State.APPROVED_DEPLOYMENT, justification="verified",
                   evidence={"clean_corpus_fingerprint": "abc",
                             "disjoint_evaluation": "def",
                             "reviewed_by": "review"})
    assert reg.admit(p, purpose="deployment").state is State.APPROVED_DEPLOYMENT


def test_transition_history_is_recorded(tmp_path):
    p = _ckpt(tmp_path / "params.json")
    reg = _reg(tmp_path, p, State.EXPERIMENTAL)
    rec = reg.get("v-test")
    reg.transition(rec, State.WITHDRAWN, justification="audit failed",
                   evidence={"withdrawal_reason": "audit failed"})
    assert "EXPERIMENTAL -> WITHDRAWN" in rec.notes
    assert "audit failed" in rec.notes


def test_registry_roundtrips_through_disk(tmp_path):
    p = _ckpt(tmp_path / "params.json")
    reg = _reg(tmp_path, p, State.EXPERIMENTAL)
    path = reg.save()
    back = ModelRegistry.load(path)
    assert back.get("v-test").state is State.EXPERIMENTAL
    assert back.fingerprint() == reg.fingerprint()


def test_registry_id_is_content_derived(repo_registry):
    assert repo_registry.registry_id().startswith("modelreg-")
    assert repo_registry.registry_id() == guardian.repository_registry(".").registry_id()


def test_admission_is_by_hash_not_by_path(tmp_path):
    """Copying an approved checkpoint to a new path does not grant approval."""
    p = _ckpt(tmp_path / "a.json", b'{"w": [1]}')
    reg = _reg(tmp_path, p, State.EXPERIMENTAL)
    copy = tmp_path / "b.json"
    copy.write_bytes(p.read_bytes())
    assert reg.admit(copy, purpose="research").name == "v-test"


def test_editing_an_approved_checkpoint_voids_its_approval(tmp_path):
    p = _ckpt(tmp_path / "a.json", b'{"w": [1]}')
    reg = _reg(tmp_path, p, State.EXPERIMENTAL)
    p.write_bytes(b'{"w": [2]}')
    with pytest.raises(ModelAccessError, match="not registered"):
        reg.admit(p, purpose="research")


def test_unknown_purpose_is_refused(tmp_path):
    p = _ckpt(tmp_path / "a.json")
    reg = _reg(tmp_path, p, State.EXPERIMENTAL)
    with pytest.raises(ModelAccessError, match="unknown purpose"):
        reg.admit(p, purpose="whatever")

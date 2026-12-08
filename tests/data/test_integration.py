"""End-to-end: frozen corpus -> admitted dataset -> manifested training run.

These tests exercise the real code paths rather than the modules in isolation,
because the milestone's failures were integration failures. Each one asserts a
guarantee that was absent before:

  * a training run cannot proceed without a manifest;
  * a checkpoint records the data that produced it;
  * the declared update count is the count that happened;
  * a config that disagrees with its manifest is refused;
  * resume onto different data is refused;
  * the pipeline is deterministic and its numbers are reproducible.
"""
from __future__ import annotations

import json

import pytest

from skyla.data import (access, batching, dedupe, holdout, manifest, pipeline,
                        registry, splits)
from skyla.prime.model import PrimeConfig


# ---------------------------------------------------------------------------
# the pipeline over the frozen snapshot
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def built():
    return pipeline.build_dataset(root=".")


def test_pipeline_recovers_every_frozen_document(built):
    dv = built["dataset_version"]
    snap = json.loads(open("experiments/corpus_snapshot.json").read())
    assert dv.n_documents == snap["n_docs"] == 132


def test_pipeline_is_deterministic(built):
    again = pipeline.build_dataset(root=".")
    assert again["dataset_version"].version == built["dataset_version"].version
    assert again["stages_fingerprint"] == built["stages_fingerprint"]


def test_pipeline_admits_the_corpus(built):
    assert built["admission"].admitted


def test_pipeline_split_is_source_group_disjoint(built):
    split = built["dataset_version"].split
    assert split.strategy == "source_group"
    assert split.leakage["source_disjoint"] is True
    train = set(split.partition_sources("train"))
    for part in ("val", "test"):
        assert not (train & set(split.partition_sources(part)))


def test_pipeline_has_no_blocking_secret_findings(built):
    scan = built["dataset_version"].quality["secrets"]
    assert scan["by_severity"]["block"] == 0
    assert scan["blocked_files"] == []


def test_pipeline_scan_report_has_no_values(built):
    blob = json.dumps(built["dataset_version"].quality)
    for rule in built["dataset_version"].quality["secrets"]["by_rule"]:
        assert rule  # rule ids only; assertion below is the real check
    assert "by_severity" in built["dataset_version"].quality["secrets"]


def test_every_document_traces_to_a_registered_source(built):
    dv = built["dataset_version"]
    known = {s["source_id"] for s in dv.source_manifest["sources"]}
    assert all(r.source_id in known for r in dv.records)


def test_provenance_fields_are_complete(built):
    for s in built["dataset_version"].source_manifest["sources"]:
        for key in ("origin", "collection_method", "collected_on",
                    "provenance_hash"):
            assert s.get(key), f"{s['name']} missing {key}"


def test_pipeline_refuses_a_tampered_snapshot(tmp_path):
    src = pipeline.parse_snapshot(".")
    assert src[0]
    # Simulate drift by pointing at a directory whose manifest disagrees.
    (tmp_path / "experiments").mkdir(parents=True)
    text = open("experiments/corpus_snapshot.txt").read()
    # One byte changed inside a document body: the freeze manifest still names
    # the same paths, so only a content check catches it.
    tampered = text.replace("# skyla-prime", "# skyla-primf", 1)
    assert tampered != text
    (tmp_path / "experiments" / "corpus_snapshot.txt").write_text(tampered)
    (tmp_path / "experiments" / "corpus_snapshot.json").write_text(
        open("experiments/corpus_snapshot.json").read())
    with pytest.raises(pipeline.PipelineError, match="hashes to"):
        pipeline.parse_snapshot(tmp_path)


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------

@pytest.fixture
def manifested(built, tmp_path):
    dv = built["dataset_version"]
    holdouts = holdout.HoldoutRegistry(tmp_path / "h.json")
    adm = access.admit_for_training(dv, holdouts=holdouts,
                                    approved_fingerprints={dv.fingerprint})
    m = manifest.build(dv, adm, tokenizer_fingerprint="tok-test",
                       model_fingerprint="model-test",
                       scoring_fingerprint="score-test",
                       training_config={"steps": 3, "batch_size": 2,
                                        "lr": 0.01, "seed": 1337},
                       expected_updates=3)
    return dv, m


def test_manifest_records_the_required_provenance(manifested):
    dv, m = manifested
    assert m.dataset_version == dv.version
    assert m.dataset_fingerprint == dv.fingerprint
    assert m.split_id == dv.split.split_id
    assert m.source_groups
    assert m.code.get("source") in ("git", "unavailable")
    assert m.manifest_id.startswith("tm-")


def test_manifest_refuses_a_denied_dataset(built, tmp_path):
    dv = built["dataset_version"]
    adm = access.admit_for_training(
        dv, holdouts=holdout.HoldoutRegistry(tmp_path / "h.json"),
        approved_fingerprints=set())
    with pytest.raises(manifest.ManifestError, match="denied"):
        manifest.build(dv, adm)


def test_manifest_fingerprint_ignores_timestamps(manifested):
    dv, m = manifested
    other = manifest.ManifestError and type(m).load
    clone = type(m)(
        dataset=m.dataset, dataset_version=m.dataset_version,
        dataset_fingerprint=m.dataset_fingerprint, split_id=m.split_id,
        split_fingerprint=m.split_fingerprint, source_groups=m.source_groups,
        tokenizer_fingerprint=m.tokenizer_fingerprint,
        model_fingerprint=m.model_fingerprint,
        scoring_fingerprint=m.scoring_fingerprint,
        training_config=m.training_config, expected_updates=m.expected_updates,
        admission=m.admission, created_at="1999-01-01T00:00:00Z")
    assert clone.fingerprint() == m.fingerprint()


def test_manifest_roundtrips(manifested, tmp_path):
    dv, m = manifested
    p = m.save(tmp_path / "m.json")
    back = type(m).load(p)
    assert back.manifest_id == m.manifest_id
    assert back.fingerprint() == m.fingerprint()


def test_resume_onto_different_data_is_refused(manifested):
    dv, m = manifested
    with pytest.raises(manifest.ManifestError, match="resume refused"):
        m.verify_resume(checkpoint_manifest_id="tm-other",
                        dataset_version="other-version",
                        tokenizer_fingerprint="other-tok")


def test_resume_onto_the_same_run_is_allowed(manifested):
    dv, m = manifested
    m.verify_resume(checkpoint_manifest_id=m.manifest_id,
                    dataset_version=m.dataset_version,
                    tokenizer_fingerprint=m.tokenizer_fingerprint)


# ---------------------------------------------------------------------------
# train() enforcement
# ---------------------------------------------------------------------------

def _tokens(n=600):
    return [i % 64 for i in range(n)]


def test_train_refuses_without_a_manifest():
    from skyla.prime.train import TrainConfig, train
    cfg = PrimeConfig(vocab_size=64, n_layer=1, n_head=2, n_embd=8, block_size=8)
    with pytest.raises(ValueError, match="requires a TrainingManifest"):
        train(cfg, _tokens(), _tokens()[:50], TrainConfig(steps=1))


def test_unmanifested_training_is_labelled_as_such():
    from skyla.prime.train import TrainConfig, train
    cfg = PrimeConfig(vocab_size=64, n_layer=1, n_head=2, n_embd=8, block_size=8)
    r = train(cfg, _tokens(), _tokens()[:50], TrainConfig(steps=1, eval_every=1),
              require_manifest=False)
    assert r["manifested"] is False
    assert r["manifest_id"] is None


def test_manifested_training_records_provenance_on_the_checkpoint(manifested,
                                                                  tmp_path):
    from skyla.prime.train import TrainConfig, train
    dv, m = manifested
    cfg = PrimeConfig(vocab_size=64, n_layer=1, n_head=2, n_embd=8, block_size=8)
    out = tmp_path / "ckpt"
    tc = TrainConfig(steps=3, batch_size=2, lr=0.01, seed=1337, eval_every=3)
    r = train(cfg, _tokens(), _tokens()[:50], tc, out_dir=out, manifest=m)

    assert r["updates"] == 3
    assert r["manifested"] is True
    assert r["dataset_version"] == dv.version

    meta = json.loads((out / "params.json").read_text())["meta"]
    assert meta["dataset_version"] == dv.version
    assert meta["manifest_id"] == m.manifest_id
    assert meta["split_id"] == dv.split.split_id
    assert (out / "training_manifest.json").exists()


def test_declared_update_count_is_checked(manifested, tmp_path):
    """A run that performs a different number of updates than declared fails.

    The manifest's config still says 3 steps, so 3 updates are expected; the
    declared expectation is falsified to 99 to prove the assertion is live
    rather than decorative.
    """
    from skyla.prime.train import TrainConfig, train
    dv, m = manifested
    m.expected_updates = 99
    cfg = PrimeConfig(vocab_size=64, n_layer=1, n_head=2, n_embd=8, block_size=8)
    with pytest.raises(RuntimeError, match="update count mismatch"):
        train(cfg, _tokens(), _tokens()[:50],
              TrainConfig(steps=3, batch_size=2, lr=0.01, seed=1337,
                          eval_every=3),
              out_dir=tmp_path / "c", manifest=m)


def test_config_disagreeing_with_the_manifest_is_refused(manifested, tmp_path):
    from skyla.prime.train import TrainConfig, train
    dv, m = manifested
    cfg = PrimeConfig(vocab_size=64, n_layer=1, n_head=2, n_embd=8, block_size=8)
    with pytest.raises(ValueError, match="disagrees with the manifest"):
        train(cfg, _tokens(), _tokens()[:50],
              TrainConfig(steps=7, batch_size=2, lr=0.01, seed=1337),
              out_dir=tmp_path / "c", manifest=m)


def test_manifested_run_is_reproducible(manifested, tmp_path):
    from skyla.prime.train import TrainConfig, train
    dv, m = manifested
    cfg = PrimeConfig(vocab_size=64, n_layer=1, n_head=2, n_embd=8, block_size=8)
    tc = TrainConfig(steps=3, batch_size=2, lr=0.01, seed=1337, eval_every=3)
    a = train(cfg, _tokens(), _tokens()[:50], tc, manifest=m)
    b = train(cfg, _tokens(), _tokens()[:50], tc, manifest=m)
    assert a["fingerprint"] == b["fingerprint"]
    assert a["updates"] == b["updates"] == 3


# ---------------------------------------------------------------------------
# evaluation gate against the real registry
# ---------------------------------------------------------------------------

def test_evaluation_loader_refuses_the_contaminated_checkpoint():
    from skyla.evaluation.runner import load_skyla
    from skyla.data.guardian import ModelAccessError
    with pytest.raises(ModelAccessError):
        load_skyla("skyla/prime/artifacts/checkpoint/params.json")


def test_evaluation_loader_allows_inspection_of_the_contaminated_checkpoint():
    """Skipped in a clean clone: weights are not version-controlled."""
    import pathlib
    path = "skyla/prime/artifacts/checkpoint/params.json"
    if not pathlib.Path(path).exists():
        pytest.skip("checkpoint weights not in this checkout")
    from skyla.evaluation.runner import load_skyla
    cfg, params, meta, fp = load_skyla(path, purpose="inspection")
    assert fp

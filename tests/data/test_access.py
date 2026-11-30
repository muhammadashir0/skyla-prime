"""The access gate: every "must reject" in the milestone, in one place.

Milestone 4's failure was not a missing rule. It was that the rule lived in a
report and not in a call path. These tests are organised around the refusals
rather than the happy path, because the happy path was never the problem.
"""
from __future__ import annotations

import pytest

from skyla.data import access, dedupe, holdout, registry, splits
from skyla.data.registry import Record


def _dataset(records, src_registry, *, seed=1337, dataset="t"):
    docs = [dedupe.Doc(r.doc_id, r.text, r.source_id, r.path) for r in records]
    cl = dedupe.cluster_documents(docs)
    groups = {s.source_id: s.group_identity() for s in src_registry.all()}
    split = splits.partition(docs, cl, groups, seed=seed,
                             ratios=splits.Ratio(val=0.2, test=0.2,
                                                 protected=0.0))
    return registry.build(records, dataset=dataset,
                          source_registry=src_registry, split=split)


@pytest.fixture
def empty_holdouts(tmp_path):
    return holdout.HoldoutRegistry(tmp_path / "holdout.json")


@pytest.fixture
def dataset(records, src_registry):
    return _dataset(records, src_registry)


# ---------------------------------------------------------------------------
# training admission
# ---------------------------------------------------------------------------

def test_clean_approved_dataset_is_admitted(dataset, empty_holdouts):
    adm = access.admit_for_training(
        dataset, holdouts=empty_holdouts,
        approved_fingerprints={dataset.fingerprint})
    assert adm.admitted
    adm.raise_if_denied()


def test_unapproved_dataset_is_refused(dataset, empty_holdouts):
    adm = access.admit_for_training(dataset, holdouts=empty_holdouts,
                                    approved_fingerprints=set())
    assert adm.denied
    assert any(c.name == "approval" for c in adm.failures())


def test_omitting_approval_does_not_mean_approval(dataset, empty_holdouts):
    adm = access.admit_for_training(dataset, holdouts=empty_holdouts,
                                    approved_fingerprints=None)
    assert adm.denied, "absence of a check must not be read as a pass"


def test_denial_raises_with_reasons(dataset, empty_holdouts):
    adm = access.admit_for_training(dataset, holdouts=empty_holdouts,
                                    approved_fingerprints=set())
    with pytest.raises(PermissionError) as exc:
        adm.raise_if_denied()
    assert "DENIED" in str(exc.value)
    assert "approval" in str(exc.value)


def test_dataset_with_protected_document_is_refused(dataset, empty_holdouts):
    """A protected document inside the partition training would read is fatal."""
    train_ids = set(dataset.split.partition_ids("train"))
    protected = next(r for r in dataset.records if r.doc_id in train_ids)
    ps = holdout.ProtectedSet(
        name="bench", purpose="final evaluation",
        documents=[holdout.ProtectedDoc(
            doc_id=protected.doc_id,
            text_sha256=holdout.sha256_text(protected.text), path="x")],
        dataset_version="some-other-version")
    empty_holdouts.register(ps)
    adm = access.admit_for_training(dataset, holdouts=empty_holdouts,
                                    approved_fingerprints={dataset.fingerprint},
                                    partition="train")
    assert adm.denied
    assert any(c.name == "holdout" for c in adm.failures())


def test_protected_evaluation_partition_does_not_block_training_on_train(
        dataset, empty_holdouts):
    """The holdout exists to keep evaluation out of training, not to stop it.

    A holdout protecting exactly the `test` partition must leave the `train`
    partition trainable -- otherwise registering a benchmark makes the dataset
    unusable and nobody registers benchmarks.
    """
    test_ids = set(dataset.split.partition_ids("test"))
    ps = holdout.ProtectedSet(
        name="bench", purpose="final evaluation",
        documents=[holdout.ProtectedDoc(doc_id=r.doc_id,
                                        text_sha256=holdout.sha256_text(r.text))
                   for r in dataset.records if r.doc_id in test_ids],
        dataset_version=dataset.version)
    empty_holdouts.register(ps)

    ok = access.admit_for_training(dataset, holdouts=empty_holdouts,
                                   approved_fingerprints={dataset.fingerprint},
                                   partition="train")
    assert ok.admitted, [c.detail for c in ok.failures()]

    bad = access.admit_for_training(dataset, holdouts=empty_holdouts,
                                    approved_fingerprints={dataset.fingerprint},
                                    partition="test")
    assert bad.denied, "training on the protected partition was admitted"

    wholesale = access.admit_for_training(
        dataset, holdouts=empty_holdouts,
        approved_fingerprints={dataset.fingerprint}, partition=None)
    assert wholesale.denied, "the whole dataset contains the protected partition"


def test_recollected_copy_is_caught_by_content_hash(dataset, empty_holdouts):
    """Same text, new doc_id: the case a re-freeze produces."""
    train_ids = set(dataset.split.partition_ids("train"))
    doc = next(r for r in dataset.records if r.doc_id in train_ids)
    ps = holdout.ProtectedSet(
        name="bench", purpose="final evaluation",
        documents=[holdout.ProtectedDoc(doc_id="totally-new-id",
                                        text_sha256=holdout.sha256_text(doc.text))],
        dataset_version="other")
    empty_holdouts.register(ps)
    adm = access.admit_for_training(dataset, holdouts=empty_holdouts,
                                    approved_fingerprints={dataset.fingerprint},
                                    partition="train")
    assert adm.denied, "a re-pathed copy of a protected document got through"


def test_a_fully_protected_dataset_cannot_train(dataset, empty_holdouts):
    """Every document protected means the dataset *is* the benchmark."""
    ps = holdout.ProtectedSet(
        name="bench", purpose="held out",
        documents=[holdout.ProtectedDoc(doc_id=r.doc_id,
                                        text_sha256=holdout.sha256_text(r.text))
                   for r in dataset.records],
        dataset_version=dataset.version)
    empty_holdouts.register(ps)
    adm = access.admit_for_training(dataset, holdouts=empty_holdouts,
                                    approved_fingerprints={dataset.fingerprint},
                                    partition="train")
    assert adm.denied
    assert any(c.name == "not_a_benchmark" for c in adm.failures())


def test_unsplit_dataset_is_refused(records, src_registry, empty_holdouts):
    dv = registry.build(records, dataset="t", source_registry=src_registry,
                        split=None)
    adm = access.admit_for_training(dv, holdouts=empty_holdouts,
                                    approved_fingerprints={dv.fingerprint})
    assert adm.denied
    assert any(c.name == "split" for c in adm.failures())


def test_unresolved_licence_is_refused_at_admission(records, src_registry,
                                                    empty_holdouts):
    dv = _dataset(records, src_registry)
    for r in dv.records:
        r.licence_id = "UNKNOWN"
    adm = access.admit_for_training(dv, holdouts=empty_holdouts,
                                    approved_fingerprints={dv.fingerprint})
    assert adm.denied
    assert any(c.name == "licence" for c in adm.failures())


def test_missing_provenance_is_refused(records, src_registry, empty_holdouts):
    dv = _dataset(records, src_registry)
    for s in dv.source_manifest["sources"]:
        s["collected_on"] = ""
    adm = access.admit_for_training(dv, holdouts=empty_holdouts,
                                    approved_fingerprints={dv.fingerprint})
    assert adm.denied
    assert any(c.name == "provenance" for c in adm.failures())


def test_incompatible_split_manifest_is_refused(records, src_registry,
                                                empty_holdouts):
    """A split whose audit failed can never admit, whatever else is fine."""
    dv = _dataset(records, src_registry)
    dv.split.leakage["ok"] = False
    dv.split.leakage["protected_documents_outside_protected"] = ["doc-000"]
    adm = access.admit_for_training(dv, holdouts=empty_holdouts,
                                    approved_fingerprints={dv.fingerprint})
    assert adm.denied
    assert any(c.name == "split" for c in adm.failures())


# ---------------------------------------------------------------------------
# evaluation admission
# ---------------------------------------------------------------------------

def test_evaluation_without_training_sources_is_not_valid(dataset):
    adm = access.admit_for_evaluation(dataset)
    assert adm.denied
    assert any(c.name == "source_disjoint" for c in adm.failures())


def test_evaluation_sharing_sources_with_training_is_refused(dataset):
    shared = dataset.split.partition_sources("val")
    adm = access.admit_for_evaluation(
        dataset, train_source_groups=shared,
        train_dataset_fingerprints=[])
    assert adm.denied
    assert any(c.name == "source_disjoint" for c in adm.failures())


def test_disjoint_evaluation_is_valid(dataset):
    others = [f"group-not-{g}" for g in dataset.split.partition_sources("val")]
    adm = access.admit_for_evaluation(
        dataset, train_source_groups=others, train_dataset_fingerprints=[])
    assert adm.admitted, [c.detail for c in adm.failures()]


def test_evaluating_on_a_training_dataset_is_refused(dataset):
    adm = access.admit_for_evaluation(
        dataset, train_source_groups=["unrelated"],
        train_dataset_fingerprints=[dataset.fingerprint])
    assert adm.denied
    assert any(c.name == "not_a_training_set" for c in adm.failures())


# ---------------------------------------------------------------------------
# audit trail
# ---------------------------------------------------------------------------

def test_admission_is_serialisable_for_the_record(dataset, empty_holdouts):
    adm = access.admit_for_training(dataset, holdouts=empty_holdouts,
                                    approved_fingerprints={dataset.fingerprint})
    d = adm.as_dict()
    assert d["schema"] == "skyla-data-admission/1"
    assert d["admitted"] is True
    assert d["version"] == dataset.version
    assert len(d["checks"]) >= 6

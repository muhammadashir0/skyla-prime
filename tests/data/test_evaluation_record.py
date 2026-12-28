"""Evaluation results that carry their own proof, and comparisons that refuse."""
from __future__ import annotations

import pytest

from skyla.data import access, dedupe, evaluation_record as er, registry, splits


def _fields(**over):
    d = dict(dataset_version="ds-1", dataset_fingerprint="f" * 64,
             split_id="split-abc",
             source_group_manifest_sha256="a" * 64,
             tokenizer_fingerprint="tok", model_fingerprint="model",
             scoring_fingerprint="score", eval_config={"block_size": 128},
             commit="c" * 40, disjoint_from_training=True, metric="bpb",
             value=4.0)
    d.update(over)
    return er.Result(**d)


def test_complete_result_is_certified():
    r = _fields()
    assert r.status() == "certified"
    r.assert_certified()


@pytest.mark.parametrize("field", er.REQUIRED_FIELDS)
def test_each_required_field_is_required(field):
    r = _fields(**{field: ""})
    assert r.status() == "uncertified"
    assert field in r.missing_fields()
    with pytest.raises(er.ResultError, match="uncertified"):
        r.assert_certified()


def test_unknown_disjointness_is_uncertified():
    r = _fields(disjoint_from_training=None)
    assert r.status() == "uncertified"


def test_disjointness_false_is_uncertified_not_silently_accepted():
    r = _fields(disjoint_from_training=False)
    assert r.status() == "uncertified"


def test_refused_evaluation_cannot_be_recorded():
    r = _fields(admission={"admitted": False,
                           "checks": [{"check": "source_disjoint",
                                       "passed": False}]})
    assert r.status() == "refused"
    with pytest.raises(er.ResultError, match="refused"):
        r.assert_certified()


def test_result_id_is_content_derived():
    a, b = _fields(), _fields()
    assert a.result_id() == b.result_id()
    assert a.result_id().startswith("eval-")
    assert _fields(value=4.1).result_id() != a.result_id()


def test_timestamp_does_not_change_the_identity():
    a = _fields()
    b = _fields(created_at="1999-01-01T00:00:00Z")
    assert a.fingerprint() == b.fingerprint()


def test_comparison_of_two_certified_results_is_allowed():
    c = er.compare(_fields(value=4.0), _fields(value=3.8))
    assert c["comparable"] is True
    assert c["delta"] == pytest.approx(-0.2)


def test_comparison_with_an_uncertified_result_is_refused():
    c = er.compare(_fields(value=3.8), _fields(value=4.0, commit=""))
    assert c["comparable"] is False
    assert c["a_status"] == "certified"
    assert c["b_status"] == "uncertified"
    assert "do not report the difference" in c["reason"]


# --- with a real dataset ---------------------------------------------------

@pytest.fixture
def real_dataset(src_registry, records):
    docs = [dedupe.Doc(r.doc_id, r.text, r.source_id, r.path) for r in records]
    cl = dedupe.cluster_documents(docs)
    groups = {s.source_id: s.group_identity() for s in src_registry.all()}
    split = splits.partition(docs, cl, groups,
                             ratios=splits.Ratio(val=0.2, test=0.2,
                                                 protected=0.0))
    return registry.build(records, dataset="t", source_registry=src_registry,
                          split=split)


def test_admitted_evaluation_produces_a_certified_result(real_dataset, tmp_path):
    from skyla.data import holdout
    others = [f"x-{g}" for g in real_dataset.split.partition_sources("val")]
    adm = access.admit_for_evaluation(real_dataset, train_source_groups=others,
                                      train_dataset_fingerprints=[])
    assert adm.admitted
    r = er.record_from_admission(
        adm, metric="bpb", value=4.0123,
        eval_config={"block_size": 128, "windows": 64},
        split_id=real_dataset.split.split_id,
        source_group_manifest_sha256="b" * 64,
        tokenizer_fingerprint="tok-1", model_fingerprint="model-1",
        scoring_fingerprint="score-1", commit="d" * 40)
    assert r.status() == "certified"
    assert r.disjoint_from_training is True


def test_denied_evaluation_cannot_produce_a_result(real_dataset):
    adm = access.admit_for_evaluation(real_dataset)  # no training sources
    assert adm.denied
    with pytest.raises(er.ResultError, match="denied"):
        er.record_from_admission(adm, metric="bpb", value=4.0)


def test_admission_derived_flag_cannot_be_forced_by_the_caller(real_dataset):
    """disjoint_from_training comes from the gate, not from the caller."""
    adm = access.admit_for_evaluation(real_dataset)  # denied, disjointness unknown
    with pytest.raises(er.ResultError):
        er.record_from_admission(adm, metric="bpb", value=4.0,
                                 disjoint_from_training=True)

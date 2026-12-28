"""Quality scoring, and the refusal to invent the unmeasurable.

The governing instruction is "raw token count is not the primary measure". A
subsystem that satisfies it must (a) not expose a token-count knob that decides
quality, and (b) decline to score dimensions it cannot measure rather than
producing a plausible number.
"""
from __future__ import annotations

import pytest

from skyla.data import quality


GOOD = ("Component alpha processes records in batches and reports failures to "
        "the coordinator, which retries with a bounded backoff. ") * 6


def test_technical_accuracy_is_not_invented():
    d = quality.DimensionScore(quality.Dimension.TECHNICAL_ACCURACY, None,
                               "requires an oracle")
    assert not d.assessed
    assert d.as_dict()["status"] == "NOT_ASSESSED"
    assert d.as_dict()["score"] is None


def test_no_module_level_token_count_metric():
    """Token count must not be a dimension or a weight."""
    names = [d.value for d in quality.Dimension]
    assert not any("token" in n for n in names)
    assert not any("token" in k.value for k in quality.WEIGHTS)


def test_length_alone_does_not_produce_a_high_score():
    """A single enormous, repetitive document is a bad corpus."""
    blob = "log entry line\n" * 20000
    dims = [
        quality.document_score([blob]),
        quality.diversity_score({"only": 1}),
        quality.formatting_score([blob]),
    ]
    comp = quality.composite(dims)
    assert comp["score"] < 0.6, "volume was rewarded"


def test_diverse_sources_beat_one_source():
    one = quality.diversity_score({"a": 100}).score
    many = quality.diversity_score({"a": 25, "b": 25, "c": 25, "d": 25}).score
    assert many > one
    assert one == 0.0


def test_diversity_uses_entropy_not_count():
    """Doubling every count changes nothing; the shape is what is scored."""
    a = quality.diversity_score({"a": 10, "b": 10}).score
    b = quality.diversity_score({"a": 1000, "b": 1000}).score
    assert a == b


def test_language_score_detects_off_profile_text():
    assert quality.language_score([GOOD]).score == 1.0
    greek = ("Η γρήγορη καφέ αλεπού πηδάει πάνω από τον τεμπέλη σκύλο. ") * 10
    assert quality.language_score([greek], ("latin",)).score == 0.0


def test_language_score_ignores_documents_without_letters():
    assert quality.language_score([GOOD, "1234 !!! ---"]).score == 1.0


def test_boilerplate_dominates_generated_files():
    generated = "\n".join(["# " + "=" * 60] * 50 + ["x"])
    assert quality.document_quality(generated)["mostly_boilerplate"]


def test_short_documents_are_flagged():
    assert quality.document_quality("too short")["too_short"]


def test_duplication_zero_fails_the_gate():
    d = quality.DimensionScore(quality.Dimension.DUPLICATION, 0.0, "test")
    comp = quality.composite([d, quality.diversity_score({"a": 1})])
    assert comp["status"] == "FAILED_GATE"
    assert comp["score"] == 0.0
    assert comp["failed_dimension"] == "duplication"


def test_contamination_zero_fails_the_gate():
    d = quality.DimensionScore(quality.Dimension.CONTAMINATION, 0.0, "test")
    assert quality.composite([d])["status"] == "FAILED_GATE"


def test_protected_hit_forces_contamination_to_zero():
    from skyla.data import secrets
    res = secrets.scan(GOOD, path="a.md")
    s = quality.contamination_score([GOOD], [res], protected_hits=1)
    assert s.score == 0.0


def test_review_findings_reduce_but_do_not_zero_contamination():
    from skyla.data import secrets
    clean = secrets.scan(GOOD, path="a.md")
    flagged = secrets.scan("# password = notarealpassword9\n" + GOOD, path="b.md")
    a = quality.contamination_score([GOOD], [clean]).score
    b = quality.contamination_score([GOOD], [flagged]).score
    assert a == 1.0
    assert 0.0 < b < a


def test_composite_is_geometric_not_arithmetic():
    """One weak dimension must pull the score down more than a mean would."""
    strong = [quality.DimensionScore(quality.Dimension.DIVERSITY, 1.0, "t")]
    weak = [quality.DimensionScore(quality.Dimension.DIVERSITY, 0.1, "t")]
    two = quality.composite(strong + weak)
    arithmetic = (1.0 * 0.12 + 0.1 * 0.12) / 0.24
    assert two["score"] < arithmetic


def test_unassessed_dimensions_are_excluded_not_zeroed():
    scored = quality.composite([
        quality.DimensionScore(quality.Dimension.DIVERSITY, 0.9, "t"),
        quality.DimensionScore(quality.Dimension.TECHNICAL_ACCURACY, None, "t"),
    ])
    assert scored["status"] == "SCORED"
    assert scored["score"] > 0.8
    assert "technical_accuracy" in scored["not_assessed"]


def test_empty_corpus_scores_nothing_rather_than_zero():
    comp = quality.composite([])
    assert comp["score"] is None
    assert comp["status"] == "NOT_ASSESSED"


def test_every_dimension_has_a_weight_and_a_method():
    for dim in quality.Dimension:
        if dim in (quality.Dimension.TECHNICAL_ACCURACY,
                   quality.Dimension.DOMAIN_EXPERTISE):
            continue
        assert dim in quality.WEIGHTS
    assert sum(quality.WEIGHTS.values()) == pytest.approx(1.0)


def test_gating_dimensions_are_a_subset_of_weighted_dimensions():
    assert set(quality.GATING) <= set(quality.WEIGHTS)

"""The domain taxonomy: versioned, immutable, and honest about being heuristic."""
from __future__ import annotations

import pytest

from skyla.data import domains as D


def test_seven_areas_are_defined():
    assert len(D.TAXONOMY.areas) == 7
    assert D.TAXONOMY.area_ids == (
        "language", "mathematics", "science", "programming",
        "general_knowledge", "instruction_following", "multilingual")


def test_every_area_has_leaves():
    for a in D.TAXONOMY.area_ids:
        assert D.TAXONOMY.children(a), f"{a} has no leaves"


def test_required_subdomains_are_present():
    required = {
        "language": {"general", "grammar", "vocabulary", "writing", "reading",
                     "explanation", "dialogue", "translation"},
        "mathematics": {"arithmetic", "algebra", "geometry", "statistics",
                        "probability", "reasoning", "logic", "problem_solving"},
        "science": {"physics", "chemistry", "biology", "computer_science",
                    "engineering", "method"},
        "programming": {"languages", "algorithms", "data_structures",
                        "architecture", "debugging", "testing", "documentation",
                        "security"},
        "general_knowledge": {"history", "geography", "culture", "economics",
                              "institutions", "everyday"},
        "instruction_following": {"qa", "step_by_step", "summarization",
                                  "structured_output", "task_planning",
                                  "multi_step"},
    }
    for area, leaves in required.items():
        present = {d.domain_id.split(".", 1)[1]
                   for d in D.TAXONOMY.children(area)}
        assert leaves <= present, f"{area} missing {leaves - present}"


def test_every_leaf_has_a_description():
    for d in D.TAXONOMY.leaves:
        assert d.description
        assert d.parent in D.TAXONOMY.area_ids


def test_taxonomy_fingerprint_is_stable_and_versioned():
    assert D.TAXONOMY.fingerprint() == D.taxonomy().fingerprint()
    assert D.TAXONOMY.taxonomy_id() == "tax-e9c6235dc371"


def test_unknown_taxonomy_version_is_refused():
    with pytest.raises(ValueError, match="not defined"):
        D.taxonomy("2")


def test_multilingual_has_one_leaf_per_language():
    """Requirement: evaluate each language independently, do not aggregate."""
    langs = [d.domain_id for d in D.TAXONOMY.children("multilingual")]
    assert "multilingual.english" in langs
    assert len(langs) == len(set(langs))


# ---------------------------------------------------------------------------
# labelling
# ---------------------------------------------------------------------------

def test_override_outranks_every_heuristic():
    a = D.label_document("tests/x.py", "def f(): pass",
                         overrides={"tests/x.py": "mathematics.algebra"})
    assert a.domain_id == "mathematics.algebra"
    assert a.basis == "explicit override"
    assert a.confidence == 1.0


def test_override_naming_unknown_domain_is_refused():
    with pytest.raises(ValueError, match="unknown domain"):
        D.label_document("x", "", overrides={"x": "not.a.domain"})


def test_structural_path_beats_vocabulary():
    """A file under tests/ is a test whatever words it contains."""
    a = D.label_document("tests/test_math.py",
                         "the theorem proof algebra polynomial")
    assert a.domain_id == "programming.testing"
    assert a.basis == "structural path hint"


def test_extension_is_not_domain_evidence():
    """A .py file can be about anything; the suffix says 'code', not 'subject'."""
    a = D.label_document("skyla/auth.py", "authenticate and sanitize input")
    assert a.domain_id != "programming.languages" or a.confidence < 0.5


def test_code_without_subject_evidence_says_subject_unknown():
    a = D.label_document("skyla/thing.py", "x = 1\ny = 2\n")
    assert a.domain_id == "programming.languages"
    assert a.confidence <= D._CODE_DEFAULT_CONFIDENCE
    assert "subject unknown" in a.basis


def test_keyword_confidence_falls_as_domains_compete():
    focused = D.label_document("x.txt", "theorem proof lemma axiom")
    diffuse = D.label_document("y.txt",
                               "theorem cell algorithm market recipe grammar")
    assert focused.confidence > diffuse.confidence


def test_no_evidence_defaults_low():
    a = D.label_document("README", "some words")
    assert a.confidence <= 0.2


def test_label_corpus_reports_distribution_and_confidence():
    lab = D.label_corpus([("tests/a.py", ""), ("tests/b.py", ""),
                          ("docs/c.md", "")])
    assert lab["n_documents"] == 3
    assert lab["taxonomy_id"] == D.TAXONOMY.taxonomy_id()
    assert 0.0 <= lab["confidence_fraction"] <= 1.0
    assert sum(lab["by_area"].values()) == 3


def test_coverage_report_reports_counts_not_a_score():
    lab = D.label_corpus([("tests/a.py", ""), ("docs/c.md", "")])
    cov = D.coverage_report(lab)
    assert "areas" in cov
    assert "score" not in cov
    assert sum(a["documents"] for a in cov["areas"]) == 2
    assert any(a["empty_leaves"] for a in cov["areas"]), \
        "a corpus this small must report uncovered leaves"


# ---------------------------------------------------------------------------
# language labelling must not fire on English text
# ---------------------------------------------------------------------------

def test_english_text_is_not_labelled_german():
    """`die` is an English verb as well as a German article."""
    text = ("You should not die on this hill. The technique is fine and the "
            "interest is real. Und is not a word here.") * 3
    assert D.label_document("notes.md", text).domain_id != "multilingual.german"


def test_english_text_is_not_labelled_french():
    """`est ` matched inside "per-request"; `les ` inside "handles"."""
    text = ("per-request trace id, handles retries, latest version, the rest "
            "of the request.") * 4
    assert D.label_document("app.py", text).domain_id != "multilingual.french"


def test_language_labels_need_dense_function_words():
    """Real German prose clears the bar; a stray word does not."""
    german = ("Der Antrag wird an die zuständige Stelle weitergeleitet und die "
              "Bearbeitung dauert mehrere Wochen. Das Verfahren ist schriftlich "
              "und die Frist beträgt einen Monat. ") * 4
    a = D.label_document("de.md", german)
    assert a.domain_id == "multilingual.german"


def test_a_language_hint_is_matched_as_a_word():
    assert D._hint_present("est ", "the interest is real") is False
    assert D._hint_present("est ", "c est la vie") is True
    assert D._hint_present("die", "technique") is False
    assert D._hint_present("die", "die Frist") is True

"""Knowledge corpora: domain assignment, dedup, no cross-domain duplication."""
from __future__ import annotations

import pytest

from skyla.data import acquisition as A
from skyla.data import domains, knowledge


def _doc(path, text, source="src7-algorithms-python", lang="en", domain="programming"):
    from skyla.data.ids import sha256_text
    return A.SourceDocument(
        doc_id=f"{source}#{path}", path=path, text=text,
        text_sha256=sha256_text(text), byte_length=len(text.encode()),
        source_id=source, licence_id="MIT", domain=domain, language=lang)


def _long(body: str, n=60) -> str:
    return body + " " + " ".join(f"word{i}" for i in range(n))


# ---------------------------------------------------------------------------
# domain assignment
# ---------------------------------------------------------------------------

def test_algorithms_maths_tree_maps_to_mathematics_leaves():
    d = _doc("maths/prime_sieve_eratosthenes.py", _long("sieve"))
    assert knowledge.leaf_for(d) == "mathematics.arithmetic"


def test_algorithms_physics_tree_maps_to_science_leaves():
    d = _doc("physics/ideal_gas_law.py", _long("gas"))
    assert knowledge.leaf_for(d) == "science.physics"


def test_unmapped_algorithm_file_falls_back_by_area():
    """A filename with no subject evidence gets an area, not a false leaf."""
    d = _doc("maths/some_new_thing.py", _long("code"))
    assert knowledge.leaf_for(d) == "mathematics.reasoning"


def test_biology_chapters_are_science_not_programming():
    """The heuristic labeller called 65 of 69 chapters `programming`."""
    d = _doc("docs/manuscript/unit_I/water_and_life.md", _long("water"),
             source="src7-biology-textbook", domain="science")
    assert knowledge.leaf_for(d) == "science.biology"


def test_euclid_is_geometry():
    d = _doc("heath/I/01.md", _long("proposition"),
             source="src7-euclid-heath", domain="mathematics")
    assert knowledge.leaf_for(d) == "mathematics.geometry"


def test_english_dialogue_is_language_dialogue():
    d = _doc("chatterbot_corpus/data/english/greetings.yml", _long("hello"),
             source="src7-dialogue-corpus", lang="english", domain="language")
    assert knowledge.leaf_for(d) == "language.dialogue"


def test_non_english_dialogue_gets_its_own_language_leaf():
    d = _doc("chatterbot_corpus/data/korean/ai.yml", _long("안녕"),
             source="src7-dialogue-corpus", lang="korean", domain="language")
    assert knowledge.leaf_for(d) == "multilingual.korean"


def test_every_language_leaf_exists_in_taxonomy_v2():
    for code, _ in domains.ACQUIRED_LANGUAGES:
        assert domains.TAXONOMY_V2.get(f"multilingual.{code}") is not None, code


def test_taxonomy_v2_keeps_every_v1_leaf():
    v1 = {d.domain_id for d in domains.TAXONOMY.leaves}
    v2 = {d.domain_id for d in domains.TAXONOMY_V2.leaves}
    assert v1 <= v2, "version 2 must not remove a leaf a frozen dataset uses"


def test_taxonomy_versions_have_different_ids():
    assert domains.TAXONOMY.taxonomy_id() != domains.TAXONOMY_V2.taxonomy_id()


# ---------------------------------------------------------------------------
# corpus grouping
# ---------------------------------------------------------------------------

def _result(source_id, docs):
    return A.AcquisitionResult(
        source_id=source_id, repo="r", commit="c" * 40,
        tarball_sha256="h" * 64, url="u", licence_id="MIT", documents=docs)


def test_reclassification_splits_the_algorithms_source():
    docs = [_doc("maths/abs.py", _long("abs")),
            _doc("physics/hookes_law.py", _long("spring"))]
    r = _result("src7-algorithms-python", docs)
    assert [d.path for d in knowledge.reclassify_programming(r, maths=True)] == [
        "maths/abs.py"]
    assert [d.path for d in knowledge.reclassify_programming(r, maths=False)] == [
        "physics/hookes_law.py"]


def test_reclassified_documents_change_domain_not_content():
    d = _doc("maths/abs.py", _long("abs"))
    out = knowledge.reclassify_programming(
        _result("src7-algorithms-python", [d]), maths=True)[0]
    assert out.domain == "mathematics"
    assert out.text_sha256 == d.text_sha256


def test_short_documents_are_excluded_and_counted():
    docs = [_doc("maths/a.py", "x"), _doc("maths/b.py", _long("b"))]
    corpora = knowledge.domain_corpora([
        _result("src7-euclid-heath", []),
        _result("src7-biology-textbook", []),
        _result("src7-algorithms-python", docs),
        _result("src7-dialogue-corpus", []),
    ])
    assert corpora["mathematics"].excluded.get("too_short") == 1
    assert corpora["mathematics"].n_documents == 1


def test_exact_duplicates_within_a_corpus_are_removed():
    same = _long("identical")
    docs = [_doc("maths/a.py", same), _doc("maths/b.py", same)]
    corpora = knowledge.domain_corpora([
        _result("src7-euclid-heath", []), _result("src7-biology-textbook", []),
        _result("src7-algorithms-python", docs),
        _result("src7-dialogue-corpus", [])])
    assert corpora["mathematics"].n_documents == 1
    assert corpora["mathematics"].excluded.get("exact_duplicate") == 1


def test_blocking_secret_excludes_a_document():
    docs = [_doc("maths/key.py",
                 _long("-----BEGIN RSA PRIVATE KEY-----")),
            _doc("maths/ok.py", _long("ok"))]
    corpora = knowledge.domain_corpora([
        _result("src7-euclid-heath", []), _result("src7-biology-textbook", []),
        _result("src7-algorithms-python", docs),
        _result("src7-dialogue-corpus", [])])
    assert corpora["mathematics"].excluded.get("blocking_secret") == 1


def test_english_and_non_english_dialogue_are_separated():
    docs = [_doc("c/en/greet.yml", _long("hi"), source="src7-dialogue-corpus",
                 lang="english", domain="language"),
            _doc("c/de/hallo.yml", _long("hallo"),
                 source="src7-dialogue-corpus", lang="german", domain="language")]
    corpora = knowledge.domain_corpora([
        _result("src7-euclid-heath", []), _result("src7-biology-textbook", []),
        _result("src7-algorithms-python", []),
        _result("src7-dialogue-corpus", docs)])
    assert corpora["language"].n_documents == 1
    assert corpora["multilingual"].n_documents == 1
    assert corpora["multilingual"].languages() == {"german": 1}


# ---------------------------------------------------------------------------
# cross-domain duplication
# ---------------------------------------------------------------------------

def test_no_document_is_assigned_to_two_domains():
    docs_m = [_doc("maths/a.py", _long("a"))]
    docs_s = [_doc("physics/b.py", _long("b"))]
    corpora = knowledge.domain_corpora([
        _result("src7-euclid-heath", []), _result("src7-biology-textbook", []),
        _result("src7-algorithms-python", docs_m + docs_s),
        _result("src7-dialogue-corpus", [])])
    report = knowledge.cross_domain_duplicates(corpora)
    assert report["ok"] is True
    assert report["n_unique_texts"] == report["n_documents_total"]


def test_duplication_across_domains_is_detected():
    """The same bytes in two domains must be caught, not counted twice."""
    shared = _long("shared text")
    corpora = {
        "mathematics": knowledge.DomainCorpus(
            "mathematics", [_doc("maths/a.py", shared, domain="mathematics")], {}),
        "science": knowledge.DomainCorpus(
            "science", [_doc("docs/b.md", shared, source="src7-biology-textbook",
                             domain="science")], {}),
    }
    report = knowledge.cross_domain_duplicates(corpora)
    assert report["ok"] is False
    assert report["collisions"][0]["domains"] == ["mathematics", "science"]


def test_language_counts_are_per_language_not_aggregated():
    corpus = knowledge.DomainCorpus("multilingual", [
        _doc("c/de/a.yml", _long("a"), lang="german"),
        _doc("c/de/b.yml", _long("b"), lang="german"),
        _doc("c/fr/a.yml", _long("c"), lang="french"),
    ], {})
    assert corpus.languages() == {"french": 1, "german": 2}

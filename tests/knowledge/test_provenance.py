"""Citation integrity, the trust gate, and result-time admission.

These are the tests that matter most: everything else is a ranking preference,
and these are correctness properties that make a citation trustworthy.
"""
from __future__ import annotations

import pytest

from skyla.knowledge import chunk as C
from skyla.knowledge import metadata as M
from skyla.knowledge.evidence import citation as CT

DOC = ("First paragraph long enough to become its own chunk in the chunker, "
       "with a distinctive phrase: the silver theorem of Anaximander.\n\n"
       "Second paragraph, also long enough, mentioning the bronze corollary "
       "which is a different thing entirely from the silver one.\n")


def _meta(**kw):
    base = dict(doc_id="d#1", dataset_version="v", dataset_fingerprint="f",
                source_id="s", path="p.md", licence_id="PD-US",
                licence_verified=True, text_sha256="")
    base.update(kw)
    return M.DocMeta(**base)


def _chunk(text=DOC, start=0, end=None):
    cs = C.chunk_document("d#1", text, "p.md")
    return cs[0]


# -- trust gate -----------------------------------------------------------

def test_verified_permissive_licence_admits():
    ok, why = _meta().admits()
    assert ok and why == "admitted"


def test_missing_licence_refused():
    ok, why = _meta(licence_id="").admits()
    assert not ok and why == "no_licence"


def test_unknown_licence_id_refused_with_its_own_reason():
    # licenses.get() returns an UNKNOWN sentinel, not None. The gate must not be
    # fooled into reporting "forbids training" for an unregistered id.
    ok, why = _meta(licence_id="NOT-A-LICENCE").admits()
    assert not ok
    assert why.startswith("unknown_licence:")


def test_share_alike_licence_refused_pending_review():
    ok, why = _meta(licence_id="CC-BY-SA-4.0").admits()
    assert not ok
    assert "review" in why


def test_unverified_licence_refused():
    ok, why = _meta(licence_verified=False).admits()
    assert not ok and "unverified" in why


def test_quarantine_beats_licence_reason():
    # A quarantined document that is also unverified reports quarantine: it is
    # the more specific, more actionable reason.
    ok, why = _meta(quarantine=("unreviewed_quarantine",),
                    licence_verified=False).admits()
    assert not ok
    assert why.startswith("quarantined:")


def test_licence_summary_reports_attribution_obligation():
    s = M.licence_summary(_meta(licence_id="CC-BY-4.0"))
    assert s["attribution_required"] is True
    assert s["commercial_use"] is True
    assert s["verified"] is True


def test_licence_summary_for_unknown_is_not_optimistic():
    s = M.licence_summary(_meta(licence_id="NOPE"))
    assert s["attribution_required"] is False
    assert s["commercial_use"] is False
    assert s["requires_review"] is True


# -- citation construction ------------------------------------------------

def test_citation_verifies_against_its_document():
    ch = _chunk()
    import hashlib
    cit = CT.build_citation(
        meta=_meta(text_sha256=hashlib.sha256(DOC.encode()).hexdigest()),
        chunk=ch, document_text=DOC, score=1.0, rank=1,
        explanation={}, licence_summary={"licence_id": "PD-US"})
    assert CT.verify(cit, DOC)
    assert DOC[cit.char_start:cit.char_end] == cit.text


def test_citation_records_both_char_and_byte_offsets():
    # Two paragraphs, each long enough (>25 words) that the chunker emits them
    # separately, so the second chunk starts past a block of accented text and
    # its UTF-8 byte offset differs from its character offset.
    first = ("Préface. Le théorème d'argent est ici, et il est long, vraiment, "
             "si bien qu'il remplit la première section entière de ce document, "
             "avec assez de mots pour devenir un morceau à part entière.")
    second = ("Deuxième section. Le corollaire de bronze dit une autre chose "
              "entièrement, et ce passage existe précisément pour décaler les "
              "offsets au-delà du premier bloc de texte accentué.")
    text = first + "\n\n" + second
    chunks = C.chunk_document("d#1", text, "p.md")
    assert len(chunks) == 2, [c.n_words for c in chunks]
    ch = chunks[-1]
    assert ch.start > 0
    import hashlib
    cit = CT.build_citation(
        meta=_meta(text_sha256=hashlib.sha256(text.encode()).hexdigest()),
        chunk=ch, document_text=text, score=1, rank=1, explanation={},
        licence_summary={})
    assert cit.byte_start > cit.char_start
    assert text.encode()[cit.byte_start:cit.byte_end].decode() == cit.text
    assert text[cit.char_start:cit.char_end] == cit.text


def test_citation_refuses_a_chunk_whose_offsets_do_not_match():
    ch = _chunk()
    bad = C.Chunk(doc_id=ch.doc_id, chunk_id=ch.chunk_id, ord=ch.ord,
                  start=ch.start, end=ch.end, text="completely different text",
                  section="")
    with pytest.raises(CT.CitationError):
        CT.build_citation(meta=_meta(), chunk=bad, document_text=DOC,
                          score=1, rank=1, explanation={}, licence_summary={})


def test_citation_refuses_when_document_hash_changed():
    import hashlib
    ch = _chunk()
    with pytest.raises(CT.CitationError):
        CT.build_citation(
            meta=_meta(text_sha256=hashlib.sha256(b"other").hexdigest()),
            chunk=ch, document_text=DOC, score=1, rank=1, explanation={},
            licence_summary={})


def test_citation_refuses_empty_chunk():
    ch = C.Chunk(doc_id="d", chunk_id="d#c0", ord=0, start=0, end=3,
                 text="   ", section="")
    with pytest.raises(CT.CitationError):
        CT.build_citation(meta=_meta(), chunk=ch, document_text="   ",
                          score=1, rank=1, explanation={}, licence_summary={})


def test_quote_is_verbatim_ignores_rewrapping_but_not_word_changes():
    ch = _chunk()
    import hashlib
    cit = CT.build_citation(
        meta=_meta(text_sha256=hashlib.sha256(DOC.encode()).hexdigest()),
        chunk=ch, document_text=DOC, score=1, rank=1, explanation={},
        licence_summary={})
    words = cit.text.split()
    assert CT.quote_is_verbatim(cit, " ".join(words[:8]))
    assert CT.quote_is_verbatim(cit, "\n   ".join(words[:8]))
    assert not CT.quote_is_verbatim(cit, " ".join(words[:7] + ["somethingelse"]))


def test_citation_label_names_path_and_range():
    ch = _chunk()
    import hashlib
    cit = CT.build_citation(
        meta=_meta(text_sha256=hashlib.sha256(DOC.encode()).hexdigest()),
        chunk=ch, document_text=DOC, score=1, rank=3, explanation={},
        licence_summary={})
    label = cit.label()
    assert "p.md" in label and "[3]" in label


# -- conflict detection ---------------------------------------------------

def _cit(text, rank):
    ch = _chunk(text)
    import hashlib
    return CT.build_citation(
        meta=_meta(doc_id=f"d#{rank}", text_sha256=hashlib.sha256(text.encode()).hexdigest()),
        chunk=ch, document_text=text, score=1, rank=rank,
        explanation={}, licence_summary={})


def test_conflict_flags_asymmetric_negation_across_shared_vocabulary():
    from skyla.knowledge.evidence.assemble import detect_conflicts
    a = _cit("Mitochondria are the site of aerobic respiration in eukaryotic "
             "cells and contain their own circular genome of DNA.", 1)
    b = _cit("Mitochondria are not the site of aerobic respiration in "
             "eukaryotic cells and contain no circular genome of DNA.", 2)
    found = detect_conflicts([a, b])
    assert found
    assert found[0]["verdict"].startswith("possible disagreement")
    assert found[0]["resolution"].startswith("both passages are preserved")


def test_no_conflict_for_unrelated_passages():
    from skyla.knowledge.evidence.assemble import detect_conflicts
    a = _cit("Mitochondria are the site of aerobic respiration in eukaryotic "
             "cells and contain their own circular genome of DNA.", 1)
    b = _cit("The triangle ABC is equilateral, and it has been constructed on "
             "the given finite straight line AB as required.", 2)
    assert detect_conflicts([a, b]) == []

"""Parsing and chunking: exact offsets are the property under test."""
from __future__ import annotations

import pytest

from skyla.knowledge import chunk as C
from skyla.knowledge import parse as P

MD = """<!-- transcription note -->
# Proposition 1

*On a given finite straight line to construct an equilateral triangle.*

Let AB be the given finite straight line, and let the circle BCD be described
with centre A and distance AB, and again with centre B and distance BA let the
circle ACE be described, and let CA and CB be joined to the point C.

Therefore the triangle ABC is equilateral, and it has been constructed on the
given finite straight line AB, which is what it was required to do.
"""


def test_markdown_spans_are_ordered_and_disjoint():
    d = P.parse_markdown(MD)
    bounds = [(s.start, s.end) for s in d.spans]
    assert bounds == sorted(bounds)
    for (_, e1), (s2, _) in zip(bounds, bounds[1:]):
        assert e1 <= s2


def test_markdown_leading_comment_is_a_span_not_dropped():
    d = P.parse_markdown(MD)
    assert d.spans[0].kind == "comment"
    assert "transcription note" in MD[d.spans[0].start:d.spans[0].end]


def test_markdown_title_is_extracted():
    assert P.parse_markdown(MD).title == "Proposition 1"


def test_markdown_span_slice_equals_source_text():
    d = P.parse_markdown(MD)
    for s in d.spans:
        assert MD[s.start:s.end] == d.slice(s)


def test_python_docstring_span_is_exact():
    src = '"""Distance utilities."""\nimport math\n\ndef dist(a, b):\n    return a - b\n'
    d = P.parse_python(src)
    doc = [s for s in d.spans if s.kind == "docstring"]
    assert len(doc) == 1
    assert src[doc[0].start:doc[0].end] == "Distance utilities."


def test_python_definition_span_covers_def_line():
    src = "def f(a):\n    return a\n"
    d = P.parse_python(src)
    assert src[d.spans[0].start:d.spans[0].end] == "def f"


def test_dialogue_yaml_turns_are_separate_spans():
    src = ("categories:\n- greetings\nconversations:\n"
           "- - hello there\n  - hi\n- - how are you\n  - fine\n")
    d = P.parse_dialogue_yaml(src)
    turns = [src[s.start:s.end] for s in d.spans if s.kind == "turn"]
    assert turns == ["hello there", "hi", "how are you", "fine"]


def test_dialogue_yaml_reads_categories():
    src = "categories:\n- greetings\nconversations:\n- - hi\n  - hello\n"
    d = P.parse_dialogue_yaml(src)
    cats = [src[s.start:s.end] for s in d.spans if s.kind == "category"]
    assert cats == ["greetings"]


def test_parse_dispatches_by_extension():
    assert P.parse("x = 1\n", "a.py").spans
    assert P.parse("# Title\n\ntext\n", "a.md").spans
    assert P.parse("categories:\n- c\nconversations:\n- - a\n  - b\n",
                   "a.yml").spans


def test_chunk_offsets_select_their_own_text():
    chunks = C.chunk_document("doc#1", MD, "x.md")
    assert chunks
    for c in chunks:
        assert MD[c.start:c.end] == c.text


def test_chunk_ids_are_unique_and_ordered():
    chunks = C.chunk_document("doc#1", MD, "x.md")
    ids = [c.chunk_id for c in chunks]
    assert len(ids) == len(set(ids))
    assert [c.ord for c in chunks] == list(range(len(chunks)))


def test_heading_is_attached_to_following_chunk():
    chunks = C.chunk_document("doc#1", MD, "x.md")
    assert chunks[0].section == "Proposition 1"


def test_short_document_still_produces_a_citable_chunk():
    # A 4-character document is below the 25-word merge threshold, but dropping
    # it would make it unretrievable and uncitable. The chunker emits it;
    # `domain_corpora` is where a minimum-length gate belongs, not here.
    tiny = C.chunk_document("d", "tiny", "x.md")
    assert len(tiny) == 1
    assert tiny[0].text == "tiny"
    one = C.chunk_document("d", "word " * 60, "x.md")
    assert len(one) == 1


def test_long_span_splits_at_sentence_boundaries():
    sentence = ("This sentence exists so that the splitter has somewhere "
                "natural to break and does not have to cut mid-word. ")
    text = sentence * 60
    chunks = C.chunk_document("d", text, "x.md", max_words=100)
    assert len(chunks) > 1
    for c in chunks:
        assert text[c.start:c.end] == c.text
        assert c.n_words <= 130  # allowance for the final short piece


def test_qed_does_not_fragment_a_proof():
    # "Q. E. D." must not split: the guard requires 40 chars since the last break.
    text = ("Therefore the triangle is equilateral. Q. E. D. " * 3)
    chunks = C.chunk_document("d", text, "x.md", max_words=10_000)
    assert len(chunks) == 1


def test_chunk_statistics_reports_unevenness():
    chunks = C.chunk_document("doc#1", MD, "x.md")
    stats = C.chunk_statistics(chunks)
    assert stats["n_chunks"] == len(chunks)
    assert "uneven_note" in stats
    assert stats["words_min"] <= stats["words_max"]


def test_empty_document_yields_no_chunks():
    assert C.chunk_document("d", "", "x.md") == []
    assert C.chunk_document("d", "   \n\n  ", "x.md") == []

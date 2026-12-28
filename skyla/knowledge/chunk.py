"""Chunking: split parsed spans into retrievable, citable units.

A chunk is the unit of retrieval and the unit of citation. Two requirements
collide here and the resolution matters:

* **Small chunks retrieve better.** BM25 saturates on long documents; a query
  matching one paragraph of a 6,000-word chapter scores worse than the same
  query matching a whole 200-word document.
* **Small chunks cite worse.** A 40-word window that begins mid-sentence
  produces a quote no reader can verify.

The rule adopted: **chunks are built from whole structural spans, never from
character windows.** A paragraph is the smallest legal chunk; a heading is
attached to the text that follows it (so a retrieved chunk carries its own
context); code blocks and docstrings stay intact.

Consequence, stated plainly: chunk sizes are *uneven*. Mathematics averages
~200 words, biology ~1,100. The evaluation reports this rather than pretending
the chunker produces uniform units.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import parse as parse_mod
from . import text as text_mod


@dataclass(frozen=True)
class Chunk:
    """A retrievable unit with an exact character range in the original text."""
    doc_id: str
    chunk_id: str
    ord: int
    start: int
    end: int
    text: str
    section: str
    # Position in the corpus-wide index. `ord` is the position *within its
    # document* (it names the chunk: `#c007`); conflating the two makes every
    # lookup after the first document wrong, which is exactly the bug this
    # field exists to prevent.
    global_ord: int = -1

    @property
    def n_words(self) -> int:
        return text_mod.word_count(self.text)

    @property
    def n_terms(self) -> int:
        return len(text_mod.terms(self.text))


# Spans below this many words are merged forward into the next span. A one-line
# heading on its own retrieves on the heading and cites a fragment.
_MIN_WORDS = 25

# A span above this is split at sentence boundaries. Only biology chapters and
# Euclid propositions reach it; splitting keeps BM25 term frequencies meaningful
# and keeps a citation small enough to read.
_MAX_WORDS = 400

_SENTENCE_END = (".", "!", "?", "。", "！", "？", ":", ";", '."', ".'")


def _sentences(text: str) -> list[tuple[int, int]]:
    """Sentence ranges within `text`, tolerant of abbreviations.

    Not a linguistic sentence splitter. It breaks after `.`/`!`/`?` followed by
    whitespace and an uppercase or non-Latin letter, which is what keeps
    "Q. E. D." from fragmenting while still splitting real prose.
    """
    out: list[tuple[int, int]] = []
    start = 0
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch in _SENTENCE_END and i + 1 < n:
            j = i + 1
            while j < n and text[j] in " \t\n":
                j += 1
            if j < n:
                nxt = text[j]
                # "Q. E. D." -> after "Q." the next char is "E", uppercase, so
                # this would split. Require a minimum run length from `start`.
                if (nxt.isupper() or nxt.isdigit() or not nxt.isascii()) \
                        and (j - start) > 40:
                    out.append((start, j))
                    start = j
                    i = j
                    continue
        i += 1
    if start < n:
        out.append((start, n))
    return out


def _split_long(text: str, rel_start: int, max_words: int) -> list[tuple[int, int]]:
    """Split one span into <= max_words pieces at sentence boundaries."""
    total = text_mod.word_count(text)
    if total <= max_words:
        return [(0, len(text))]
    pieces: list[tuple[int, int]] = []
    cur_start = 0
    cur_words = 0
    for s, e in _sentences(text):
        w = text_mod.word_count(text[s:e])
        if cur_words and cur_words + w > max_words:
            pieces.append((cur_start, s))
            cur_start, cur_words = s, w
        else:
            cur_words += w
    if cur_start < len(text):
        pieces.append((cur_start, len(text)))
    return pieces


def chunk_document(doc_id: str, text: str, path: str, *,
                   min_words: int = _MIN_WORDS,
                   max_words: int = _MAX_WORDS) -> list[Chunk]:
    """Structurally chunk one document.

    Every chunk's `start`/`end` index the ORIGINAL `text` unmodified, so a
    citation is `text[chunk.start:chunk.end]` exactly.
    """
    parsed = parse_mod.parse(text, path)
    spans = parsed.spans
    if not spans:
        if text.strip():
            spans = [parse_mod.Span("paragraph", 0, len(text))]
        else:
            return []

    # Group spans into runs: a heading is glued to whatever follows it, and any
    # span under min_words is glued to the next one. Spans are disjoint and
    # ordered, so a group is one contiguous range.
    groups: list[tuple[int, int, str]] = []
    cur_start: int | None = None
    cur_end = 0
    cur_section = ""

    for sp in spans:
        if sp.kind == "heading":
            cur_section = text[sp.start:sp.end].strip()
            if cur_start is None:
                cur_start = sp.start
                cur_end = sp.end
            else:
                cur_end = max(cur_end, sp.end)
            continue

        piece = text[sp.start:sp.end]
        if cur_start is None:
            cur_start, cur_end = sp.start, sp.end
        else:
            cur_end = max(cur_end, sp.end)

        run_words = text_mod.word_count(text[cur_start:cur_end])
        if run_words >= min_words and sp.kind in ("paragraph", "code", "docstring",
                                                  "turn", "list_item"):
            groups.append((cur_start, cur_end, cur_section))
            cur_start, cur_end = None, 0

    if cur_start is not None and cur_end > cur_start:
        groups.append((cur_start, cur_end, cur_section))

    chunks: list[Chunk] = []
    ordn = 0
    for gs, ge, section in groups:
        body = text[gs:ge]
        if not body.strip():
            continue
        for ss, se in _split_long(body, 0, max_words):
            piece = body[ss:se]
            if not piece.strip():
                continue
            start, end = gs + ss, gs + se
            # Trim to non-whitespace edges without changing inner offsets.
            while start < end and text[start].isspace():
                start += 1
            while end > start and text[end - 1].isspace():
                end -= 1
            if start >= end:
                continue
            chunks.append(Chunk(
                doc_id=doc_id,
                chunk_id=f"{doc_id}#c{ordn:03d}",
                ord=ordn, start=start, end=end,
                text=text[start:end], section=section,
            ))
            ordn += 1
    return chunks


def chunk_statistics(chunks: list[Chunk]) -> dict:
    """Distribution of chunk sizes, reported rather than assumed uniform."""
    if not chunks:
        return {"n_chunks": 0}
    sizes = sorted(c.n_words for c in chunks)
    n = len(sizes)

    def pct(p: float) -> int:
        return sizes[min(n - 1, int(p * n))]

    return {
        "n_chunks": n,
        "words_min": sizes[0],
        "words_mean": round(sum(sizes) / n, 1),
        "words_median": pct(0.5),
        "words_p90": pct(0.9),
        "words_max": sizes[-1],
        "uneven_note": ("chunks are whole structural spans, so sizes differ by "
                        "document type; this is a property of the corpus, not a "
                        "chunking parameter to tune"),
    }

"""Text normalization, tokenization and language/script handling.

Everything in PRIME KNOWLEDGE that needs to look at words goes through here, so
that the index, the query path and the evaluator agree on what a "term" is. A
retrieval system whose index tokenizes differently from its queries is measuring
its own inconsistency.

Design constraints, all forced by the environment:

* **Pure Python, stdlib only.** No numpy, no model downloads.
* **No stemming.** Porter/Snowball stemmers are either a dependency or several
  hundred lines of table whose failure mode is silent. A missing stem costs
  recall; a wrong stem silently merges unrelated terms and is invisible in a
  metric. Prefix search (`pref:` matching) recovers most of what stemming buys.
* **Unicode-aware folding but no transliteration.** Bengali, Thai and Devanagari
  text must survive indexing intact. Transliterating them would produce terms
  that look meaningful and match nothing.
* **Deterministic.** No hash randomization, no dict-order dependence.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# script detection
# ---------------------------------------------------------------------------

# Ranges are deliberately coarse: they answer "does this document need a
# different tokenizer path?" not "what language is this?". Language comes from
# the source's directory layout (see `provenance.py`); script comes from bytes.
_SCRIPT_RANGES: tuple[tuple[str, int, int], ...] = (
    ("latin", 0x0041, 0x024F),
    ("greek", 0x0370, 0x03FF),
    ("cyrillic", 0x0400, 0x04FF),
    ("hebrew", 0x0590, 0x05FF),
    ("arabic", 0x0600, 0x06FF),
    ("devanagari", 0x0900, 0x097F),
    ("bengali", 0x0980, 0x09FF),
    ("gurmukhi", 0x0A00, 0x0A7F),
    ("gujarati", 0x0A80, 0x0AFF),
    ("oriya", 0x0B00, 0x0B7F),
    ("tamil", 0x0B80, 0x0BFF),
    ("telugu", 0x0C00, 0x0C7F),
    ("kannada", 0x0C80, 0x0CFF),
    ("malayalam", 0x0D00, 0x0D7F),
    ("thai", 0x0E00, 0x0E7F),
    ("hangul", 0xAC00, 0xD7AF),
    ("hiragana", 0x3040, 0x309F),
    ("katakana", 0x30A0, 0x30FF),
    ("han", 0x4E00, 0x9FFF),
)


def script_of(ch: str) -> str | None:
    """The script of a single character, or None if it is not a letter."""
    cp = ord(ch)
    for name, lo, hi in _SCRIPT_RANGES:
        if lo <= cp <= hi:
            return name
    return None


def dominant_script(text: str) -> str | None:
    """The script most letters in `text` are written in.

    Counting *letters*, not characters, so punctuation and digits in a mostly
    Han document do not influence the answer. Ties resolve to the script seen
    first, which is deterministic.
    """
    counts: dict[str, int] = {}
    order: list[str] = []
    for ch in text:
        s = script_of(ch)
        if s is None:
            continue
        if s not in counts:
            order.append(s)
            counts[s] = 0
        counts[s] += 1
    if not counts:
        return None
    best = max(counts.values())
    for s in order:
        if counts[s] == best:
            return s
    return None


def needs_char_tokenization(script: str | None) -> bool:
    """Scripts written without spaces between words.

    A whitespace tokenizer applied to Thai or Chinese yields whole sentences as
    single terms, which then match nothing unless the query repeats the sentence
    verbatim. Those scripts get character bigrams instead.
    """
    return script in ("thai", "han", "hiragana", "katakana")


# ---------------------------------------------------------------------------
# normalization
# ---------------------------------------------------------------------------

_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff\u2060"), None)

# Typographic variants that NFKC leaves alone but that are the same character
# for retrieval purposes.
_FOLD = {
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"',
    "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u2010": "-", "\u2011": "-",
    "\u00a0": " ", "\u2007": " ", "\u202f": " ",
    "\u00ad": "",  # soft hyphen: a rendering artefact, not part of a word
}


def normalize(text: str) -> str:
    """Canonical form for indexing and for query text.

    Idempotent: `normalize(normalize(x)) == normalize(x)`.

    Deliberately does **not** lowercase-fold diacritics away. NFKC keeps
    "résumé" distinct from "resume", which is correct for retrieval -- a user
    searching for "resume" does not necessarily want the accented word, and
    accent-folding would also mangle Devanagari vowel signs.
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_ZERO_WIDTH)
    for src, dst in _FOLD.items():
        text = text.replace(src, dst)
    # Collapse whitespace but keep paragraph breaks as a single blank line:
    # the chunker uses them, and losing them makes every chunk look like prose.
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# tokenization
# ---------------------------------------------------------------------------

# A term is a run of letters/digits, optionally with internal apostrophes and
# hyphens (so "e-mail" and "don't" stay one term). Leading/trailing punctuation
# is never part of a term.
_WORD_RE = re.compile(r"[^\W_]+(?:['\u2019\-][^\W_]+)*", re.UNICODE)


@dataclass(frozen=True)
class Token:
    """A term plus where it came from in the *normalized* text."""
    term: str
    start: int
    end: int


def tokenize(text: str) -> list[Token]:
    """Terms with character offsets into `text`.

    Offsets are what make exact citation possible: a search hit must be able to
    point at a character range in the normalized document, which
    `provenance.py` maps back to the original bytes.
    """
    out: list[Token] = []
    for m in _WORD_RE.finditer(text):
        t = m.group(0).lower()
        out.append(Token(t, m.start(), m.end()))
    return out


def char_ngrams(text: str, n: int = 2) -> list[Token]:
    """Character n-grams for scripts without word spacing.

    `n=2` is the standard choice for CJK/Thai retrieval without a segmenter.
    Overlapping n-grams mean a query term hits inside longer words, which is
    what a segmenter would have found anyway.
    """
    out: list[Token] = []
    chars = [c for c in text if script_of(c) is not None or c.isdigit()]
    for i in range(len(chars) - n + 1):
        gram = "".join(chars[i:i + n]).lower()
        out.append(Token(gram, 0, 0))  # offsets are not meaningful for ngrams
    return out


def terms(text: str, *, script: str | None = None, ngram: int = 2) -> list[str]:
    """The index terms for `text`, choosing the right tokenizer by script."""
    norm = normalize(text)
    script = script if script is not None else dominant_script(norm)
    if needs_char_tokenization(script):
        return [t.term for t in char_ngrams(norm, ngram)]
    return [t.term for t in tokenize(norm)]


def word_count(text: str) -> int:
    """Words, using the whitespace-independent notion used for MIN_WORDS gates."""
    return len(_WORD_RE.findall(normalize(text)))


def simplify(term: str, max_len: int = 40) -> str:
    """A conservative, documented simplification for prefix matching.

    Truncation only -- this is *not* a stemmer and does not claim to be. It
    exists so `pref:` queries can match inflections, and its failure mode
    (merging "rational" with "rationale") is visible in the evaluation rather
    than hidden behind a stemming table.
    """
    return term[:max_len]

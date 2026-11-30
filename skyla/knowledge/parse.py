"""Document parsing: Markdown/Python/YAML structure into a `ParsedDocument`.

The parser's job is narrow and load-bearing: it must produce *spans* -- exact
character ranges into the original text with a structural label -- without ever
altering that text. Citation accuracy depends on it. If the parser rewrites
anything, every downstream `char_range` is wrong and a citation silently points
at the wrong sentence.

So: no cleanup, no de-duplication, no markdown stripping. Ranges only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# spans
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Span:
    """A character range of the original document with a structural label.

    `start`/`end` are indices into the *original, unmodified* text, end
    exclusive, so `doc.text[s.start:s.end]` is exactly the quoted material.
    """
    kind: str          # heading | paragraph | code | list_item | definition | yaml_pair
    start: int
    end: int
    level: int = 0     # heading level, or list nesting depth

    @property
    def length(self) -> int:
        return self.end - self.start


@dataclass
class ParsedDocument:
    """A document's structure. `text` is the original and is never rewritten."""
    text: str
    spans: list[Span] = field(default_factory=list)
    title: str = ""

    def slice(self, span: Span) -> str:
        return self.text[span.start:span.end]


# ---------------------------------------------------------------------------
# markdown
# ---------------------------------------------------------------------------

_ATX = re.compile(r"^(#{1,6})\s+(.*)$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_LIST = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


def parse_markdown(text: str) -> ParsedDocument:
    """Split Markdown into heading/paragraph/code/list spans.

    Leading HTML comments are recorded as a span kind of their own rather than
    stripped. The Euclid source uses them for transcription notes ("the citation
    on p.75 is blurred, read as [II.6]"), which is provenance information a
    reader of a citation may need -- dropping it would hide editorial judgement
    behind an apparently clean quote.
    """
    spans: list[Span] = []
    title = ""

    # Leading comment block, if any.
    pos = 0
    m = _HTML_COMMENT.match(text.lstrip("\n"))
    if m:
        lead = len(text) - len(text.lstrip("\n"))
        spans.append(Span("comment", lead, lead + m.end()))
        pos = lead + m.end()

    lines = text[pos:].split("\n")
    buf: list[str] = []
    buf_start = 0
    in_fence = False
    fence_start = 0
    offset = pos

    def flush(end_idx: int, kind: str = "paragraph", level: int = 0) -> None:
        nonlocal buf
        if not buf:
            return
        block = "\n".join(buf)
        lead = len(block) - len(block.lstrip())
        trail = len(block.rstrip())
        if trail > lead:
            spans.append(Span(kind, buf_start + lead, buf_start + trail, level))
        buf = []

    for line in lines:
        line_start = offset
        offset += len(line) + 1

        if _FENCE.match(line):
            if in_fence:
                spans.append(Span("code", fence_start, line_start + len(line)))
                in_fence = False
            else:
                flush(line_start)
                in_fence = True
                fence_start = line_start
            continue
        if in_fence:
            continue

        hm = _ATX.match(line)
        if hm:
            flush(line_start)
            level = len(hm.group(1))
            body = hm.group(2).rstrip()
            if body:
                start = line_start + len(hm.group(1)) + 1
                spans.append(Span("heading", start, start + len(body), level))
                if level == 1 and not title:
                    title = body
            continue

        lm = _LIST.match(line)
        if lm:
            flush(line_start)
            body = line[lm.end():].rstrip()
            if body:
                spans.append(Span("list_item", line_start + lm.end(),
                                  line_start + lm.end() + len(body),
                                  len(lm.group(1)) // 2))
            continue

        if not line.strip():
            flush(line_start)
            continue

        if not buf:
            buf_start = line_start
        buf.append(line)

    flush(offset)
    if in_fence and fence_start < len(text):
        # Unterminated fence: take the rest rather than silently dropping it.
        spans.append(Span("code", fence_start, len(text)))
    return ParsedDocument(text=text, spans=spans, title=title)


# ---------------------------------------------------------------------------
# python
# ---------------------------------------------------------------------------

_DEF = re.compile(r"^(\s*)(?:async\s+)?(?:def|class)\s+(\w+)")
_DOCSTRING = re.compile(r'^\s*(?:"""|\'\'\')(.*?)(?:"""|\'\'\')\s*$', re.S)


def parse_python(text: str) -> ParsedDocument:
    """Python module -> docstring, definition and body spans.

    Docstrings are separated out because they are the only prose these modules
    contain. A search for "euclidean distance" wants the docstring, not the
    arithmetic -- and a citation that quotes `return math.dist(...)` as the
    explanation of the concept would be technically exact and completely
    unhelpful.

    This is not an AST parse. `ast` would give exact ranges but chokes on the
    archived Python 2 files that appear in old corpora, and a whole-document
    refusal is worse than approximate spans. Line scanning always yields
    something.
    """
    spans: list[Span] = []
    title = ""

    # A module/function docstring starts on its own line. Matching `^\s*"""` with
    # MULTILINE and requiring the closing quotes on the same line keeps
    # `return '"""'` and multi-line prose from being mistaken for one. The first
    # version anchored at \A only, so a module whose docstring began after a
    # shebang or a `from __future__` import had none detected at all.
    for m in re.finditer(r'^[ \t]*("""|\'\'\')(.*?)\1[ \t]*$', text, re.M | re.S):
        spans.append(Span("docstring", m.start(2), m.end(2)))
        break

    lines = text.split("\n")
    offset = 0
    block_start: int | None = None
    for line in lines:
        line_start = offset
        offset += len(line) + 1
        dm = _DEF.match(line)
        if dm:
            if block_start is not None:
                spans.append(Span("code", block_start, line_start))
                block_start = None
            name = dm.group(2)
            if not title:
                title = name
            spans.append(Span("definition", line_start + len(dm.group(1)),
                              line_start + len(dm.group(0).rstrip()), 0))
            continue
        if block_start is None and line.strip() and not line.startswith("#"):
            block_start = line_start
    if block_start is not None:
        spans.append(Span("code", block_start, len(text)))
    return ParsedDocument(text=text, spans=spans, title=title)


# ---------------------------------------------------------------------------
# yaml (dialogue corpora)
# ---------------------------------------------------------------------------

_PAIR = re.compile(r"^\s*-\s*-\s*(.+?)\s*$")
_FOLLOW = re.compile(r"^\s*-\s+(.+?)\s*$")
_CATEGORY = re.compile(r"^-\s+(\S.*?)\s*$")


def parse_dialogue_yaml(text: str) -> ParsedDocument:
    """A chatterbot-style YAML file -> one span per conversational turn.

    The corpus format is `- - prompt` followed by `- response`, with YAML line
    folding continuing a value on an indented line. Each *turn* becomes a span so
    a citation can quote the question or the answer rather than an arbitrary
    window across both.

    Deliberately not `yaml.safe_load`: the file is untrusted input, the structure
    is three lines of regular grammar, and a real parser would discard the
    offsets that make citation possible.

    The first implementation of this function reported spans that did not match
    their own text -- it searched for `- - ` anywhere on a line while keeping a
    separate line-based offset, so on `conversations:` (which contains `- `) the
    span pointed at the middle of a different line. The rewrite below computes
    each offset from the match object alone, and the test asserts that
    `text[span.start:span.end]` equals the extracted turn for every span.
    """
    spans: list[Span] = []
    in_categories = False

    for m in re.finditer(r"^([^\n]*)", text, re.M):
        line = m.group(1)
        line_start = m.start(1)
        stripped = line.strip()

        if line.startswith("categories:"):
            in_categories = True
            continue
        if in_categories and stripped.startswith("- "):
            body = stripped[2:].strip()
            if body:
                off = line_start + line.index("- ") + 2
                while off - line_start < len(line) and text[off].isspace():
                    off += 1
                spans.append(Span("category", off, off + len(body)))
            continue
        if in_categories and stripped and not stripped.startswith("-"):
            in_categories = False

        # A prompt line: "- - text"
        pm = re.match(r"^(\s*)-\s+-\s+(.*)$", line)
        if pm:
            off = line_start + pm.start(2)
            spans.append(Span("turn", off, off + len(pm.group(2).rstrip()), 0))
            continue
        # A response line: "- text"
        fm = re.match(r"^(\s*)-\s+(.*)$", line)
        if fm and stripped:
            off = line_start + fm.start(2)
            spans.append(Span("turn", off, off + len(fm.group(2).rstrip()), 1))

    return ParsedDocument(text=text, spans=spans)


# ---------------------------------------------------------------------------
# dispatch
# ---------------------------------------------------------------------------


def parse(text: str, path: str) -> ParsedDocument:
    """Choose a parser from the path, falling back to Markdown."""
    p = path.lower()
    if p.endswith(".py"):
        return parse_python(text)
    if p.endswith((".yml", ".yaml")):
        return parse_dialogue_yaml(text)
    if p.endswith((".md", ".markdown", ".txt", "")):
        return parse_markdown(text)
    return parse_markdown(text)

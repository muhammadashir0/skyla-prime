"""M16: token-level analysis primitives, shared by the audit, tests and reports.

Why this module exists
----------------------
`tokenizer.decode([id])` is the wrong tool for inspecting individual tokens. A
byte-level BPE token may hold a UTF-8 continuation byte, which is not valid UTF-8
on its own, so `decode` renders it as U+FFFD. Measuring fragmentation with
`decode` therefore reports either "0% fragmented" (if you test whether the token's
bytes are valid UTF-8, which continuation bytes trivially are as single bytes) or
diverges from the real byte stream. Both are wrong.

The primitives here expand a token to its exact bytes without going through
`decode`, so a character can be traced to the token(s) that carry it. That
distinction changed M16's central measurement: the first audit reported 0%
fragmentation for every language, and the correct figure is 76.7% for Japanese.
"""
from __future__ import annotations

from skyla.native.tokenizer import MERGE_BASE, NativeTokenizer


def token_bytes(tok: NativeTokenizer, token_id: int) -> bytes:
    """Exact UTF-8 byte string a token represents.

    Iterative expansion over an explicit stack: learned tokens nest, so a
    single-level expansion would silently drop the inner tokens.
    """
    out = bytearray()
    stack = [token_id]
    while stack:
        t = stack.pop()
        if t < 256:
            out.append(t)
        elif t < MERGE_BASE:
            continue                    # specials carry no text
        else:
            idx = t - MERGE_BASE
            if idx >= len(tok.merges):
                raise ValueError(f"token {t} outside vocabulary")
            a, b = tok.merges[idx]
            stack.append(b)
            stack.append(a)
    return bytes(out)


def token_text(tok: NativeTokenizer, token_id: int) -> str:
    """Token as text, with U+FFFD where the token alone is not valid UTF-8.

    Use this for display only. Use :func:`token_bytes` for any measurement.
    """
    return token_bytes(tok, token_id).decode("utf-8", errors="replace")


def char_token_span(tok: NativeTokenizer, text: str) -> list[int]:
    """For each character of ``text``, how many tokens carry its bytes.

    1 means the character is entirely inside one token. >1 means the character is
    split across token boundaries, so the model must compose the character from
    several symbols. This is the fragmentation measure that matters for learning.
    """
    ids = tok.encode(text)
    if b"".join(token_bytes(tok, t) for t in ids) != text.encode("utf-8"):
        raise ValueError("token byte stream does not reproduce the input")
    lens = [len(token_bytes(tok, t)) for t in ids]
    spans: list[int] = []
    ti, off = 0, 0
    for ch in text:
        need = len(ch.encode("utf-8"))
        used = 0
        while need > 0:
            avail = lens[ti] - off
            take = avail if avail < need else need
            off += take
            need -= take
            used += 1
            if off == lens[ti]:
                ti += 1
                off = 0
        spans.append(used)
    return spans


def fragment_stats(tok: NativeTokenizer, text: str) -> dict:
    """Fragmentation summary for one text."""
    spans = char_token_span(tok, text)
    n = len(spans)
    if n == 0:
        return {"chars": 0, "split_chars": 0, "char_split_pct": None,
                "tokens_per_char": None}
    split = sum(1 for s in spans if s > 1)
    return {
        "chars": n,
        "split_chars": split,
        "char_split_pct": round(100.0 * split / n, 2),
        "mean_tokens_per_char": round(sum(spans) / n, 4),
    }

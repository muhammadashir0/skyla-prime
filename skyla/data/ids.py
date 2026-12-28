"""Stable identifiers shared by the data subsystem.

Everything here is deterministic and stdlib-only. Two machines with the same
inputs must produce the same identifiers, because an identifier that depends on
insertion order, dict iteration or `hash()` is not an identifier.

`hash()` is deliberately never used: it is salted per process, so anything
derived from it is unreproducible across runs.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def sha256_text(text: str) -> str:
    """SHA-256 of the UTF-8 encoding of `text`."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path: str | Path, chunk: int = 1 << 20) -> str:
    """Streaming file hash, so a 2 GB file does not have to fit in memory."""
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def canonical_json(value) -> str:
    """JSON with sorted keys and no incidental whitespace.

    Used as the input to every identifier, so that a dict built in a different
    order still hashes the same.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def sha256_json(value) -> str:
    return sha256_text(canonical_json(value))


def short_id(digest: str, length: int = 12) -> str:
    """The short prefix used in human-facing version strings.

    Long enough to be collision-free in practice (48 bits), short enough that a
    version string stays readable in a report.
    """
    return digest[:length]


def normalise_text(text: str) -> str:
    """Line endings and trailing whitespace, for hashing only.

    A file that differs solely in CRLF vs LF is the same document. Normalising
    before hashing prevents a re-save from manufacturing a new dataset version,
    which would otherwise break the "a version never changes" guarantee for a
    reason that has nothing to do with content.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in text.split("\n")).strip() + "\n"


def document_id(text: str) -> str:
    """Content identity of one document, after normalisation."""
    return sha256_text(normalise_text(text))

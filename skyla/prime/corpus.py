"""Corpus construction for SKYLA Prime, from this repository's own text.

Why this data: SKYLA Prime directive requirement 6 says every model must be
trained on legally authorised data. This repository is MIT licensed
(Copyright (c) 2026 Muhammad Ashir), so its own source and documentation are
authorised without any third-party terms, scraping, or licence ambiguity. No
external corpus is downloaded, because outbound network access is restricted
here and because an unattributed web scrape would fail requirement 6 anyway.

The consequence must be stated plainly: this is a *smoke-scale* corpus. It
exists to prove the training pipeline is real and reproducible, not to produce
a capable model. See FEASIBILITY.md for what a real corpus would require.

Provenance is recorded in a manifest next to the corpus: every file's path,
size, and SHA-256, plus the git commit. That makes the dataset versioned and
auditable, which is requirement 7.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Directories that must never enter the corpus: vendored code, build output,
# caches, and anything git-ignored. Including them would silently import
# third-party text into a model we describe as trained on our own data.
_EXCLUDED_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "env", "build",
    "dist", ".pytest_cache", ".mypy_cache", ".ruff_cache", "checkpoints",
    ".arena", ".cache", "site-packages", ".tox", ".nox", "coverage", "target",
}

_INCLUDED_SUFFIXES = {".md", ".py", ".sh", ".toml", ".cfg", ".yml", ".yaml"}
# No lockfiles, no generated JSON, no binaries: high-entropy or machine-written
# content teaches the model patterns that do not generalise to language.
_EXCLUDED_SUFFIXES = {".min.js", ".lock", ".json", ".csv", ".png", ".jpg"}


def _git(*args: str) -> str:
    try:
        out = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True,
                             text=True, check=True)
        return out.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def _is_excluded(rel: Path) -> bool:
    if any(part in _EXCLUDED_DIRS for part in rel.parts[:-1]):
        return True
    name = rel.name
    if any(name.endswith(s) for s in _EXCLUDED_SUFFIXES):
        return True
    return rel.suffix not in _INCLUDED_SUFFIXES


def collect_files(root: str | Path | None = None) -> list[Path]:
    """Return corpus source files, sorted for determinism.

    Sorting matters: directory iteration order differs across filesystems, and
    an unsorted corpus changes the token stream, which changes training.
    """
    base = Path(root) if root else REPO_ROOT
    files: list[Path] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base)
        if _is_excluded(rel):
            continue
        files.append(path)
    return files


def build_corpus(root: str | Path | None = None,
                 out_dir: str | Path | None = None) -> dict:
    """Concatenate the corpus and write it plus a provenance manifest."""
    base = Path(root) if root else REPO_ROOT
    files = collect_files(base)
    out = Path(out_dir) if out_dir else base / "skyla" / "prime" / "artifacts"
    out.mkdir(parents=True, exist_ok=True)

    entries = []
    chunks: list[str] = []
    for path in files:
        raw = path.read_bytes()
        rel = str(path.relative_to(base))
        entries.append({
            "path": rel,
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        })
        # A documents separator gives the model a consistent boundary token
        # stream instead of running the last line of one file into the first
        # line of the next, which otherwise teaches a spurious correlation.
        chunks.append(f"<|file:{rel}|>\n")
        chunks.append(raw.decode("utf-8", errors="replace"))
        chunks.append("\n<|endfile|>\n")

    text = "".join(chunks)
    corpus_path = out / "corpus.txt"
    corpus_path.write_text(text, encoding="utf-8")

    manifest = {
        "license": "MIT (Copyright (c) 2026 Muhammad Ashir)",
        "source": "this repository's own source and documentation",
        "git_commit": _git("rev-parse", "HEAD"),
        "git_branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "n_files": len(entries),
        "n_bytes": len(text.encode()),
        "n_chars": len(text),
        "corpus_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "files": entries,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    m = build_corpus()
    print(f"files: {m['n_files']}")
    print(f"chars: {m['n_chars']:,}  bytes: {m['n_bytes']:,}")
    print(f"sha256: {m['corpus_sha256']}")
    print(f"commit: {m['git_commit']}")

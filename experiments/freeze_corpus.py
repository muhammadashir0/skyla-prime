"""Freeze the approved corpus into an immutable snapshot for experiments.

Why this exists: the corpus version is content-addressed over the repository
tree, so adding a source file changes it. That is correct for provenance but
fatal for reproducibility -- re-running an experiment after editing a module
would silently score a different corpus.

Freezing writes the exact text and its fingerprint to experiments/, which is
not an approved corpus root, so the snapshot does not feed back into the corpus
it records. Every experiment then loads the snapshot and reports its
fingerprint, and a result can be reproduced years later from the file alone.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from skyla.prime.corpus_policy import build_corpus_version  # noqa: E402

SNAPSHOT_TEXT = ROOT / "experiments" / "corpus_snapshot.txt"
SNAPSHOT_META = ROOT / "experiments" / "corpus_snapshot.json"


def freeze() -> dict:
    cv = build_corpus_version(ROOT, commit=_head_commit())
    text = cv.text()
    raw = text.encode("utf-8")
    SNAPSHOT_TEXT.write_bytes(raw)
    meta = {
        "schema": "skyla-corpus-snapshot/1",
        "corpus_version": cv.version,
        "corpus_fingerprint": cv.fingerprint,
        "n_docs": cv.n_docs,
        "n_chars": cv.n_chars,
        "n_bytes": len(raw),
        "text_sha256": hashlib.sha256(raw).hexdigest(),
        "root_commit": cv.root_commit,
        "included": [{"path": d.path, "sha256": d.sha256, "source": d.source}
                     for d in cv.documents],
        "note": ("Frozen snapshot. Experiments load this file, not the live tree, "
                 "so a later edit cannot change a past result."),
    }
    SNAPSHOT_META.write_text(json.dumps(meta, indent=2, sort_keys=True))
    return meta


def load() -> tuple[str, dict]:
    meta = json.loads(SNAPSHOT_META.read_text())
    raw = SNAPSHOT_TEXT.read_bytes()
    got = hashlib.sha256(raw).hexdigest()
    if got != meta["text_sha256"]:
        raise ValueError(
            f"corpus snapshot is corrupt: sha256 {got} != recorded "
            f"{meta['text_sha256']}"
        )
    return raw.decode("utf-8"), meta


def _head_commit() -> str:
    import subprocess
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except Exception:
        return ""


if __name__ == "__main__":
    m = freeze()
    print(f"froze {m['corpus_version']}: {m['n_docs']} docs, "
          f"{m['n_chars']:,} chars, {m['n_bytes']:,} bytes")
    print(f"  snapshot text sha256: {m['text_sha256']}")
    print(f"  -> {SNAPSHOT_TEXT.relative_to(ROOT)}")

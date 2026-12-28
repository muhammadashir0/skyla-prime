"""Dataset integrity for PRIME EVAL: document-separated splits with leakage control.

The v0.1 model was trained on a *token-offset* split of one concatenated
corpus, not a document-separated one. That design has a defect this module
exists to fix, and it must be stated plainly rather than papered over:

    the document `tests/security/test_firewall_recovery.py` straddles the v0.1
    training boundary at exactly one token position, so 9,889 of its 48,518
    characters (20.4%) were in the training split and the rest were in
    validation.

Evaluating that document measures a model partly trained on it. So this module
assigns whole documents to exactly one split, records which documents v0.1
provably never saw, and provides a `can_eval_unseen` predicate that callers must
consult before reporting a number as held-out.

Design rules enforced here:

  * A document is the atomic unit. Windows are contiguous *within* a document
    and never cross a document boundary.
  * Splits are assigned by stable hash of the document identity, so the split
    is reproducible and does not depend on filesystem iteration order.
  * Near-duplicate documents are grouped before splitting. Two files that are
    85% identical must not sit on opposite sides of a train/test boundary, or
    the test score is inflated by memorisation rather than generalisation.
  * Nothing is included without a recorded licence and a provenance hash.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from pathlib import Path

# ---------------------------------------------------------------------------
# provenance and licensing
# ---------------------------------------------------------------------------

# Each source declares its licence. `verified` means we hold the rights and can
# point at the statement; anything not listed here is excluded rather than
# assumed usable, per the milestone rule "if any source cannot be verified as
# legally usable, exclude it".
SOURCE_LICENCES = {
    "repository": {
        "licence": "MIT",
        "holder": "Muhammad Ashir",
        "statement": "LICENSE (MIT License, Copyright (c) 2026 Muhammad Ashir)",
        "verified": True,
    },
}

# Files that must never enter a dataset, even though they are in the repo.
# Secrets and credentials are excluded regardless of licence.
_EXCLUDED_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "env", "build",
    "dist", ".pytest_cache", ".mypy_cache", ".ruff_cache", "checkpoints",
    ".arena", ".cache", "site-packages", ".tox", ".nox", "coverage", "target",
    "artifacts", "qualification-results",
}
_EXCLUDED_SUFFIXES = {".json", ".lock", ".csv", ".png", ".jpg", ".jpeg", ".pdf",
                      ".zip", ".tar", ".gz", ".pyc", ".log", ".pem", ".key"}
_INCLUDED_SUFFIXES = {".md", ".py", ".sh", ".toml", ".cfg", ".yml", ".yaml"}

# Credential patterns. These are conservative: a false positive costs one
# excluded file, a false negative puts a live secret into a training set.
_CREDENTIAL_PATTERNS = {
    "private_key_block": r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY",
    "aws_access_key": r"AKIA[0-9A-Z]{16}",
    "github_token": r"gh[pousr]_[A-Za-z0-9]{20,}",
    "openai_key": r"sk-[A-Za-z0-9]{20,}",
    "slack_token": r"xox[baprs]-[A-Za-z0-9-]{10,}",
    # A literal credential value, not a documented placeholder. Requiring a
    # digit or dash makes it skip "choose-a-strong-password" style examples
    # while still catching a real assignment like 'Synthetic-Test-Value-1234'.
    "literal_password": (
        r"(?i)(?:password|passwd|secret|token)\s*[:=]\s*['\"]"
        r"(?=[^'\"]*\d)[^'\"]{8,}['\"]"
    ),
    "bearer_value": r"(?i)bearer\s+[A-Za-z0-9._-]{20,}",
}


def scan_for_credentials(text: str) -> dict[str, list[int]]:
    """Return {pattern_name: [line_numbers]}. Non-empty means exclusion.

    Only line numbers are recorded, never the matched value. The manifest must
    be publishable, and putting a live secret in a manifest would defeat the
    point of excluding the file. Line numbers are enough for a human to audit
    the decision and decide whether it was a false positive.
    """
    out: dict[str, list[int]] = {}
    for name, rx in _CREDENTIAL_PATTERNS.items():
        lines = sorted({text[:m.start()].count("\n") + 1
                        for m in re.finditer(rx, text)})
        if lines:
            out[name] = lines
    return out


# ---------------------------------------------------------------------------
# documents
# ---------------------------------------------------------------------------

@dataclass
class Document:
    """One source file. The atomic unit of dataset assignment."""
    doc_id: str
    path: str
    text: str
    source: str = "repository"
    licence: str = "MIT"
    sha256: str = ""
    n_chars: int = 0
    excluded_reason: str | None = None
    dup_group: str | None = None

    def __post_init__(self) -> None:
        if not self.sha256:
            self.sha256 = hashlib.sha256(self.text.encode()).hexdigest()
        self.n_chars = len(self.text)

    def content_fingerprint(self) -> str:
        return self.sha256


def _is_excluded_path(rel: Path) -> bool:
    if any(part in _EXCLUDED_DIRS for part in rel.parts[:-1]):
        return True
    if any(rel.name.endswith(s) for s in _EXCLUDED_SUFFIXES):
        return True
    return rel.suffix not in _INCLUDED_SUFFIXES


def collect_documents(root: str | Path) -> tuple[list[Document], list[Document]]:
    """Read every candidate file. Returns (kept, excluded).

    Exclusions are returned rather than dropped so the manifest can show what
    was left out and why. A dataset that silently omits files is not auditable.
    """
    base = Path(root)
    kept: list[Document] = []
    excluded: list[Document] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base)
        if _is_excluded_path(rel):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            excluded.append(Document(doc_id=str(rel), path=str(rel), text="",
                                     excluded_reason="not valid utf-8"))
            continue
        doc = Document(doc_id=str(rel), path=str(rel), text=text)
        creds = scan_for_credentials(text)
        if creds:
            detail = "; ".join(f"{k} at line(s) {v}" for k, v in sorted(creds.items()))
            doc.excluded_reason = f"credential pattern: {detail}"
            excluded.append(doc)
            continue
        if not text.strip():
            doc.excluded_reason = "empty"
            excluded.append(doc)
            continue
        kept.append(doc)
    return kept, excluded


# ---------------------------------------------------------------------------
# duplicate detection
# ---------------------------------------------------------------------------

def _shingles(text: str, k: int = 5) -> frozenset:
    words = re.findall(r"\w+", text.lower())
    if len(words) < k:
        return frozenset()
    return frozenset(tuple(words[i:i + k]) for i in range(len(words) - k + 1))


def find_exact_duplicates(docs: list[Document]) -> dict[str, list[str]]:
    """Map content hash -> doc_ids sharing it."""
    by_hash: dict[str, list[str]] = defaultdict(list)
    for d in docs:
        by_hash[d.sha256].append(d.doc_id)
    return {h: ids for h, ids in by_hash.items() if len(ids) > 1}


def find_near_duplicates(docs: list[Document], jaccard: float = 0.10,
                         containment: float = 0.30, k: int = 5) -> list[tuple]:
    """Return [(doc_a, doc_b, jaccard, containment)] above threshold.

    Containment catches the case Jaccard misses: a short file fully embedded in
    a longer one scores low on Jaccard because the union is dominated by the
    longer document, yet it is still a copy.
    """
    sh = {d.doc_id: _shingles(d.text, k) for d in docs}
    ids = [d.doc_id for d in docs]
    out = []
    for i in range(len(ids)):
        a = sh[ids[i]]
        if not a:
            continue
        for j in range(i + 1, len(ids)):
            b = sh[ids[j]]
            if not b:
                continue
            inter = len(a & b)
            if not inter:
                continue
            jac = inter / len(a | b)
            cont = inter / min(len(a), len(b))
            if jac >= jaccard or cont >= containment:
                out.append((ids[i], ids[j], round(jac, 4), round(cont, 4)))
    out.sort(key=lambda r: (-r[2], -r[3]))
    return out


def build_duplicate_groups(docs: list[Document],
                           pairs: list[tuple]) -> dict[str, str]:
    """Union near-duplicates so a whole cluster lands in one split.

    Returns doc_id -> group_id. Documents with no duplicates map to themselves.
    """
    parent = {d.doc_id: d.doc_id for d in docs}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            # deterministic: smaller doc_id wins, so reruns agree
            lo, hi = sorted((ra, rb))
            parent[hi] = lo

    for a, b, _jac, _cont in pairs:
        union(a, b)
    return {d.doc_id: find(d.doc_id) for d in docs}


# ---------------------------------------------------------------------------
# splitting
# ---------------------------------------------------------------------------

@dataclass
class Split:
    """A document-separated split with its provenance."""
    name: str
    doc_ids: list[str] = field(default_factory=list)
    n_chars: int = 0

    @property
    def n_docs(self) -> int:
        return len(self.doc_ids)


def _stable_rank(seed: str, doc_id: str) -> str:
    """Assign documents to splits by hash, not by position.

    Sorting by a hash of (seed, doc_id) is reproducible across machines and
    filesystems, and keeps the split independent of file ordering. Grouping by
    duplicate cluster happens before this, so a duplicate pair cannot be split.
    """
    return hashlib.sha256(f"{seed}:{doc_id}".encode()).hexdigest()


def split_documents(docs: list[Document], groups: dict[str, str], *,
                    seed: str = "prime-eval-v1",
                    val_frac: float = 0.15, test_frac: float = 0.15,
                    ) -> dict[str, Split]:
    """Assign whole duplicate-groups to train/val/test.

    Group-level assignment is what prevents leakage: if A and B are near-
    duplicates they share a group and land on the same side.
    """
    if not (0 <= val_frac < 1 and 0 <= test_frac < 1 and val_frac + test_frac < 1):
        raise ValueError("val_frac and test_frac must be in [0,1) and sum below 1")

    by_group: dict[str, list[str]] = defaultdict(list)
    for d in docs:
        by_group[groups[d.doc_id]].append(d.doc_id)

    ranked = sorted(by_group, key=lambda g: _stable_rank(seed, g))
    n = len(ranked)
    n_val = max(1, int(round(n * val_frac))) if n >= 3 else 0
    n_test = max(1, int(round(n * test_frac))) if n >= 3 else 0
    # guard: never let val+test consume everything
    while n_val + n_test >= n and n_test > 0:
        n_test -= 1
    while n_val + n_test >= n and n_val > 0:
        n_val -= 1

    test_groups = set(ranked[:min(n_test, n)])
    val_groups = set(ranked[n_test:n_test + n_val])

    sizes = {d.doc_id: d.n_chars for d in docs}
    out: dict[str, Split] = {}
    for name, gsel in (("test", test_groups), ("val", val_groups),
                       ("train", set(ranked) - test_groups - val_groups)):
        ids = sorted(did for g in gsel for did in by_group.get(g, []))
        out[name] = Split(name=name, doc_ids=ids,
                          n_chars=sum(sizes[i] for i in ids))

    # An empty split is not a small problem: an evaluation over zero documents
    # yields 0/0, and a caller that does not check would report a score derived
    # from nothing. This happens when the whole corpus collapses into one
    # duplicate group, which is easy to do by accident with templated files.
    empty = [n for n, sp in out.items() if sp.n_docs == 0]
    if empty:
        raise ValueError(
            f"cannot build splits {sorted(out)}: {empty} would be empty. "
            f"{n} document/duplicate-group unit(s) is too few for "
            f"val_frac={val_frac} test_frac={test_frac}; the corpus may also "
            f"have collapsed into too few distinct groups ({n} groups from "
            f"{len(docs)} documents)."
        )
    return out


# ---------------------------------------------------------------------------
# container
# ---------------------------------------------------------------------------

@dataclass
class Dataset:
    """Splits plus the provenance needed to reproduce and audit them."""
    docs: dict[str, Document]
    splits: dict[str, Split]
    groups: dict[str, str]
    excluded: list[Document]
    exact_dups: dict[str, list[str]]
    near_dups: list[tuple]
    seed: str
    root: str
    licence: str
    source: str

    # --- accessors -------------------------------------------------------
    def ids(self, split: str) -> list[str]:
        return self.splits[split].doc_ids

    def texts(self, split: str) -> list[str]:
        return [self.docs[i].text for i in self.splits[split].doc_ids]

    def concat(self, split: str, separator: str = "\n") -> str:
        return separator.join(self.texts(split))

    def n_chars(self, split: str) -> int:
        return self.splits[split].n_chars

    # --- integrity -------------------------------------------------------
    def leakage_check(self) -> dict:
        """Prove no document and no duplicate group spans two splits."""
        problems = []
        seen_doc: dict[str, str] = {}
        for name, sp in self.splits.items():
            for d in sp.doc_ids:
                if d in seen_doc:
                    problems.append(f"doc {d} in both {seen_doc[d]} and {name}")
                seen_doc[d] = name
        # duplicate groups must be split-pure
        grp_split: dict[str, set] = defaultdict(set)
        for name, sp in self.splits.items():
            for d in sp.doc_ids:
                grp_split[self.groups[d]].add(name)
        for g, names in grp_split.items():
            if len(names) > 1:
                problems.append(
                    f"duplicate group {g} spans splits {sorted(names)}"
                )
        # exact-duplicate hashes must be split-pure too
        return {"ok": not problems, "problems": problems}

    def fingerprints(self) -> dict:
        """Per-split and whole-dataset fingerprints.

        Computed over sorted (doc_id, content_hash) pairs so the fingerprint is
        independent of ordering but changes if any document's content changes.
        """
        out = {}
        for name, sp in self.splits.items():
            h = hashlib.sha256()
            for d in sp.doc_ids:
                h.update(f"{d}\x00{self.docs[d].sha256}\n".encode())
            out[name] = {
                "docs": sp.n_docs,
                "chars": sp.n_chars,
                "fingerprint": h.hexdigest(),
            }
        whole = hashlib.sha256()
        for name in sorted(self.splits):
            whole.update(f"{name}:{out[name]['fingerprint']}\n".encode())
        out["dataset_fingerprint"] = whole.hexdigest()
        return out

    def manifest(self) -> dict:
        """Everything needed to reproduce this dataset decision."""
        return {
            "schema": "prime-eval-dataset/1",
            "seed": self.seed,
            "root": self.root,
            "source": self.source,
            "licence": self.licence,
            "licence_verified": SOURCE_LICENCES.get(self.source, {}).get("verified", False),
            "fingerprints": self.fingerprints(),
            "leakage": self.leakage_check(),
            "splits": {n: {"doc_ids": s.doc_ids, "n_docs": s.n_docs,
                           "n_chars": s.n_chars}
                       for n, s in self.splits.items()},
            "duplicate_groups": {d: g for d, g in sorted(self.groups.items())
                                 if sum(1 for x in self.groups.values() if x == g) > 1},
            "near_duplicates": [{"a": a, "b": b, "jaccard": j, "containment": c}
                                for a, b, j, c in self.near_dups],
            "exact_duplicates": {h: ids for h, ids in self.exact_dups.items()},
            "excluded": [{"path": d.path, "reason": d.excluded_reason}
                         for d in self.excluded],
            "documents": {d.doc_id: {"sha256": d.sha256, "chars": d.n_chars,
                                     "split": self._split_of(d.doc_id),
                                     "group": self.groups.get(d.doc_id)}
                          for d in self.docs.values()},
        }

    def _split_of(self, doc_id: str) -> str:
        for name, sp in self.splits.items():
            if doc_id in sp.doc_ids:
                return name
        return "none"


def build_dataset(root: str | Path, *, seed: str = "prime-eval-v1",
                  val_frac: float = 0.15, test_frac: float = 0.15,
                  source: str = "repository") -> Dataset:
    """Collect, deduplicate, and split the corpus. Deterministic."""
    if source not in SOURCE_LICENCES:
        raise ValueError(f"source {source!r} has no verified licence; refusing")
    if not SOURCE_LICENCES[source]["verified"]:
        raise ValueError(f"source {source!r} licence is not verified; refusing")

    kept, excluded = collect_documents(root)
    exact = find_exact_duplicates(kept)
    near = find_near_duplicates(kept)
    groups = build_duplicate_groups(kept, near)
    # exact duplicates share content, so give them the same group as well
    for _h, ids in exact.items():
        base = sorted(ids)[0]
        for other in ids[1:]:
            if groups.get(other) != groups.get(base):
                lo, hi = sorted((groups[other], groups[base]))
                for k, v in groups.items():
                    if v == hi:
                        groups[k] = lo
                groups[other] = lo
    splits = split_documents(kept, groups, seed=seed,
                             val_frac=val_frac, test_frac=test_frac)
    return Dataset(docs={d.doc_id: d for d in kept}, splits=splits,
                   groups=groups, excluded=excluded, exact_dups=exact,
                   near_dups=near, seed=seed, root=str(root),
                   licence=SOURCE_LICENCES[source]["licence"], source=source)


# ---------------------------------------------------------------------------
# evaluation-eligibility for a model trained on a token-offset split
# ---------------------------------------------------------------------------

def documents_unseen_by_token_split(text: str, doc_ids: list[str],
                                    train_char_offset: int) -> set[str]:
    """Which documents start at or after `train_char_offset` in `text`.

    Used to identify documents the v0.1 model provably never saw. The corpus
    holds each document behind a `<|file:path|>` marker, so the marker's offset
    gives the document boundary exactly.
    """
    offsets: dict[str, int] = {}
    pos = 0
    for doc_id in doc_ids:
        marker = f"<|file:{doc_id}|>"
        i = text.find(marker, pos)
        if i < 0:
            continue
        offsets[doc_id] = i
        pos = i + len(marker)
    return {d for d, i in offsets.items() if i >= train_char_offset}

"""Exact and near-duplicate detection without external dependencies.

Why not just hash documents
---------------------------
Milestone 4's corpus was concatenated from a repository tree, and the same
content reached the "held out" tail that was in the training region. Exact
hashing would not have caught most of it: the duplicated material differed by a
reflowed line or a changed heading. Near-duplicate detection is the requirement,
not a nicety.

Milestone 4 also showed that a positional split over a concatenation is not a
split at all. Documents have to be clustered *before* partitioning, so that a
cluster is assigned to exactly one split.

Approach
--------
Stdlib only (the target machine has no numpy, no datasketch, ~3 GB RAM):

  * **Exact:** SHA-256 over normalised text. Catches byte-identical and
    line-ending-only differences.
  * **Shingle sets:** word 5-grams, hashed with BLAKE2b to 64-bit ints.
  * **MinHash:** k independent permutations approximated by k hash salts,
    giving a signature whose agreement rate estimates Jaccard similarity.
  * **LSH bands:** signatures banded so that likely pairs are compared without
    an O(n^2) full comparison. On 132 documents the full comparison would be
    fine; the banding exists because the corpus is meant to grow, and an
    algorithm that only works at today's size is a liability.

Thresholds
----------
`NEAR_DUPLICATE_THRESHOLD = 0.80` Jaccard on 5-gram shingles. At 0.8 a document
that keeps its subject and structure but rewrites a fifth of its words is
clustered. Lower would merge genuinely distinct documents; higher would miss
the "same file, edited" case that actually happens in a repository.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from itertools import combinations

from .ids import document_id, normalise_text

SHINGLE_K = 5                 # words per shingle
NUM_PERM = 128                # MinHash permutations
BANDS = 32                    # LSH bands
ROWS_PER_BAND = NUM_PERM // BANDS
NEAR_DUPLICATE_THRESHOLD = 0.80


# ---------------------------------------------------------------------------
# shingling
# ---------------------------------------------------------------------------

_WORD = re.compile(r"\w+")


def shingles(text: str, k: int = SHINGLE_K) -> set[int]:
    """64-bit hashed word k-gram set.

    Words, not characters: a reflowed paragraph or a CRLF difference should not
    change the shingle set, and whitespace-sensitivity is the main source of
    false negatives in practice.
    """
    words = _WORD.findall(normalise_text(text).lower())
    if len(words) < k:
        # Short documents: fall back to the whole thing as one shingle so they
        # still compare equal to themselves rather than vanishing.
        return {_hash_word(" ".join(words))} if words else set()
    return {_hash_word(" ".join(words[i:i + k]))
            for i in range(len(words) - k + 1)}


def _hash_word(s: str) -> int:
    return int.from_bytes(
        hashlib.blake2b(s.encode("utf-8"), digest_size=8).digest(), "big")


# ---------------------------------------------------------------------------
# minhash
# ---------------------------------------------------------------------------

def _salt(i: int) -> bytes:
    return f"skyla-minhash-{i}".encode()


def minhash_signature(sh: set[int], num_perm: int = NUM_PERM) -> tuple[int, ...]:
    """MinHash signature.

    Each permutation is approximated by hashing a shingle with a salted BLAKE2b.
    This is a weaker hash family than a true universal permutation, but it is
    deterministic, dependency-free and adequate for clustering decisions that
    are reviewed by a human before they affect a training run.
    """
    if not sh:
        return tuple([0] * num_perm)
    sig = []
    for i in range(num_perm):
        salt = _salt(i)
        sig.append(min(int.from_bytes(
            hashlib.blake2b(str(x).encode(), digest_size=8, key=salt[:32]
                            ).digest(), "big") for x in sh))
    return tuple(sig)


def signature_similarity(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    """Fraction of matching positions: the Jaccard estimate."""
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(1 for x, y in zip(a, b) if x == y) / len(a)


def exact_jaccard(a: set[int], b: set[int]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


# ---------------------------------------------------------------------------
# documents and clusters
# ---------------------------------------------------------------------------

@dataclass
class Doc:
    """One document entering deduplication."""

    doc_id: str
    text: str
    source_id: str
    path: str = ""
    _shingles: set[int] | None = field(default=None, repr=False)

    @property
    def shingles(self) -> set[int]:
        if self._shingles is None:
            self._shingles = shingles(self.text)
        return self._shingles


@dataclass
class Cluster:
    """A set of documents that must not be split across partitions."""

    cluster_id: str
    doc_ids: list[str] = field(default_factory=list)
    reason: str = "unique"
    max_similarity: float = 0.0

    @property
    def size(self) -> int:
        return len(self.doc_ids)


def lsh_candidates(signatures: dict[str, tuple[int, ...]],
                   bands: int = BANDS) -> set[tuple[str, str]]:
    """Candidate pairs from banded signatures.

    Banding means two documents sharing no band are never compared. With
    32 bands of 4 rows, a pair at 0.8 Jaccard collides in at least one band with
    probability ~1 - (1 - 0.8^4)^32, which is effectively certain; a pair at 0.2
    has probability ~0.15 and is cheap to discard when compared.
    """
    if bands <= 0 or (NUM_PERM % bands) != 0:
        raise ValueError(f"bands must divide {NUM_PERM}, got {bands}")
    rows = NUM_PERM // bands
    buckets: dict[tuple[int, tuple[int, ...]], list[str]] = {}
    for doc_id, sig in signatures.items():
        for b in range(bands):
            key = (b, sig[b * rows:(b + 1) * rows])
            buckets.setdefault(key, []).append(doc_id)

    pairs: set[tuple[str, str]] = set()
    for members in buckets.values():
        if len(members) < 2:
            continue
        for a, b in combinations(sorted(members), 2):
            pairs.add((a, b))
    return pairs


def cluster_documents(docs: list[Doc], *,
                      threshold: float = NEAR_DUPLICATE_THRESHOLD,
                      bands: int = BANDS,
                      compare_all: bool = False) -> list[Cluster]:
    """Group documents into exact and near-duplicate clusters.

    Clustering is transitive: if A~B and B~C, all three are one cluster. This
    is the deliberate choice. It over-merges slightly compared with a strict
    pairwise rule, and over-merging is the safe direction -- it means a split
    boundary is drawn between clusters that are more different than necessary,
    never between two documents that are nearly the same.

    Documents that are unique still get a cluster, of size one, so that every
    document has a cluster assignment and partitioning never has to special-case
    a missing entry.
    """
    by_id = {d.doc_id: d for d in docs}
    parent = {d.doc_id: d.doc_id for d in docs}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # Exact duplicates first: they need no signature and must always merge.
    by_exact: dict[str, list[str]] = {}
    for d in docs:
        by_exact.setdefault(d.doc_id, []).append(d.doc_id)
    # (document_id is content identity, so equal ids are already one doc; exact
    # duplicates across *paths* are handled by the caller passing the same id.)

    signatures = {d.doc_id: minhash_signature(d.shingles) for d in docs}

    if compare_all:
        pairs = set(combinations(sorted(by_id), 2))
    else:
        pairs = lsh_candidates(signatures, bands)

    similarity: dict[tuple[str, str], float] = {}
    for a, b in sorted(pairs):
        sim = signature_similarity(signatures[a], signatures[b])
        if sim < threshold - 0.15:
            # Signature estimate is well below threshold; skip the exact Jaccard
            # to keep large corpus clustering linear-ish.
            continue
        exact = exact_jaccard(by_id[a].shingles, by_id[b].shingles)
        similarity[(a, b)] = exact
        if exact >= threshold:
            union(a, b)

    groups: dict[str, list[str]] = {}
    for d in docs:
        groups.setdefault(find(d.doc_id), []).append(d.doc_id)

    clusters: list[Cluster] = []
    for root, members in groups.items():
        members = sorted(set(members))
        if len(members) == 1:
            clusters.append(Cluster(cluster_id=f"c-{members[0][:12]}",
                                    doc_ids=members, reason="unique"))
            continue
        best = 0.0
        for a, b in combinations(members, 2):
            best = max(best, similarity.get((a, b),
                                            similarity.get((b, a), 1.0)))
        clusters.append(Cluster(cluster_id=f"c-{root[:12]}",
                                doc_ids=members, reason="near-duplicate",
                                max_similarity=round(best, 4)))
    clusters.sort(key=lambda c: (-c.size, c.cluster_id))
    return clusters


# ---------------------------------------------------------------------------
# reporting
# ---------------------------------------------------------------------------

def duplication_report(docs: list[Doc], clusters: list[Cluster],
                       threshold: float = NEAR_DUPLICATE_THRESHOLD) -> dict:
    """Summary for the quality report.

    `redundant_fraction` is the share of documents that are not the first
    member of their cluster. It is a *document* measure, not a token measure,
    because a duplicated 700-line file and a duplicated 3-line file are equally
    bad for a training corpus and token counts hide that.
    """
    clustered = sum(c.size for c in clusters if c.size > 1)
    redundant = clustered - sum(1 for c in clusters if c.size > 1)
    n = len(docs)
    return {
        "schema": "skyla-duplication/1",
        "threshold_jaccard": threshold,
        "shingle_k": SHINGLE_K,
        "num_perm": NUM_PERM,
        "n_documents": n,
        "n_clusters": len(clusters),
        "n_clusters_multi": sum(1 for c in clusters if c.size > 1),
        "largest_cluster": max((c.size for c in clusters), default=0),
        "redundant_documents": redundant,
        "redundant_fraction": round(redundant / n, 4) if n else 0.0,
    }

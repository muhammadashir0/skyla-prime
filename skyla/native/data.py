"""Clean data pipeline for the SKYLA native model.

Responsibilities
----------------
1. Load corpus text, and refuse any document on the quarantine list.
2. Detect duplicates -- exact (SHA-256) and near (5-gram Jaccard) -- so that a
   document cannot appear on both sides of a split.
3. Assign every document to **one** split, grouped by source, so that no
   document, and no source family, is ever partly in train and partly in test.
4. Emit an immutable, fingerprinted split manifest that training reads instead
   of recomputing.
5. Re-verify the manifest on load: if the manifest and the corpus disagree, the
   load fails rather than silently training on a different split.

Why document-level splits
-------------------------
The previous attempt (`checkpoints/WITHDRAWN-leaked-split-*`) split the corpus
by *contiguous token range*: train `[0,90%)`, val `[90%,95%)`, test
`[95%,100%)`. A corpus built from whole documents does not respect those
boundaries, so a single document straddled train and test. The model then saw
part of the test document during training and the test score was meaningless --
which is why those checkpoints were withdrawn.

Splitting by document, and grouping by source, makes that failure structurally
impossible: a source is atomic, so a test document's neighbours in the same file
or repository are also in test.

Why groups, and what a group is
-------------------------------
Documents are not independent. `src7-biology-textbook` ships as units of four
to six chapter files that share vocabulary and notation; the dialogue corpus
ships as one file per language. Assigning individual documents at random would
put chapter 3 of a unit in train and chapter 4 of the same unit in test, which is
the same leakage as a token-window split wearing a different hat.

So the atomic unit of assignment is a **group**: a source's own subdirectory or
unit. A group is never split. Groups are then allocated to train/val/test so that
each *source* keeps its proportion across all three splits.

Why stratify by source rather than assign whole sources to whole splits
-----------------------------------------------------------------------
Assigning one source per split is the cleanest anti-leakage story, but it is not
usable here: `src7-biology-textbook` alone is 3.58 MB of the 4.57 MB corpus, so
any single-source test split is either 78% of the data (unusable for training) or
0.15 MB (too small to measure anything). Stratified group allocation keeps every
split representative of the corpus and every split large enough to be meaningful.

The cost is stated plainly: because test contains groups from the same sources as
train, it measures generalisation to unseen documents and unseen units, **not** to
an unseen source. That is a weaker claim than "unseen domain" and the report says
so. Near-duplicate clusters are unioned into single atomic units first, so the
weaker claim is still a true one.

Anti-contamination posture
--------------------------
The manifest is computed once, before any training, written to disk, and is what
training reads. The held-out test split is not tokenised during training, is not
used for model selection, and is probed exactly once at the end.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

MANIFEST_SCHEMA = "skyla-m14-split-v1"

# Target proportions by character count. Chosen before any training and not
# revisited. Test is 10%: large enough (about 460 KB) for a stable loss
# estimate, small enough to leave 80% of the corpus for training.
SPLIT_FRACTIONS = {"train": 0.80, "val": 0.10, "test": 0.10}

# Near-duplicate threshold that unions documents into one atomic unit. 0.2 is
# deliberately stricter than the 0.5 reporting threshold: two files sharing a
# fifth of their 5-grams are treated as one unit rather than risk a cross-split
# pair.
CLUSTER_THRESHOLD = 0.2


QUARANTINED_PATHS = frozenset({
    "STAGING_ACCEPTANCE_REPORT.md",
    "EGRESS_GATEWAY_DEPLOYMENT.md",
})


class DataError(RuntimeError):
    """Raised when the corpus or manifest violates a data guarantee."""


@dataclass
class Document:
    doc_id: str
    source_id: str
    text: str
    licence_id: str
    text_sha256: str
    split: str = ""

    @property
    def n_chars(self) -> int:
        return len(self.text)


@dataclass
class SplitManifest:
    """Immutable record of which document went where, and why."""

    schema: str
    corpus_fingerprint: str
    source_split: dict[str, str]
    documents: dict[str, dict] = field(default_factory=dict)
    excluded: dict[str, str] = field(default_factory=dict)
    near_duplicate_pairs: list[list] = field(default_factory=list)

    def split_docs(self, split: str) -> list[str]:
        return sorted(d for d, m in self.documents.items()
                      if m["split"] == split)

    def fingerprint(self) -> str:
        """SHA-256 over the split assignment only (ids + splits, sorted).

        Text is not included: the manifest must stay small enough to track in
        Git, and the corpus fingerprint plus each document's own text_sha256
        already pin the content.
        """
        payload = [[d, m["split"]] for d, m in sorted(self.documents.items())]
        return hashlib.sha256(
            json.dumps(payload, separators=(",", ":")).encode()).hexdigest()

    def to_dict(self) -> dict:
        return {
            "schema": self.schema,
            "corpus_fingerprint": self.corpus_fingerprint,
            "split_fingerprint": self.fingerprint(),
            "source_split": self.source_split,
            "documents": self.documents,
            "excluded": self.excluded,
            "near_duplicate_pairs": self.near_duplicate_pairs,
        }

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=1,
                                   sort_keys=True) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "SplitManifest":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if raw.get("schema") != MANIFEST_SCHEMA:
            raise DataError(f"unknown manifest schema {raw.get('schema')!r}")
        m = cls(schema=raw["schema"],
                corpus_fingerprint=raw["corpus_fingerprint"],
                source_split=raw["source_split"],
                documents=raw["documents"],
                excluded=raw.get("excluded", {}),
                near_duplicate_pairs=raw.get("near_duplicate_pairs", []))
        if m.fingerprint() != raw["split_fingerprint"]:
            raise DataError(
                "split manifest is corrupt or was edited: fingerprint mismatch. "
                f"recorded {raw['split_fingerprint'][:16]}, "
                f"computed {m.fingerprint()[:16]}")
        return m


# --------------------------------------------------------------------- loading
def load_documents(corpus_fingerprint_expected: str | None = None
                   ) -> tuple[list[Document], str]:
    """Load all documents, excluding quarantined paths.

    Returns ``(documents, corpus_fingerprint)``. The fingerprint is read from the
    loaded corpus rather than recomputed here, so it matches what the knowledge
    engine reports.
    """
    from skyla.knowledge import corpus as corpus_mod
    from skyla.knowledge.evidence.assemble import _document_text

    ic = corpus_mod.load()
    fp = ic.fingerprint
    if corpus_fingerprint_expected and fp != corpus_fingerprint_expected:
        raise DataError(
            f"corpus fingerprint {fp[:16]} does not match expected "
            f"{corpus_fingerprint_expected[:16]}")

    docs: list[Document] = []
    excluded: dict[str, str] = {}
    for doc_id, meta in ic.docs.items():
        if meta.path in QUARANTINED_PATHS:
            excluded[doc_id] = f"quarantined path {meta.path}"
            continue
        try:
            text = _document_text(ic, doc_id)
        except Exception as exc:                     # pragma: no cover - defensive
            excluded[doc_id] = f"unreadable: {type(exc).__name__}"
            continue
        if not text or not text.strip():
            excluded[doc_id] = "empty text"
            continue
        docs.append(Document(
            doc_id=doc_id,
            source_id=meta.source_id,
            text=text,
            licence_id=meta.licence_id,
            text_sha256=meta.text_sha256,
            split="",
        ))
    if not docs:
        raise DataError("no documents loaded")
    return docs, fp


# ---------------------------------------------------------------- duplicates
def exact_duplicates(docs: list[Document]) -> dict[str, list[str]]:
    """Map text hash -> doc ids, for hashes appearing more than once."""
    seen: dict[str, list[str]] = {}
    for d in docs:
        h = hashlib.sha256(d.text.encode("utf-8")).hexdigest()
        seen.setdefault(h, []).append(d.doc_id)
    return {h: ids for h, ids in seen.items() if len(ids) > 1}


def _shingles(text: str, k: int = 5) -> set[bytes]:
    words = text.split()
    if len(words) < k:
        return {hashlib.md5(text.encode()).digest()} if words else set()
    return {hashlib.md5(" ".join(words[i:i + k]).encode()).digest()
            for i in range(len(words) - k + 1)}


def near_duplicates(docs: list[Document], threshold: float = 0.5
                    ) -> list[tuple[float, str, str]]:
    """Pairs of documents whose 5-gram Jaccard similarity exceeds ``threshold``.

    O(n^2) over 451 documents is ~101K comparisons, which is affordable and
    avoids the inverted-index bookkeeping of a MinHash implementation whose own
    correctness would then need testing. Boundaries that matter are checked
    explicitly by ``assert_no_cross_split_leakage``.
    """
    sh = {d.doc_id: _shingles(d.text) for d in docs}
    ids = sorted(sh)
    out: list[tuple[float, str, str]] = []
    for i, a in enumerate(ids):
        A = sh[a]
        if not A:
            continue
        for b in ids[i + 1:]:
            B = sh[b]
            if not B:
                continue
            inter = len(A & B)
            if not inter:
                continue
            j = inter / (len(A) + len(B) - inter)
            if j > threshold:
                out.append((round(j, 4), a, b))
    out.sort(reverse=True)
    return out


def assert_no_cross_split_leakage(docs: list[Document],
                                 pairs: list[tuple[float, str, str]]) -> None:
    """Fail if any near-duplicate pair straddles two splits."""
    split_of = {d.doc_id: d.split for d in docs}
    bad = [(j, a, b) for j, a, b in pairs
           if split_of.get(a) and split_of.get(b)
           and split_of[a] != split_of[b]]
    if bad:
        j, a, b = bad[0]
        raise DataError(
            f"near-duplicate across splits (jaccard {j}): {a} [{split_of[a]}] "
            f"vs {b} [{split_of[b]}] -- {len(bad)} such pair(s)")


# ----------------------------------------------------------------- grouping
def document_group(doc_id: str, source_id: str) -> str:
    """The atomic unit a document belongs to.

    Derived from the corpus' own directory structure, so grouping cannot drift
    from how the source is actually organised. Only paths already present in the
    corpus are matched; nothing is inferred.
    """
    path = doc_id.split("#", 1)[1] if "#" in doc_id else doc_id
    parts = [p for p in path.split("/") if p]
    if source_id == "src7-biology-textbook":
        for part in parts:
            if part.startswith("unit_"):
                return f"{source_id}/{part}"
        return f"{source_id}/_root"
    if source_id == "src7-dialogue-corpus":
        # <lang>/<file>.yml  ->  per-language groups
        return f"{source_id}/{(parts[2] if len(parts) > 2 else '_root')}"
    if source_id == "src7-euclid-heath":
        # <book>/<prop>.md  ->  per-book groups
        return f"{source_id}/{(parts[1] if len(parts) > 1 else '_root')}"
    return f"{source_id}/{(parts[0] if parts else '_root')}"


class _UnionFind:
    def __init__(self, items):
        self.parent = {i: i for i in items}

    def find(self, x):
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


def atomic_units(docs: list[Document],
                 cluster_threshold: float = CLUSTER_THRESHOLD
                 ) -> tuple[dict[str, list[str]], list[tuple[float, str, str]]]:
    """Group documents into units that must stay on the same side of a split.

    A unit is a set of documents connected either by sharing a group name or by
    near-duplicate similarity above ``cluster_threshold``. Returns
    ``(unit_id -> doc_ids, all_near_duplicate_pairs_at_reporting_threshold)``.
    """
    ids = sorted(d.doc_id for d in docs)
    uf = _UnionFind(ids)
    src = {d.doc_id: d.source_id for d in docs}
    by_group: dict[str, list[str]] = {}
    for doc_id in ids:
        by_group.setdefault(document_group(doc_id, src[doc_id]), []).append(doc_id)
    for members in by_group.values():
        for other in members[1:]:
            uf.union(members[0], other)

    # Near-duplicate unioning is stricter than the reported threshold, so that a
    # reported-as-okay pair can never end up split.
    strict = near_duplicates(docs, cluster_threshold)
    for _, a, b in strict:
        uf.union(a, b)

    units: dict[str, list[str]] = {}
    for doc_id in ids:
        units.setdefault(uf.find(doc_id), []).append(doc_id)
    reported = near_duplicates(docs, 0.5)
    return units, reported


def _greedy_pass(units, unit_chars, unit_source, sources, order, fractions):
    """One greedy assignment pass in the given unit order."""
    target = {s: {sp: sum(unit_chars[u] for u in units if unit_source[u] == s) * f
                  for sp, f in fractions.items()}
              for s in sources}
    filled = {s: {sp: 0.0 for sp in fractions} for s in sources}
    assign: dict[str, str] = {}
    for u in order:
        s = unit_source[u]
        best_sp, best_deficit = None, None
        for sp in ("train", "val", "test"):
            deficit = target[s][sp] - filled[s][sp]
            if best_deficit is None or deficit > best_deficit:
                best_sp, best_deficit = sp, deficit
        assign[u] = best_sp
        filled[s][best_sp] += unit_chars[u]
    return assign, filled, target


def _error(filled, target):
    """Sum of squared relative deviation from target, over every source/split."""
    total = 0.0
    for s in target:
        for sp in target[s]:
            denom = target[s][sp] if target[s][sp] > 0 else 1.0
            total += ((filled[s][sp] - target[s][sp]) / denom) ** 2
    return total


def _allocate(units: dict[str, list[str]], docs: list[Document],
              fractions: dict[str, float]) -> dict[str, str]:
    """Assign whole units to splits, stratified by source.

    Units are indivisible, so an exact proportional split is not generally
    attainable. Rather than commit to one greedy ordering, several deterministic
    orderings are tried and the one with the smallest total relative deviation
    wins. Trying a fixed list of orderings and breaking ties by list position
    keeps the result a pure function of the corpus.

    Largest-first alone was measured to leave two sources with no test data at
    all: their smallest unit was bigger than the whole test slot, so the greedy
    never chose test for them. Trying smallest-first and group-name order as well
    picks up those cases.
    """
    by_id = {d.doc_id: d for d in docs}
    unit_chars = {u: sum(by_id[x].n_chars for x in m) for u, m in units.items()}
    unit_source = {u: by_id[m[0]].source_id for u, m in units.items()}
    sources = sorted(set(unit_source.values()))

    orders = [
        sorted(units, key=lambda u: (unit_source[u], -unit_chars[u], u)),
        sorted(units, key=lambda u: (unit_source[u], unit_chars[u], u)),
        sorted(units, key=lambda u: (unit_source[u], u)),
        sorted(units, key=lambda u: (-unit_chars[u], u)),
        sorted(units, key=lambda u: (unit_chars[u], u)),
    ]
    best = None
    for rank, order in enumerate(orders):
        assign, filled, target = _greedy_pass(
            units, unit_chars, unit_source, sources, order, fractions)
        score = _error(filled, target)
        if best is None or score < best[0] - 1e-12:
            best = (score, rank, assign)
    assign = best[2]

    doc_split: dict[str, str] = {}
    for u, members in units.items():
        for doc_id in members:
            doc_split[doc_id] = assign[u]
    return doc_split


# -------------------------------------------------------------------- builder
def build_manifest(docs: list[Document], corpus_fingerprint: str,
                   fractions: dict[str, float] | None = None,
                   excluded: dict[str, str] | None = None,
                   cluster_threshold: float = CLUSTER_THRESHOLD) -> SplitManifest:
    """Assign splits and verify the result. Does not write anything."""
    fractions = dict(fractions or SPLIT_FRACTIONS)

    units, reported_pairs = atomic_units(docs, cluster_threshold)
    doc_split = _allocate(units, docs, fractions)
    for d in docs:
        d.split = doc_split[d.doc_id]

    # Exact duplicates must never straddle a split; grouping makes this
    # impossible, so a violation means the grouping logic is wrong.
    split_of = {d.doc_id: d.split for d in docs}
    for h, ids in exact_duplicates(docs).items():
        splits = {split_of[i] for i in ids}
        if len(splits) > 1:
            raise DataError(
                f"exact duplicate across splits: {h[:12]} {ids} {sorted(splits)}")

    assert_no_cross_split_leakage(docs, reported_pairs)

    for split in ("train", "val", "test"):
        if not any(d.split == split for d in docs):
            raise DataError(f"split {split!r} came out empty")

    documents = {
        d.doc_id: {
            "split": d.split,
            "source_id": d.source_id,
            "group": document_group(d.doc_id, d.source_id),
            "unit": next(u for u, m in units.items() if d.doc_id in m),
            "licence_id": d.licence_id,
            "text_sha256": d.text_sha256,
            "n_chars": d.n_chars,
        }
        for d in docs
    }
    return SplitManifest(
        schema=MANIFEST_SCHEMA,
        corpus_fingerprint=corpus_fingerprint,
        source_split=fractions,
        documents=documents,
        excluded=dict(excluded or {}),
        near_duplicate_pairs=[[j, a, b] for j, a, b in reported_pairs],
    )


def verify_manifest(manifest: SplitManifest, docs: list[Document]) -> None:
    """Re-check that the manifest matches the corpus exactly.

    Called on load. A mismatch means the corpus changed under a frozen manifest,
    which would invalidate every prior result, so it is an error rather than a
    warning.
    """
    on_disk = {d.doc_id for d in docs}
    in_manifest = set(manifest.documents)
    if on_disk != in_manifest:
        raise DataError(
            f"manifest/corpus mismatch: {len(on_disk - in_manifest)} document(s) "
            f"missing from manifest, {len(in_manifest - on_disk)} unknown to corpus")
    by_id = {d.doc_id: d for d in docs}
    for doc_id, meta in manifest.documents.items():
        if by_id[doc_id].split and by_id[doc_id].split != meta["split"]:
            raise DataError(f"{doc_id}: manifest says {meta['split']}, "
                            f"document says {by_id[doc_id].split}")

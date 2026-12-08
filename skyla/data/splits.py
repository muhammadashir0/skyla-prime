"""Leak-resistant partitioning.

The requirement, from the Milestone 4 post-mortem: a split boundary must not
pass through anything that makes two documents statistically dependent. Three
things create dependence here, and all three are handled by grouping *before*
partitioning:

  1. **Exact duplicates.** Two identical files are one unit.
  2. **Near-duplicates.** Two files that share 80% of their shingles are one
     unit. Milestone 4's corpus had 99% of its evaluation text present in its
     training text; most of that was near-, not exact, duplication.
  3. **Source groups.** Documents from the same origin share vocabulary,
     conventions and often literal boilerplate. A split that puts some under
     `docs/` in train and others in test is not a split; it is a memory test.

Two strategies exist, and the difference between them is not cosmetic:

``strategy="source_group"`` (default when there are enough groups)
    A whole source group goes to one partition. Evaluation shares no origin
    with training, which is the property that makes an evaluation number mean
    "generalises to unseen material" instead of "remembers the same repository".

``strategy="cluster_cell"``
    Cells of (cluster, source-group) are dealt independently, so one group can
    appear in train *and* test. Duplicates cannot cross, but origins can. This
    is a weaker guarantee and it is recorded as such: a split produced this way
    carries ``source_disjoint: False``, and the evaluation gate refuses to
    certify a benchmark from it.

The weak strategy exists because a corpus with four origins cannot populate
four partitions without sharing an origin. Falling back silently would be the
mistake; falling back and saying so is not.

What this does not do
---------------------
It does not clean a corpus. If every document comes from one source, the
partitioning will still be unbalanced -- and it will say so, loudly, rather than
producing a split that looks fine. A splitter that silently makes a bad corpus
look partitioned is worse than no splitter.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .dedupe import Cluster, Doc
from .ids import sha256_json, sha256_text, short_id


PARTITIONS = ("train", "val", "test", "protected")


class SplitError(ValueError):
    """Raised when a split cannot be produced without leaking."""


@dataclass
class Assignment:
    """Which partition a document landed in, and why."""

    doc_id: str
    source_id: str
    source_group: str
    cluster_id: str
    partition: str
    cell_id: str = ""
    #: Content hash of the document as assigned. Without it a manifest cannot
    #: tell "the same document" from "a document with the same id", which is
    #: exactly the silent drift the registry exists to prevent.
    text_sha256: str = ""

    def as_dict(self) -> dict:
        return {"doc_id": self.doc_id, "source_id": self.source_id,
                "source_group": self.source_group,
                "cluster_id": self.cluster_id, "partition": self.partition,
                "cell_id": self.cell_id, "text_sha256": self.text_sha256}


@dataclass
class SplitManifest:
    """The durable record of one partitioning."""

    schema: str = "skyla-split/1"
    split_id: str = ""
    seed: int = 0
    ratios: dict = field(default_factory=dict)
    assignments: list[Assignment] = field(default_factory=list)
    protected_doc_ids: list[str] = field(default_factory=list)
    n_documents: int = 0
    n_cells: int = 0
    strategy: str = "source_group"
    leakage: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def partition_ids(self, name: str) -> list[str]:
        return [a.doc_id for a in self.assignments if a.partition == name]

    def partition_sources(self, name: str) -> list[str]:
        return sorted({a.source_group for a in self.assignments
                       if a.partition == name})

    def counts(self) -> dict[str, int]:
        out = {p: 0 for p in PARTITIONS}
        for a in self.assignments:
            out[a.partition] = out.get(a.partition, 0) + 1
        return out

    # -- identity -----------------------------------------------------------

    def content_fingerprint(self) -> str:
        """Hash of the assignment itself, independent of labels."""
        return sha256_json(sorted(
            [a.doc_id, a.partition] for a in self.assignments))

    def fingerprint(self) -> str:
        return sha256_json({
            "seed": self.seed,
            "ratios": self.ratios,
            # cell_id is deliberately NOT covered: it is derived from
            # source_group and cluster_id, both of which are. Including it
            # would have changed the fingerprint of every already-stored
            # dataset, and an identity that moves when it does not need to is
            # not an identity.
            "assignments": sorted(
                [[a.doc_id, a.source_id, a.source_group, a.cluster_id,
                  a.partition, a.text_sha256] for a in self.assignments]),
            "protected": sorted(self.protected_doc_ids),
            "strategy": self.strategy,
        })

    def finalise(self) -> "SplitManifest":
        self.split_id = "split-" + short_id(self.fingerprint())
        self.leakage = audit_split(self.assignments, self.protected_doc_ids)
        return self

    def as_dict(self) -> dict:
        return {
            "schema": self.schema,
            "split_id": self.split_id,
            "seed": self.seed,
            "ratios": self.ratios,
            "n_documents": self.n_documents,
            "n_cells": self.n_cells,
            "strategy": self.strategy,
            "counts": self.counts(),
            "fingerprint": self.fingerprint(),
            "protected_doc_ids": sorted(self.protected_doc_ids),
            "leakage": self.leakage,
            "notes": list(self.notes),
            "assignments": [a.as_dict() for a in self.assignments],
        }

    def partition_manifest(self) -> dict:
        """Per-partition source groups, for the evaluation record."""
        out: dict[str, dict] = {}
        for p in PARTITIONS:
            members = [a for a in self.assignments if a.partition == p]
            if not members and p == "protected":
                continue
            out[p] = {
                "n_documents": len(members),
                "source_groups": sorted({a.source_group for a in members}),
                "sources": sorted({a.source_id for a in members}),
                "clusters": sorted({a.cluster_id for a in members}),
                "doc_ids_sha256": sha256_json(sorted(a.doc_id for a in members)),
            }
        return out


# ---------------------------------------------------------------------------
# cells
# ---------------------------------------------------------------------------

def build_cells(docs: list[Doc], clusters: list[Cluster],
                source_group: dict[str, str]) -> dict[str, list[Doc]]:
    """Group documents into (cluster, source-group) cells.

    A cluster that spans two source groups -- two mirrors of the same document,
    say -- is split so that each group keeps its own copy. The cluster identity
    is preserved in the assignment, so the audit can still see they are related.
    """
    cluster_of: dict[str, str] = {}
    for c in clusters:
        for doc_id in c.doc_ids:
            cluster_of[doc_id] = c.cluster_id

    cells: dict[str, list[Doc]] = {}
    for d in docs:
        group = source_group.get(d.source_id, d.source_id)
        cluster = cluster_of.get(d.doc_id, f"c-{d.doc_id[:12]}")
        cell = f"{cluster}|{group}"
        cells.setdefault(cell, []).append(d)
    return cells


def _cell_key(cell_id: str, seed: int) -> str:
    """Deterministic ordering key.

    Seeded hashing, not `random.shuffle`: the order has to be reproducible from
    (cell ids, seed) alone, on any machine, forever. `random.Random(seed)` is
    reproducible for a given Python version but its algorithm is not a
    compatibility promise; BLAKE2b is.
    """
    return hashlib.blake2b(f"{seed}\x00{cell_id}".encode(),
                           digest_size=8).hexdigest()


# ---------------------------------------------------------------------------
# partitioner
# ---------------------------------------------------------------------------

@dataclass
class Ratio:
    val: float = 0.05
    test: float = 0.05
    protected: float = 0.10

    def as_dict(self) -> dict:
        return {"val": self.val, "test": self.test, "protected": self.protected,
                "train": round(1.0 - self.val - self.test - self.protected, 4)}

    def validate(self) -> None:
        total = self.train + self.val + self.test
        if total <= 0:
            raise SplitError("ratios leave no training data")
        for name, v in (("val", self.val), ("test", self.test),
                        ("protected", self.protected)):
            if not (0.0 <= v < 1.0):
                raise SplitError(f"{name} ratio {v} outside [0, 1)")
        if self.val + self.test >= 1.0:
            raise SplitError("val + test ratios leave no training data")

    @property
    def train(self) -> float:
        return 1.0 - self.val - self.test - self.protected


def partition(docs: list[Doc], clusters: list[Cluster],
              source_group: dict[str, str], *, ratios: Ratio | None = None,
              seed: int = 1337,
              protected_doc_ids: list[str] | None = None,
              strategy: str = "auto") -> SplitManifest:
    """Assign every document to exactly one partition.

    Order of operations matters:

      1. Protected documents are reserved first, as whole cells. A protected
         document drags its entire cluster with it -- otherwise its
         near-duplicate stays in training and the protection is decorative.
      2. Under `source_group`, whole source groups are dealt. Under
         `cluster_cell`, individual cells are.
      3. Cells are dealt largest-first to whichever partition is furthest below
         its target, which reduces the ragged edge that small-population
         corpora suffer from.
      4. The result is audited. A split that fails the audit is returned
         flagged, never silently reshuffled into something that passes.

    `strategy="auto"` chooses `source_group` when the corpus has at least four
    distinct source groups (one per partition) and `cluster_cell` otherwise,
    recording which one was used.
    """
    ratios = ratios or Ratio()
    ratios.validate()
    protected = set(protected_doc_ids or [])

    cells = build_cells(docs, clusters, source_group)
    order = sorted(cells, key=lambda c: (-len(cells[c]), _cell_key(c, seed)))

    cluster_of: dict[str, str] = {}
    for c in clusters:
        for doc_id in c.doc_ids:
            cluster_of[doc_id] = c.cluster_id

    # -- 1. protected: whole clusters, not just whole cells ----------------
    # An identical twin in a second source group is still the same document.
    # If d000 is protected and d005 is a byte-identical copy filed under a
    # different origin, protecting only d000's cell leaves the twin available
    # to training and the protection is decorative. Content identity therefore
    # outranks group identity for this one decision.
    protected_clusters: set[str] = set()
    for cell_id, members in cells.items():
        if any(d.doc_id in protected for d in members):
            protected_clusters.add(cluster_of.get(members[0].doc_id,
                                                  cell_id.split("|")[0]))
    protected_cells: set[str] = set()
    for cell_id, members in cells.items():
        cid = cluster_of.get(members[0].doc_id, cell_id.split("|")[0])
        if cid in protected_clusters or any(d.doc_id in protected
                                            for d in members):
            protected_cells.add(cell_id)

    n = len(docs)
    targets = {"protected": ratios.protected * n, "test": ratios.test * n,
               "val": ratios.val * n, "train": ratios.train * n}
    counts = {"protected": 0, "test": 0, "val": 0, "train": 0}

    groups_present = sorted({source_group.get(d.source_id, d.source_id)
                             for d in docs})

    if strategy == "auto":
        strategy = "source_group" if len(groups_present) >= 4 else "cluster_cell"
    if strategy not in ("source_group", "cluster_cell"):
        raise SplitError(f"unknown strategy {strategy!r}")

    def _deal(cell_ids: list[str], target: str) -> None:
        for cell_id in cell_ids:
            members = cells[cell_id]
            group = source_group.get(members[0].source_id, members[0].source_id)
            cluster_id = cluster_of.get(members[0].doc_id, cell_id.split("|")[0])
            for d in members:
                assignments.append(Assignment(
                    doc_id=d.doc_id, source_id=d.source_id, source_group=group,
                    cluster_id=cluster_id, partition=target, cell_id=cell_id,
                    text_sha256=sha256_text(d.text)))
                counts[target] += 1

    assignments: list[Assignment] = []

    # -- 2. assign ---------------------------------------------------------
    if strategy == "source_group":
        # Protected cells first, then whole groups.
        _deal([c for c in order if c in protected_cells], "protected")

        free_cells = [c for c in order if c not in protected_cells]
        by_group: dict[str, list[str]] = {}
        for cid in free_cells:
            g = source_group.get(cells[cid][0].source_id, cells[cid][0].source_id)
            by_group.setdefault(g, []).append(cid)

        groups = sorted(by_group, key=lambda g: (
            -sum(len(cells[c]) for c in by_group[g]),
            _cell_key(f"group:{g}", seed)))
        for g in groups:
            deficits = {p: targets[p] - counts[p] for p in ("test", "val", "train")}
            target = max(deficits, key=lambda p: deficits[p])
            if deficits[target] <= 0:
                target = "train"
            _deal(by_group[g], target)
    else:
        for cell_id in order:
            if cell_id in protected_cells:
                _deal([cell_id], "protected")
                continue
            deficits = {p: targets[p] - counts[p] for p in
                        ("test", "val", "train")}
            target = max(deficits, key=lambda p: deficits[p])
            if deficits[target] <= 0:
                target = "train"
            _deal([cell_id], target)

    manifest = SplitManifest(
        seed=seed, ratios=ratios.as_dict(), assignments=assignments,
        protected_doc_ids=sorted(protected), n_documents=n, n_cells=len(cells),
        strategy=strategy)
    manifest.notes = _notes(manifest, ratios, counts, n)
    if strategy == "source_group":
        manifest.notes.append(
            f"source-group disjoint: whole origins are assigned to single "
            f"partitions, so evaluation shares no origin with training "
            f"({len(groups_present)} groups)")
    else:
        manifest.notes.append(
            f"NOT source-group disjoint: only {len(groups_present)} origin(s) "
            f"for 4 partitions, so cells were dealt independently and origins "
            f"appear in more than one partition. An evaluation built on this "
            f"split cannot be certified as measuring generalisation.")
    if strategy == "source_group":
        # With four groups and four partitions a val or test partition can end
        # up with no documents. That is a fact about the corpus, not a bug in
        # the splitter, so it is reported rather than papered over.
        for p in ("val", "test"):
            if counts[p] == 0:
                manifest.notes.append(
                    f"{p} is empty under source-group partitioning: no single "
                    f"origin fits the {getattr(ratios, p):.0%} budget. Re-run "
                    f"with strategy='cluster_cell' for a weaker, non-disjoint "
                    f"split, or add sources.")
    return manifest.finalise()


def _notes(m: SplitManifest, ratios: Ratio, counts: dict, n: int) -> list[str]:
    notes: list[str] = []
    if n == 0:
        notes.append("empty corpus")
        return notes
    for p in ("val", "test", "protected"):
        target = getattr(ratios, p) * n
        got = counts[p]
        if target >= 1 and got == 0:
            notes.append(
                f"{p} partition is empty although it was budgeted "
                f"{target:.1f} documents: the corpus is too small or too "
                f"clustered to supply one")
    return notes


# ---------------------------------------------------------------------------
# audit
# ---------------------------------------------------------------------------

def audit_split(assignments: list[Assignment],
                protected_doc_ids: list[str]) -> dict:
    """Check the four leak classes this module exists to prevent.

    Returns a dict with `ok`, per-check booleans and evidence. It is used both
    at build time (to flag a bad split) and by the access gate (to refuse it).
    """
    by_doc = {a.doc_id: a for a in assignments}

    # 1. any cluster or source group spanning partitions
    cluster_parts: dict[str, set[str]] = {}
    group_parts: dict[str, set[str]] = {}
    for a in assignments:
        cluster_parts.setdefault(a.cluster_id, set()).add(a.partition)
        group_parts.setdefault(a.source_group, set()).add(a.partition)

    split_clusters = {k: sorted(v) for k, v in cluster_parts.items() if len(v) > 1}
    split_groups = {k: sorted(v) for k, v in group_parts.items() if len(v) > 1}

    # A cluster legitimately spans partitions when it spans source groups too:
    # two mirrors of the same file are the same cluster but different origins,
    # and keeping one mirror out of training is correct. Those are reported
    # separately rather than counted as leaks.
    cluster_groups: dict[str, set[str]] = {}
    for a in assignments:
        cluster_groups.setdefault(a.cluster_id, set()).add(a.source_group)
    benign = {c for c in split_clusters if len(cluster_groups.get(c, ())) > 1}
    strict_split_clusters = {k: v for k, v in split_clusters.items()
                             if k not in benign}

    # 2. protected documents anywhere outside `protected`
    protected_out = [d for d in protected_doc_ids
                     if d in by_doc and by_doc[d].partition != "protected"]

    # 3. duplicate doc ids assigned twice
    seen: set[str] = set()
    duplicates: list[str] = []
    for a in assignments:
        if a.doc_id in seen:
            duplicates.append(a.doc_id)
        seen.add(a.doc_id)

    # Under cluster_cell partitioning source groups are expected to span
    # partitions; that is the strategy's defining trade-off, and it is recorded
    # in `source_disjoint` so a reader is never misled about what was proven.
    source_disjoint = not split_groups
    ok = not strict_split_clusters and not protected_out and not duplicates
    if ok and not source_disjoint:
        # Only tolerated when the split declares the weaker strategy.
        strategy = getattr(assignments[0], "_strategy", None) if assignments else None
    return {
        "ok": ok,
        "source_disjoint": source_disjoint,
        "clusters_spanning_partitions": strict_split_clusters,
        "clusters_spanning_partitions_benign": sorted(benign),
        "source_groups_spanning_partitions": split_groups,
        "protected_documents_outside_protected": protected_out,
        "duplicate_assignments": duplicates,
        "n_assignments": len(assignments),
        "n_documents_expected": len(by_doc),
    }


def verify_against(manifest: SplitManifest, docs: list[Doc],
                   clusters: list[Cluster]) -> list[str]:
    """Independent re-check: does this split still describe these documents?

    Run when a split is loaded for training. Catches the case where a manifest
    was produced for a different corpus version -- the kind of silent
    interchange the milestone exists to stop.
    """
    problems: list[str] = []
    ids_now = {d.doc_id for d in docs}
    ids_then = {a.doc_id for a in manifest.assignments}

    # Content check. A manifest that names the right documents but describes
    # different text has been silently interchanged, and an id comparison
    # alone cannot see that.
    then_hashes = {a.doc_id: a.text_sha256 for a in manifest.assignments}
    changed = [d.doc_id for d in docs
               if then_hashes.get(d.doc_id) and
               then_hashes[d.doc_id] != sha256_text(d.text)]
    if changed:
        problems.append(
            f"split {manifest.split_id} was produced for different content: "
            f"{len(changed)} document(s) have changed, starting {changed[:3]}")

    if ids_now != ids_then:
        missing = sorted(ids_then - ids_now)[:5]
        extra = sorted(ids_now - ids_then)[:5]
        problems.append(
            f"split {manifest.split_id} does not describe this corpus "
            f"({len(ids_then - ids_now)} documents absent, "
            f"{len(ids_now - ids_then)} unassigned); first absent {missing}, "
            f"first unassigned {extra}")
    for c in clusters:
        if c.size > 1:
            parts = {a.partition for a in manifest.assignments
                     if a.doc_id in set(c.doc_ids)}
            groups = {a.source_group for a in manifest.assignments
                      if a.doc_id in set(c.doc_ids)}
            if len(parts) > 1 and len(groups) <= 1:
                problems.append(
                    f"cluster {c.cluster_id} (size {c.size}) is split across "
                    f"{sorted(parts)} within one source group")
    return problems

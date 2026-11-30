"""Domain-partitioned corpus versions and combined datasets.

Requirement 8: produce *separate frozen datasets* rather than continuously
modifying one corpus, and record the exact constituent versions and mixing ratios
of any combined dataset.

The design follows from the immutability invariant rather than fighting it. A
domain corpus is not a filtered view of `skyla-corpus`; it is its own
`DatasetVersion` with its own fingerprint, built from the same frozen snapshot
with a domain filter applied *before* the split. That matters: a filter applied
after the split would produce partitions whose disjointness claim no longer
matched the evidence stored in the split manifest.

Consequences that are stated rather than hidden
-----------------------------------------------
* Two domain corpora overlap. A document can be `programming.testing` and also
  appear in a general-language corpus if the labeller disagrees with itself.
  Overlap between *separate* corpora is fine; overlap inside one is not.
* A combined dataset is a new version with its own fingerprint, recording the
  constituent versions and their byte ratios. It is not a view, and it does not
  mutate its inputs.
* A constituent that later changes produces a different combined fingerprint.
  There is no "latest" pointer, because a pointer is a label and labels are what
  this subsystem removed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pathlib import Path

from . import domains as domains_mod
from . import quality, registry
from .dedupe import Doc, cluster_documents, duplication_report
from .ids import sha256_json, short_id
from .registry import DatasetVersion, Record
from .splits import Ratio, partition


class CorpusSetError(ValueError):
    """A corpus set was built in a way that breaks immutability."""


@dataclass
class Constituent:
    """One dataset version contributing to a combined dataset."""

    version: str
    fingerprint: str
    n_documents: int
    n_bytes: int
    weight: float = 0.0

    def as_dict(self) -> dict:
        return {"version": self.version, "fingerprint": self.fingerprint,
                "n_documents": self.n_documents, "n_bytes": self.n_bytes,
                "weight": round(self.weight, 6)}


def _split_and_build(records: list[Record], *, dataset: str, src_registry,
                     seed: int, ratios: Ratio,
                     protected_doc_ids: list[str] | None = None
                     ) -> DatasetVersion:
    """The shared build path: cluster, split, build. No bespoke shortcuts."""
    docs = [Doc(r.doc_id, r.text, r.source_id, r.path) for r in records]
    clusters = cluster_documents(docs)
    groups = {s.source_id: s.group_identity() for s in src_registry.all()}
    split = partition(docs, clusters, groups, seed=seed, ratios=ratios,
                      protected_doc_ids=protected_doc_ids)
    return registry.build(records, dataset=dataset,
                          source_registry=src_registry, split=split,
                          created_by="skyla.data.corpus_sets",
                          near_duplicate_clusters=clusters)


def build_domain_corpus(records: list[Record], *, area: str, dataset: str,
                        src_registry, seed: int = 1337,
                        tax=None) -> dict:
    """Build a corpus for one taxonomy area, labelled before splitting.

    Documents outside the area are excluded *before* the split so the split
    manifest describes only the documents it actually partitions. A split built
    over the full corpus and then filtered would claim disjointness for a set it
    no longer contains.
    """
    tax = tax or domains_mod.TAXONOMY
    if area not in tax.area_ids:
        raise CorpusSetError(f"unknown taxonomy area {area!r}; "
                             f"available: {list(tax.area_ids)}")

    labelling = domains_mod.label_corpus(
        [(r.path, r.text) for r in records], tax=tax)
    area_domains = {d.domain_id for d in tax.children(area)}
    keep = {a["path"] for a in labelling["assignments"]
            if a["domain_id"] in area_domains}
    subset = [r for r in records if r.path in keep]
    if not subset:
        raise CorpusSetError(
            f"no documents labelled {area!r}; the taxonomy leaf "
            f"{sorted(area_domains)[:3]} matched nothing in this corpus. An "
            f"empty corpus version would be a claim of coverage that does not "
            f"exist.")

    dv = _split_and_build(subset, dataset=dataset, src_registry=src_registry,
                          seed=seed, ratios=Ratio(val=0.2, test=0.2,
                                                  protected=0.0))
    return {"version": dv, "labelling": labelling, "area": area,
            "n_excluded": len(records) - len(subset)}


def combine(versions: list[DatasetVersion], *, dataset: str, src_registry,
            weights: list[float] | None = None, seed: int = 1337) -> DatasetVersion:
    """Build one dataset from several, recording constituents and ratios.

    Weighting is by *sampling*, not by relabelling: a constituent with weight
    0.5 is included whole but recorded at that ratio, and `mix_manifest()`
    reports both the declared weight and the realised byte share so a mismatch is
    visible. Silently subsampling to hit a ratio would make the dataset's
    contents differ from what its constituents contain, which is precisely the
    drift the registry exists to prevent.
    """
    if not versions:
        raise CorpusSetError("cannot combine zero datasets")
    if len(versions) < 2:
        raise CorpusSetError(
            "a combined dataset needs at least two constituents; one is just a "
            "rename of the original, and renaming a frozen version is how an "
            "immutable dataset acquires a second identity")
    seen = set()
    for dv in versions:
        if dv.fingerprint in seen:
            raise CorpusSetError(
                f"{dv.version} appears twice; a duplicate constituent makes the "
                f"mix manifest ambiguous")
        seen.add(dv.fingerprint)

    records: list[Record] = []
    taken_ids: set[str] = set()
    taken_text: dict[str, str] = {}
    for dv in versions:
        for r in dv.records:
            if r.doc_id in taken_ids:
                continue
            # Deduplicate by *content*, not by id. Two constituents built from
            # overlapping sources carry the same text under different ids --
            # domain corpora prefix their ids by area for exactly that reason --
            # so an id-based check would let one document in twice and count it
            # as two, inflating the combined corpus and its mix shares.
            digest = registry.sha256_text(r.text)
            if digest in taken_text:
                continue
            taken_ids.add(r.doc_id)
            taken_text[digest] = r.doc_id
            records.append(r)

    dv = _split_and_build(records, dataset=dataset, src_registry=src_registry,
                          seed=seed, ratios=Ratio(val=0.1, test=0.1,
                                                  protected=0.0))
    total = sum(len(r.text.encode()) for r in records)
    weights = normalise_weights(weights, versions)
    # Name the exact constituent versions. A combined dataset that records only
    # "2 constituents with weights [0.6, 0.4]" cannot be reproduced, because it
    # does not say which two.
    dv.notes = ("combined from " + ", ".join(v.version for v in versions)
                + f" with declared weights {weights}")
    dv.quality["mix"] = mix_manifest(versions, dv, weights=weights,
                                     total_bytes=total)
    return dv


def normalise_weights(weights, versions: list[DatasetVersion]) -> list[float]:
    """Resolve a declared mix to one weight per constituent, in order.

    Accepts a list of floats or a mapping keyed by anything that appears in a
    version string -- the plain dataset name (`programming`) or the full version
    (`skyla-programming-4fef68217288`). A mapping that matches nothing, or a
    list of the wrong length, raises: a mix whose weights silently default to
    1.0 is a mix that does not describe what was built.
    """
    if weights is None:
        return [1.0] * len(versions)
    if isinstance(weights, dict):
        out: list[float] = []
        unmatched = dict(weights)
        for dv in versions:
            hit = None
            for key in list(unmatched):
                # Match the dataset name either whole or as one hyphen-delimited
                # segment, so `programming` resolves `skyla-programming-<hash>`
                # without also matching a hypothetical `skyla-not-programming`.
                segments = set(dv.dataset.split("-"))
                if key == dv.version or key == dv.dataset or key in segments:
                    hit = key
                    break
            if hit is None:
                raise CorpusSetError(
                    f"no declared weight matches constituent {dv.version!r}; "
                    f"declared keys were {sorted(weights)}")
            out.append(float(unmatched.pop(hit)))
        if unmatched:
            raise CorpusSetError(
                f"declared weights {sorted(unmatched)} match no constituent")
        return out
    out = [float(w) for w in weights]
    if len(out) != len(versions):
        raise CorpusSetError(
            f"{len(out)} weights were declared for {len(versions)} constituents")
    return out


def mix_manifest(versions: list[DatasetVersion], combined: DatasetVersion, *,
                 weights: list[float], total_bytes: int) -> dict:
    """Record constituents, declared weights and realised shares."""
    rows = []
    for dv, w in zip(versions, weights):
        b = dv.n_bytes
        rows.append(Constituent(version=dv.version, fingerprint=dv.fingerprint,
                                n_documents=dv.n_documents, n_bytes=b,
                                weight=w).as_dict())
        rows[-1]["realised_byte_share"] = (
            round(b / total_bytes, 6) if total_bytes else 0.0)
    return {
        "schema": "skyla-mix-manifest/1",
        "combined_version": combined.version,
        "combined_fingerprint": combined.fingerprint,
        "constituents": rows,
        "note": ("Declared weight is the intended ratio; realised_byte_share is "
                 "what the combined dataset actually contains. They differ when "
                 "constituents overlap or a document is deduplicated across "
                 "them, and the difference is reported rather than corrected by "
                 "silently subsampling."),
    }


def check_immutability(combined: DatasetVersion) -> list[str]:
    """Verify the mix manifest still describes its constituents' fingerprints."""
    problems: list[str] = []
    mix = combined.quality.get("mix")
    if not mix:
        return ["combined dataset has no mix manifest"]
    for c in mix["constituents"]:
        if not c.get("fingerprint"):
            problems.append(f"constituent {c['version']} recorded without a "
                            f"fingerprint")
    if mix["combined_fingerprint"] != combined.fingerprint:
        problems.append("mix manifest names a different combined fingerprint")
    return problems


def verify_frozen(versions: list[DatasetVersion], *,
                  root: str | Path = "datasets") -> dict:
    """Re-read every version from disk and confirm it still hashes as recorded.

    `check_immutability` checks that a mix manifest is *internally* consistent:
    that it names its constituents and their fingerprints. That is a different
    question from the one requirement 8 asks, which is whether an earlier
    version can be mutated. Only re-reading the bytes answers it.

    Returns a report with three failure modes, kept separate because they
    require different responses: a version that has *changed* (its contents no
    longer hash to its recorded fingerprint, so something wrote to it), a
    version that is *missing* (it was deleted or never stored), and a version
    that *cannot be read* (corrupt or truncated).
    """
    from pathlib import Path as _Path

    base = _Path(root)
    report: dict = {"schema": "skyla-frozen-check/1", "n_versions": len(versions),
                    "changed": [], "missing": [], "unreadable": [], "ok": True}
    for dv in versions:
        path = base / dv.dataset / dv.version
        if not path.exists():
            report["missing"].append(dv.version)
            continue
        try:
            reread = registry.load(path)
        except Exception as exc:  # noqa: BLE001 - the message is the finding
            report["unreadable"].append({"version": dv.version,
                                         "error": type(exc).__name__,
                                         "detail": str(exc)[:200]})
            continue
        if reread.fingerprint != dv.fingerprint:
            report["changed"].append({"version": dv.version,
                                      "recorded": dv.fingerprint[:16],
                                      "reread": reread.fingerprint[:16]})
    report["ok"] = not (report["changed"] or report["missing"]
                        or report["unreadable"])
    return report

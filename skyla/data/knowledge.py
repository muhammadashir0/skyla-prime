"""Build the Milestone 7 knowledge corpora from acquired sources.

The pipeline from acquired bytes to a frozen dataset, with every stage able to
refuse:

    verify tarball hash
      → extract under policy          (acquisition.py)
      → verify licence from artefact  (acquired_sources.py)
      → secret scan every document    (secrets.py)
      → deduplicate within the source (dedupe.py)
      → label into the taxonomy       (domains.py)
      → build + store a frozen version (registry.py)

Documents come from four sources and land in five domain corpora:

    mathematics  Euclid (PD) + algorithms maths subset (MIT)
    science      biology textbook (CC BY) + algorithms physics subset (MIT)
    programming  algorithms, reclassified
    language     dialogue corpora, English
    multilingual dialogue corpora, non-English, per language

The `programming` corpus deliberately holds fewer documents than Milestone 6's.
Milestone 6's "programming" corpus was the SKYLA repository itself: 122
documents of this project's own source and tests. The milestone forbids
duplicating repository documentation to raise document counts, so that corpus is
left frozen where it is and the new one is built from a genuinely different
origin.

Documents are labelled *after* extraction and *before* splitting, so a document
cannot land in a partition because of a label computed after the split.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import (acquisition, acquired_sources, corpus_sets, dedupe, domains,
               ingest, registry, secrets)
from .splits import Ratio

#: Documents with fewer words than this carry too little context to be a useful
#: training document and are excluded with a count, not silently.
MIN_WORDS = 40


class KnowledgeError(RuntimeError):
    """An acquisition could not be turned into a governed corpus."""


@dataclass
class DomainCorpus:
    domain: str
    documents: list[acquisition.SourceDocument]
    excluded: dict[str, int]

    @property
    def n_documents(self) -> int:
        return len(self.documents)

    @property
    def n_bytes(self) -> int:
        return sum(d.byte_length for d in self.documents)

    def languages(self) -> dict[str, int]:
        return dict(sorted(Counter(d.language for d in self.documents).items()))


def acquire_all(vendor: str | Path = "vendor/sources") -> list[acquisition.AcquisitionResult]:
    """Acquire every source, verifying hash and licence before extraction."""
    base = Path(vendor)
    results: list[acquisition.AcquisitionResult] = []

    for spec in acquired_sources.SOURCES:
        archive = base / spec.archive
        if not archive.exists():
            raise KnowledgeError(
                f"{archive} is missing. Acquisition requires the pinned "
                f"artefact; it is not rebuilt from the network implicitly.")
        acquisition.verify_archive(archive, spec.tarball_sha256)
        check = acquired_sources.verify_licence_file(archive, spec)
        if not check["ok"]:
            raise KnowledgeError(
                f"{spec.source_id}: the artefact's licence file does not "
                f"contain {check.get('missing')}; refusing to treat it as "
                f"{spec.licence_id}")

        if spec.source_id == "src7-euclid-heath":
            r = acquisition.extract_archive(
                archive, acquisition.euclid_policy(),
                source_id=spec.source_id, licence_id=spec.licence_id,
                domain="mathematics")
        elif spec.source_id == "src7-biology-textbook":
            r = acquisition.extract_archive(
                archive, acquisition.biology_policy(),
                source_id=spec.source_id, licence_id=spec.licence_id,
                domain="science")
        elif spec.source_id == "src7-algorithms-python":
            r = acquisition.extract_archive(
                archive, acquisition.algorithm_policy(),
                source_id=spec.source_id, licence_id=spec.licence_id,
                domain="programming")
        elif spec.source_id == "src7-dialogue-corpus":
            r = acquisition.extract_dialogue(
                archive,
                acquisition.dialogue_policy(_all_dialogue_languages(archive)),
                source_id=spec.source_id, licence_id=spec.licence_id)
        else:
            raise KnowledgeError(f"no extraction rule for {spec.source_id}")

        r.repo, r.commit, r.url = spec.repo, spec.commit, spec.url
        results.append(r)
    return results


def _all_dialogue_languages(archive: Path) -> tuple[str, ...]:
    """Read the language set from the archive rather than naming it here."""
    import tarfile

    found: set[str] = set()
    with tarfile.open(archive, "r:gz") as tf:
        for m in tf.getmembers():
            parts = m.name.split("/")
            if "data" in parts:
                i = parts.index("data")
                if i + 2 < len(parts) and m.isfile():
                    found.add(parts[i + 1])
    return tuple(sorted(found))


def reclassify_programming(result: acquisition.AcquisitionResult,
                           *, maths: bool) -> list[acquisition.SourceDocument]:
    """Split the algorithms source into its mathematical and physical halves.

    The `maths/` tree is mathematical content that happens to be written in
    Python; the `physics/` tree is physics content. Filing both under
    `programming` would overstate programming coverage and understate
    mathematics and science, which are the domains this milestone exists to
    populate.
    """
    out = []
    for d in result.documents:
        is_maths = d.path.startswith("maths/")
        if is_maths != maths:
            continue
        out.append(acquisition.SourceDocument(
            doc_id=d.doc_id, path=d.path, text=d.text,
            text_sha256=d.text_sha256, byte_length=d.byte_length,
            source_id=d.source_id, licence_id=d.licence_id,
            domain="mathematics" if maths else "science",
            language=d.language))
    return out


def domain_corpora(results: list[acquisition.AcquisitionResult]) -> dict[str, DomainCorpus]:
    """Group acquired documents into the corpora this milestone builds."""
    by_source = {r.source_id: r for r in results}
    euclid = by_source["src7-euclid-heath"]
    bio = by_source["src7-biology-textbook"]
    algo = by_source["src7-algorithms-python"]
    dialogue = by_source["src7-dialogue-corpus"]

    # No `programming` corpus here, deliberately. The only new source with
    # programming content is TheAlgorithms, and both of the trees this
    # milestone takes from it (maths/, physics/) are better classified as
    # mathematics and science. Filing the same bytes under `programming` as
    # well would put identical documents in two constituents of the combined
    # dataset -- which requirement 7 asks to be verified absent, and which
    # would inflate programming coverage by double-counting. Milestone 6's
    # programming corpus stays frozen and unchanged; this milestone adds no new
    # programming material, and says so instead of padding a count.
    groups: dict[str, list[acquisition.SourceDocument]] = {
        "mathematics": list(euclid.documents) + reclassify_programming(algo, maths=True),
        "science": list(bio.documents) + reclassify_programming(algo, maths=False),
        "language": [d for d in dialogue.documents if d.language == "english"],
        "multilingual": [d for d in dialogue.documents if d.language != "english"],
    }

    out: dict[str, DomainCorpus] = {}
    for domain, docs in groups.items():
        kept: list[acquisition.SourceDocument] = []
        excluded: dict[str, int] = {}
        seen: set[str] = set()
        for d in docs:
            why = _reject_reason(d)
            if why:
                excluded[why] = excluded.get(why, 0) + 1
                continue
            if d.text_sha256 in seen:
                excluded["exact_duplicate"] = excluded.get("exact_duplicate", 0) + 1
                continue
            seen.add(d.text_sha256)
            kept.append(d)
        out[domain] = DomainCorpus(domain=domain, documents=kept, excluded=excluded)
    return out


def _reject_reason(d: acquisition.SourceDocument) -> str:
    """Why this document must not enter a corpus, or "" if it may.

    The secret scan runs here, before anything is stored. A document with a
    BLOCK finding can never be admitted; a REVIEW finding is carried forward to
    the quarantine registry and excluded from training by `selection.py`.
    """
    scan = secrets.scan(d.text, path=d.path)
    if scan.blocked:
        return "blocking_secret"
    if d.n_words < MIN_WORDS:
        return "too_short"
    if not d.text.strip():
        return "empty"
    return ""


def build_domain_versions(corpora: dict[str, DomainCorpus], *,
                          root: str | Path = "datasets",
                          seed: int = 1337) -> dict[str, dict]:
    """Turn each non-empty corpus into a stored, frozen dataset version.

    Labels come from `overrides_for()`, not from the keyword labeller: every one
    of these documents has an editorial home, and a heuristic applied to
    acquired textbooks classified two thirds of them wrongly. The taxonomy
    version is recorded on each dataset so a consumer can tell which leaf set
    the labels belong to.
    """
    src_reg = acquired_sources.registry()
    stored: dict[str, dict] = {}
    for domain, corpus in sorted(corpora.items()):
        if corpus.n_documents < 2:
            stored[domain] = {"skipped": "fewer than two documents"}
            continue
        records = [
            registry.Record(
                doc_id=d.doc_id, source_id=d.source_id, path=d.path,
                text=d.text, licence_id=d.licence_id,
                byte_length=d.byte_length)
            for d in corpus.documents
        ]
        overrides = overrides_for(corpus)
        dv = corpus_sets._split_and_build(
            records, dataset=f"skyla-{domain}-v7", src_registry=src_reg,
            seed=seed, ratios=Ratio(val=0.15, test=0.15, protected=0.0))
        dv.quality["labelling"] = {
            "taxonomy_version": domains.TAXONOMY_V2.version,
            "taxonomy_id": domains.TAXONOMY_V2.taxonomy_id(),
            "by_leaf": _count(overrides.values()),
            "basis": ("explicit editorial override per document; the keyword "
                      "labeller was not used because it misclassifies "
                      "acquired textbooks"),
        }
        path = Path(root) / dv.dataset / dv.version
        if not path.exists():
            registry.store(dv, root=root)
        reread = registry.load(path)
        if reread.fingerprint != dv.fingerprint:
            raise KnowledgeError(
                f"{dv.version} did not survive a store/load round-trip")
        stored[domain] = {
            "version": dv.version, "fingerprint": dv.fingerprint,
            "n_documents": dv.n_documents, "n_bytes": dv.n_bytes,
            "split_id": dv.split.split_id, "counts": dv.split.counts(),
            "languages": corpus.languages(),
            "excluded": dict(sorted(corpus.excluded.items())),
            "sources": sorted({d.source_id for d in corpus.documents}),
            "quality": dv.quality.get("composite", {}),
            "by_leaf": dv.quality["labelling"]["by_leaf"],
            "taxonomy_id": dv.quality["labelling"]["taxonomy_id"],
        }
    return stored


def combine_all(stored: dict[str, dict], *, root: str | Path = "datasets",
                seed: int = 1337) -> dict:
    """Combine the domain versions into one dataset with a recorded mix."""
    src_reg = acquired_sources.registry()
    versions = []
    for info in stored.values():
        if "version" not in info:
            continue
        versions.append(registry.load(
            Path(root) / f"skyla-{_domain_of(info['version'])}-v7" / info["version"]))
    if len(versions) < 2:
        raise KnowledgeError("fewer than two domain corpora to combine")

    weights = {v.dataset.replace("skyla-", "").replace("-v7", ""): 1.0 / len(versions)
               for v in versions}
    combined = corpus_sets.combine(
        versions, dataset="skyla-knowledge-v7", weights=weights,
        src_registry=src_reg, seed=seed)
    path = Path(root) / combined.dataset / combined.version
    if not path.exists():
        registry.store(combined, root=root)
    return {
        "version": combined.version, "fingerprint": combined.fingerprint,
        "n_documents": combined.n_documents, "n_bytes": combined.n_bytes,
        "constituents": combined.quality["mix"]["constituents"],
        "mix": combined.quality["mix"],
    }


def _domain_of(version: str) -> str:
    """Recover the domain from a `skyla-<domain>-v7-<hash>` version string."""
    return version[len("skyla-"):].rsplit("-v7-", 1)[0]


def cross_domain_duplicates(corpora: dict[str, DomainCorpus]) -> dict:
    """Confirm no document appears in more than one domain corpus.

    Requirement 7 asks this to be verified, and it is worth verifying rather
    than assuming: the natural failure is a source that legitimately belongs to
    two domains (Euclid is mathematics *and* classical prose; the algorithms
    repository is code *and* physics) being copied into both. Copying is the
    wrong resolution -- it double-counts coverage and puts identical bytes into
    two constituents of the combined dataset.

    Compares by content hash, not document id, because a copy would carry a
    different id.
    """
    seen: dict[str, str] = {}
    collisions: list[dict] = []
    for domain, corpus in sorted(corpora.items()):
        for d in corpus.documents:
            if d.text_sha256 in seen:
                collisions.append({
                    "sha256": d.text_sha256,
                    "path": d.path,
                    "domains": [seen[d.text_sha256], domain],
                })
            else:
                seen[d.text_sha256] = domain
    return {
        "ok": not collisions,
        "n_documents_total": sum(c.n_documents for c in corpora.values()),
        "n_unique_texts": len(seen),
        "collisions": collisions,
        "note": ("Documents are compared by content hash across domain "
                 "corpora. A collision means one document was assigned to two "
                 "domains, which double-counts coverage."),
    }


def combined_duplicates(version) -> dict:
    """Near-duplicate clustering over the combined dataset."""
    docs = [dedupe.Doc(r.doc_id, r.text, r.source_id, r.path)
            for r in version.records]
    clusters = dedupe.cluster_documents(docs)
    return dedupe.duplication_report(docs, clusters)


# ---------------------------------------------------------------------------
# domain labelling for acquired sources
# ---------------------------------------------------------------------------

#: Leaf assignment per source, applied as taxonomy *overrides*.
#:
#: The keyword labeller in `domains.py` is tuned for a repository: it reads
#: structure and vocabulary, and on the acquired material it fails badly -- it
#: labelled 65 of 69 biology chapters `programming`, because a `.md` file inside
#: a `docs/` tree looks exactly like documentation to a path heuristic. The
#: taxonomy has an override tier for precisely this case, and the honest thing
#: is to use it and say so, rather than to report a heuristic's output as if it
#: were an assessment.
#:
#: These mappings are declared per source because the *source* is what was
#: adjudicated: Euclid's propositions are geometry, a biology textbook's chapters
#: are biology, and a physics module is physics, by editorial fact rather than by
#: word frequency.
SOURCE_LEAF: dict[str, str] = {
    "src7-euclid-heath": "mathematics.geometry",
    "src7-biology-textbook": "science.biology",
    "src7-dialogue-corpus": "language.dialogue",
}


def leaf_for(doc: acquisition.SourceDocument) -> str:
    """The taxonomy leaf a document belongs to.

    Three rules, in order: a source-level editorial assignment; for the
    algorithms repository, the tree the file sits in; and otherwise the
    labeller's own guess, which is recorded as low confidence rather than
    silently corrected.
    """
    if doc.source_id == "src7-algorithms-python":
        stem = doc.path.rsplit("/", 1)[-1][:-3]
        if doc.path.startswith("maths/"):
            return _ALGO_MATHS.get(stem, "mathematics.reasoning")
        return _ALGO_PHYSICS.get(stem, "science.physics")
    if doc.source_id == "src7-dialogue-corpus" and doc.language != "english":
        return f"multilingual.{doc.language}"
    return SOURCE_LEAF.get(doc.source_id, "language.general")


#: Editorial mapping of the algorithms trees onto the taxonomy's leaves.
#: Only files whose subject is unambiguous by name are listed; anything else
#: falls back to a general leaf for its area rather than claiming precision the
#: filename does not support.
_ALGO_MATHS: dict[str, str] = {
    "area": "mathematics.geometry", "volume": "mathematics.geometry",
    "arc_length": "mathematics.geometry", "pythagoras": "mathematics.geometry",
    "line_length": "mathematics.geometry", "euclidean_distance": "mathematics.geometry",
    "shoelace_area": "mathematics.geometry", "check_polygon": "mathematics.geometry",
    "points_are_collinear_3d": "mathematics.geometry",
    "manhattan_distance": "mathematics.geometry",
    "minkowski_distance": "mathematics.geometry",
    "chebyshev_distance": "mathematics.geometry",
    "area_under_curve": "mathematics.statistics",
    "trapezoidal_rule": "mathematics.statistics",
    "simpson_rule": "mathematics.statistics",
    "mean": "mathematics.statistics", "average_mean": "mathematics.statistics",
    "average_median": "mathematics.statistics", "average_mode": "mathematics.statistics",
    "standard_deviation": "mathematics.statistics",
    "interquartile_range": "mathematics.statistics",
    "spearman_rank_correlation_coefficient": "mathematics.statistics",
    "binomial_distribution": "mathematics.probability",
    "monte_carlo": "mathematics.probability", "monte_carlo_dice": "mathematics.probability",
    "joint_probability_distribution": "mathematics.probability",
    "pi_monte_carlo_estimation": "mathematics.probability",
    "gaussian": "mathematics.probability",
    "quadratic_equations_complex_numbers": "mathematics.algebra",
    "simultaneous_linear_equation_solver": "mathematics.algebra",
    "polynomial_evaluation": "mathematics.algebra",
    "binomial_expansion": "mathematics.algebra",
    "polynomials": "mathematics.algebra",
    "greatest_common_divisor": "mathematics.arithmetic",
    "least_common_multiple": "mathematics.arithmetic",
    "prime_check": "mathematics.arithmetic", "prime_numbers": "mathematics.arithmetic",
    "prime_factors": "mathematics.arithmetic",
    "prime_sieve_eratosthenes": "mathematics.arithmetic",
    "sieve_of_eratosthenes": "mathematics.arithmetic",
    "factorial": "mathematics.arithmetic", "fibonacci": "mathematics.arithmetic",
    "eulers_totient": "mathematics.arithmetic",
    "chinese_remainder_theorem": "mathematics.arithmetic",
    "extended_euclidean_algorithm": "mathematics.arithmetic",
    "sum_of_digits": "mathematics.arithmetic",
    "collatz_sequence": "mathematics.arithmetic",
    "binary_exponentiation": "mathematics.arithmetic",
    "karatsuba": "mathematics.arithmetic",
    "gcd_of_n_numbers": "mathematics.arithmetic",
    "modular_exponential": "mathematics.arithmetic",
}

_ALGO_PHYSICS: dict[str, str] = {
    "archimedes_principle_of_buoyant_force": "science.physics",
    "boyles_law": "science.physics", "ideal_gas_law": "science.physics",
    "first_law_of_thermodynamics": "science.physics",
    "newtons_second_law_of_motion": "science.physics",
    "newtons_law_of_gravitation": "science.physics",
    "kinetic_energy": "science.physics", "potential_energy": "science.physics",
    "coulombs_law": "science.physics",
    "faraday_lenz_law": "science.physics", "magnetic_flux": "science.physics",
    "maxwells_equations": "science.physics", "malus_law": "science.physics",
    "snells_law": "science.physics", "lens_formulae": "science.physics",
    "mirror_formulae": "science.physics", "bragg_angle": "science.physics",
    "doppler_frequency": "science.physics", "escape_velocity": "science.physics",
    "period_of_pendulum": "science.physics", "hookes_law": "science.physics",
    "photoelectric_effect": "science.physics",
    "mass_energy_equivalence": "science.physics",
    "relativistic_kinetic_energy": "science.physics",
    "rms_speed_of_molecule": "science.physics",
    "speed_of_sound": "science.physics", "terminal_velocity": "science.physics",
    "reynolds_number": "science.physics", "shear_stress": "science.physics",
    "casimir_effect": "science.physics",
    "hubble_parameter": "science.physics",
    "centripetal_force": "science.physics",
    "center_of_mass": "science.physics",
    "in_static_equilibrium": "science.physics",
    "grahams_law": "science.chemistry",
}


def overrides_for(corpus: DomainCorpus) -> dict[str, str]:
    """The `{doc_id: leaf}` override map for one corpus."""
    out: dict[str, str] = {}
    for d in corpus.documents:
        leaf = leaf_for(d)
        if leaf not in {d.domain_id for d in domains.TAXONOMY_V2.leaves}:
            raise KnowledgeError(
                f"{d.path}: mapped to unknown taxonomy leaf {leaf!r}")
        out[d.doc_id] = leaf
    return out


def _count(values) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items()))


def coverage_summary(stored: dict[str, dict]) -> dict:
    """Authoritative coverage, aggregated from the labels each version recorded.

    `reporting.build()` also emits a by-area breakdown, but it re-runs the
    keyword labeller over whatever text it is given. On the acquired corpora
    that labeller is wrong by a wide margin -- it called 65 of 69 biology
    chapters `programming`, and it files Euclid under `instruction_following`
    because propositions read like worked instructions. Its numbers appear in
    the report next to these, labelled as heuristic, so the two can be compared
    rather than confused.

    The numbers here come from `quality.labelling.by_leaf`, which is what the
    dataset actually recorded at build time. That is the label set any consumer
    reading the manifest will see.
    """
    by_leaf: dict[str, int] = {}
    by_area: dict[str, int] = {}
    by_language: dict[str, int] = {}
    per_corpus: dict[str, dict] = {}

    for domain, info in sorted(stored.items()):
        if "version" not in info:
            continue
        leaves = info.get("by_leaf", {})
        for leaf, n in leaves.items():
            by_leaf[leaf] = by_leaf.get(leaf, 0) + n
            area = leaf.split(".", 1)[0]
            by_area[area] = by_area.get(area, 0) + n
        for lang, n in info.get("languages", {}).items():
            by_language[lang] = by_language.get(lang, 0) + n
        per_corpus[domain] = {
            "version": info["version"],
            "documents": info["n_documents"],
            "bytes": info["n_bytes"],
            "leaves": len(leaves),
            "sources": info.get("sources", []),
        }

    areas = list(domains.TAXONOMY_V2.area_ids)
    total = sum(by_leaf.values()) or 1
    return {
        "schema": "skyla-coverage-v2/1",
        "taxonomy_version": domains.TAXONOMY_V2.version,
        "taxonomy_id": domains.TAXONOMY_V2.taxonomy_id(),
        "total_documents": sum(by_leaf.values()),
        "by_area": {a: by_area.get(a, 0) for a in areas},
        "area_share": {a: round(by_area.get(a, 0) / total, 4) for a in areas},
        "populated_areas": [a for a in areas if by_area.get(a, 0) > 0],
        "empty_areas": [a for a in areas if by_area.get(a, 0) == 0],
        "by_leaf": dict(sorted(by_leaf.items())),
        "empty_leaves": sorted(
            d.domain_id for d in domains.TAXONOMY_V2.leaves
            if d.domain_id not in by_leaf),
        "by_language": dict(sorted(by_language.items())),
        "language_count": len(by_language),
        "per_corpus": per_corpus,
        "note": ("Counts come from each dataset's recorded labels, not from "
                 "re-labelling at report time. An empty leaf is reported as "
                 "empty; there is no coverage score, because a single number "
                 "over seven heterogeneous areas invites exactly the comparison "
                 "this milestone forbids."),
    }

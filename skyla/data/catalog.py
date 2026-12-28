"""The v2 source catalog: candidates with adjudicated licensing.

Requirement 4 is stricter than Milestone 5's acquisition plan in four specific
ways, and each one changes the data model:

1. **License version** must be recorded, not just an identifier. "CC BY 4.0" and
   "CC BY 3.0" are different instruments.
2. **Jurisdiction or special conditions** must be recorded. Public domain is a
   jurisdictional fact, not a property of a work.
3. **Bundled third-party material** must be checked. An MIT repository licence
   covers the repository's own code; it does not automatically cover files the
   repository vendored in. This is the failure mode the milestone names
   explicitly, so the model has a field for it rather than a note.
4. **Cost** must be recorded and gated. "No paid datasets without authorisation"
   is a rule about a number, so the number is a field.

The four assumptions the milestone forbids are encoded as audit checks, not as
prose:

    publicly downloadable        != legally usable
    website terms                != permission to train
    repository MIT licence       != licence for bundled files
    dataset marketing description!= proof of licence

`audit()` fails a candidate that relies on any of them. A candidate that says
"MIT" while carrying vendored third-party files fails; a candidate whose licence
was read off a marketing page fails the confidence threshold.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import licenses


class CatalogError(ValueError):
    """A catalog entry is internally inconsistent or legally unsupported."""


#: How the licence position was established, strongest first. The audit refuses
#: anything below `licence_file` for commercial use, because the two weakest
#: sources are exactly the ones the milestone forbids relying on.
EVIDENCE_KINDS = (
    "licence_file",        # LICENSE/COPYING in the source, read directly
    "explicit_statement",  # the publisher states the licence on a licence page
    "specification",       # a standards body's formal IPR statement
    "terms_page",          # website terms of use -- NOT training permission
    "marketing_copy",      # a dataset's own description -- NOT proof
    "unknown",
)

COMMERCIAL_SAFE_EVIDENCE = frozenset({"licence_file", "explicit_statement",
                                     "specification"})

ACCESS_MODES = ("direct_download", "manual_download", "api", "generated",
                "not_downloaded")


@dataclass
class SourceCandidate:
    """One candidate source with its adjudicated position."""

    candidate_id: str
    name: str
    category: str
    origin: str
    licence_id: str
    licence_version: str
    licence_evidence: str
    jurisdiction: str
    attribution: str
    modification: str
    training_permitted: bool
    commercial_permitted: bool
    redistribution: str
    collection_date: str = "not collected"
    provenance_hash: str = ""
    cost_usd: float = 0.0
    access_mode: str = "not_downloaded"
    authorized: bool = False
    status: str = "proposed"
    bundled_third_party: bool = False
    bundled_check: str = ""
    volume_estimate: str = "unknown"
    restrictions: list[str] = field(default_factory=list)
    notes: str = ""
    language: str = "en"
    domain_areas: list[str] = field(default_factory=list)

    # -- audit --------------------------------------------------------------

    def problems(self) -> list[str]:
        """Every reason this candidate cannot be approved as written."""
        out: list[str] = []
        lic = licenses.LICENCES.get(self.licence_id)

        if self.licence_id == "UNKNOWN":
            out.append("licence is UNKNOWN; absence of a licence is absence of "
                       "permission, not a default to permissive")
        if lic is None:
            out.append(f"licence {self.licence_id!r} is not registered; an "
                       f"unregistered licence grants nothing")
        if not self.licence_version:
            out.append("no licence version recorded; an identifier alone does "
                       "not identify an instrument")
        if self.licence_evidence not in EVIDENCE_KINDS:
            out.append(f"unknown licence evidence kind {self.licence_evidence!r}")
        if self.licence_evidence in ("terms_page", "marketing_copy", "unknown"):
            out.append(f"licence rest on {self.licence_evidence!r}, which does "
                       f"not establish training permission")
        if not self.jurisdiction:
            out.append("no jurisdiction recorded; public domain and fair use "
                       "are jurisdictional facts")

        if lic is not None:
            if self.training_permitted and not lic.rights.training_use:
                out.append(f"claims training permission but {lic.id} does not "
                           f"grant it")
            if not self.training_permitted and lic.rights.training_use:
                out.append(f"{lic.id} does grant training use; the restriction "
                           f"recorded here is not from the licence")
            if self.commercial_permitted and not lic.rights.commercial_use:
                out.append(f"claims commercial permission but {lic.id} does not "
                           f"grant it")
            if (self.commercial_permitted and
                    self.licence_evidence not in COMMERCIAL_SAFE_EVIDENCE):
                out.append(
                    f"commercial use relies on {self.licence_evidence!r}; "
                    f"commercial clearance requires one of "
                    f"{sorted(COMMERCIAL_SAFE_EVIDENCE)}")

        if self.bundled_third_party and not self.bundled_check:
            out.append("records bundled third-party material but no check of "
                       "its terms; a repository licence does not cover files it "
                       "vendored in")
        if self.cost_usd > 0 and not self.authorized:
            out.append(f"costs ${self.cost_usd:.2f} and is not authorised; no "
                       f"paid acquisition without explicit authorisation")
        if self.access_mode not in ACCESS_MODES:
            out.append(f"unknown access mode {self.access_mode!r}")
        if self.status == "collected" and not self.provenance_hash:
            out.append("collected without a provenance hash")
        if self.status == "authorised" and not self.authorized:
            out.append("status is authorised but the authorisation flag is unset")
        if self.domain_areas:
            from .domains import TAXONOMY
            for a in self.domain_areas:
                if a not in TAXONOMY.area_ids:
                    out.append(f"unknown domain area {a!r}")
        return out

    @property
    def approvable(self) -> bool:
        return not self.problems()

    def as_dict(self) -> dict:
        return {
            "candidate_id": self.candidate_id, "name": self.name,
            "category": self.category, "origin": self.origin,
            "licence_id": self.licence_id,
            "licence_version": self.licence_version,
            "licence_evidence": self.licence_evidence,
            "jurisdiction": self.jurisdiction,
            "attribution": self.attribution, "modification": self.modification,
            "training_permitted": self.training_permitted,
            "commercial_permitted": self.commercial_permitted,
            "redistribution": self.redistribution,
            "collection_date": self.collection_date,
            "provenance_hash": self.provenance_hash,
            "cost_usd": self.cost_usd, "access_mode": self.access_mode,
            "authorized": self.authorized, "status": self.status,
            "bundled_third_party": self.bundled_third_party,
            "bundled_check": self.bundled_check,
            "volume_estimate": self.volume_estimate,
            "restrictions": list(self.restrictions),
            "notes": self.notes, "language": self.language,
            "domain_areas": list(self.domain_areas),
            "approvable": self.approvable,
            "problems": self.problems(),
        }


CATEGORIES = (
    "public_domain_literature",
    "cc0_dataset",
    "educational_material",
    "scientific_publication",
    "technical_documentation",
    "software_repository",
    "synthetic_original",
    "proprietary_original",
)


# ---------------------------------------------------------------------------
# the catalog
# ---------------------------------------------------------------------------

def _candidates() -> list[SourceCandidate]:
    """The v2 candidate set.

    Sizing is deliberate. A catalog of fifty candidates reads as coverage and
    functions as a wish list; this one lists sources whose licence position can
    actually be established from a primary document, and it *excludes* the ones
    whose position is unresolved. A rejected candidate is more informative than
    an optimistic one, so four are included specifically because they fail.
    """
    return [
        # -- public domain literature --------------------------------------
        SourceCandidate(
            candidate_id="src2-pd-gutenberg",
            name="Project Gutenberg (US public domain subset)",
            category="public_domain_literature",
            origin="https://www.gutenberg.org/",
            licence_id="PD-US", licence_version="US public domain as of 2026",
            licence_evidence="explicit_statement",
            jurisdiction="United States",
            attribution="not legally required in the US; customary and cheap",
            modification="permitted",
            training_permitted=True, commercial_permitted=True,
            redistribution="permitted for US public domain works",
            access_mode="direct_download", authorized=False, cost_usd=0.0,
            bundled_third_party=True,
            bundled_check=("per-file: the Project Gutenberg header and licence "
                           "are themselves licensed and must be stripped; some "
                           "titles carry a separate translator copyright"),
            volume_estimate="~60 MB for a curated 500-title subset",
            language="en", domain_areas=["language", "general_knowledge"],
            restrictions=[
                "public domain status is US-specific; not valid in every jurisdiction",
                "translations may carry a separate, live copyright",
                "the PG trademark and boilerplate must not be redistributed",
            ],
            notes=("PD-US carries 0.90 confidence in the registry, not 1.0. "
                   "This is the single highest-value candidate: unambiguous "
                   "long-form prose, no cost, and a licence position that can "
                   "be stated.")),

        # -- CC0 dataset ----------------------------------------------------
        SourceCandidate(
            candidate_id="src2-cc0-wikipedia-dump",
            name="Wikipedia text dump (CC BY-SA, not CC0 — see audit)",
            category="cc0_dataset",
            origin="https://dumps.wikimedia.org/",
            licence_id="CC-BY-SA-4.0", licence_version="4.0",
            licence_evidence="explicit_statement",
            jurisdiction="United States (Wikimedia Foundation)",
            attribution="required; share-alike on derived text",
            modification="permitted under share-alike",
            training_permitted=True, commercial_permitted=False,
            redistribution="permitted under share-alike",
            access_mode="direct_download", authorized=False, cost_usd=0.0,
            bundled_third_party=True,
            bundled_check=("per-article: images and quoted material carry their "
                           "own licences and are not covered by the text licence"),
            volume_estimate=">20 GB for English; needs selective extraction",
            language="en", domain_areas=["general_knowledge", "language",
                                         "science", "mathematics"],
            restrictions=[
                "share-alike over trained weights is legally unsettled",
                "enormous; the environment cannot hold a full dump",
                "citation and neutrality conventions produce a distinctive style",
            ],
            notes=("Listed under the CC0 category because the milestone asks for "
                   "that category to be examined, and the honest finding is that "
                   "the obvious candidate is *not* CC0. Recorded as CC BY-SA so "
                   "the audit refuses commercial use.")),

        # -- educational material -------------------------------------------
        SourceCandidate(
            candidate_id="src2-edu-openstax",
            name="OpenStax textbooks (selected titles)",
            category="educational_material",
            origin="https://openstax.org/",
            licence_id="CC-BY-4.0", licence_version="4.0",
            licence_evidence="explicit_statement",
            jurisdiction="United States (Rice University)",
            attribution="required: OpenStax and the author",
            modification="permitted with attribution",
            training_permitted=True, commercial_permitted=True,
            redistribution="permitted with attribution",
            access_mode="manual_download", authorized=False, cost_usd=0.0,
            bundled_third_party=True,
            bundled_check=("per-title: some titles bundle third-party figures "
                           "under separate licences; check the front matter of "
                           "each title before use"),
            volume_estimate="~40 MB for the mathematics and science titles",
            language="en",
            domain_areas=["mathematics", "science", "general_knowledge"],
            restrictions=["figures and photographs are often separately licensed",
                          "download is manual; no bulk endpoint"],
            notes=("The most useful candidate for the mathematics and science "
                   "areas, which this repository's corpus does not cover at all. "
                   "Peer-reviewed pedagogy rather than forum text.")),

        # -- scientific publications ----------------------------------------
        SourceCandidate(
            candidate_id="src2-sci-arxiv-abstracts",
            name="arXiv abstracts (metadata only, not full text)",
            category="scientific_publication",
            origin="https://arxiv.org/",
            licence_id="CC-BY-4.0", licence_version="per-paper; CC BY 4.0 is "
                                                 "not the default",
            licence_evidence="explicit_statement",
            jurisdiction="United States (Cornell University)",
            attribution="required",
            modification="depends on the per-paper licence",
            training_permitted=True, commercial_permitted=False,
            redistribution="per-paper; arXiv's own terms do not grant it",
            access_mode="api", authorized=False, cost_usd=0.0,
            bundled_third_party=False,
            volume_estimate="~1 GB of abstracts across all categories",
            language="en",
            domain_areas=["science", "mathematics"],
            restrictions=[
                "per-paper licences vary; arXiv's default is not CC BY",
                "arXiv's API terms forbid bulk scraping without arrangement",
                "full text is often under a publisher's exclusive licence",
            ],
            notes=("Recorded with commercial_permitted=False because the "
                   "per-paper position cannot be established at the corpus "
                   "level. This is the milestone's 'publicly downloadable is not "
                   "legally usable' case in its clearest form.")),

        # -- technical documentation ----------------------------------------
        SourceCandidate(
            candidate_id="src2-doc-python",
            name="Python standard library documentation",
            category="technical_documentation",
            origin="https://docs.python.org/3/",
            licence_id="CC-BY-4.0", licence_version="4.0",
            licence_evidence="explicit_statement",
            jurisdiction="United States (Python Software Foundation)",
            attribution="required: PSF copyright notice per page",
            modification="permitted with attribution",
            training_permitted=True, commercial_permitted=True,
            redistribution="permitted with attribution",
            access_mode="direct_download", authorized=False, cost_usd=0.0,
            bundled_third_party=True,
            bundled_check=("per-page: a few pages embed examples from "
                           "third-party projects with their own notices"),
            volume_estimate="~15 MB of prose",
            language="en",
            domain_areas=["programming", "instruction_following"],
            restrictions=["'Python' and the logo are PSF trademarks"],
            notes=("The candidate recommended in Milestone 5 and still the "
                   "sensible first acquisition: small, permissive, one origin, "
                   "and it directly serves the programming area.")),

        # -- software repository --------------------------------------------
        SourceCandidate(
            candidate_id="src2-code-cpython",
            name="CPython standard library source (Lib/)",
            category="software_repository",
            origin="https://github.com/python/cpython",
            licence_id="PSF-2.0", licence_version="2.0",
            licence_evidence="licence_file",
            jurisdiction="United States (Python Software Foundation)",
            attribution="required: retain the PSF licence notice",
            modification="permitted",
            training_permitted=True, commercial_permitted=True,
            redistribution="permitted",
            access_mode="direct_download", authorized=False, cost_usd=0.0,
            bundled_third_party=True,
            bundled_check=("per-file: Lib/ contains vendored modules under MIT, "
                           "Apache-2.0 and BSD terms; each must be checked. This "
                           "is the exact case the milestone warns about — the "
                           "repository licence does not cover bundled files."),
            volume_estimate="~10 MB",
            language="en",
            domain_areas=["programming"],
            restrictions=["a handful of vendored files are under other licences",
                          "test data includes binary fixtures that are not text"],
            notes=("Included because it passes the bundled-material check *with* "
                   "a per-file caveat recorded, which is the difference between "
                   "an audited entry and an assumed one.")),

        # -- synthetic original ---------------------------------------------
        SourceCandidate(
            candidate_id="src2-synth-reasoning",
            name="SKYLA synthetic reasoning corpus (generated)",
            category="synthetic_original",
            origin="generated in-repository from a committed seed",
            licence_id="SKYLA-SYNTHETIC", licence_version="1",
            licence_evidence="licence_file",
            jurisdiction="not applicable; generated by the project",
            attribution="not required",
            modification="permitted",
            training_permitted=True, commercial_permitted=True,
            redistribution="permitted",
            access_mode="generated", authorized=True, cost_usd=0.0,
            bundled_third_party=False,
            volume_estimate="unbounded; value is bounded by generator quality",
            language="en",
            domain_areas=["mathematics", "instruction_following"],
            restrictions=[
                "must be reproducible from a committed seed",
                "must never be presented as naturally occurring text",
                "measures format compliance, not language understanding",
            ],
            notes=("The only source authorised in this milestone, because it "
                   "requires no acquisition. Its limitation is stated where it "
                   "belongs: a synthetic corpus overstates capability if it is "
                   "the only corpus.")),

        # -- proprietary original -------------------------------------------
        SourceCandidate(
            candidate_id="src2-prop-foundation",
            name="SKYLA first-party documentation and source (existing corpus)",
            category="proprietary_original",
            origin="this repository, via the frozen snapshot",
            licence_id="MIT", licence_version="as declared in LICENSE",
            licence_evidence="licence_file",
            jurisdiction="not applicable; first-party",
            attribution="required by MIT; satisfied by the repository notice",
            modification="permitted",
            training_permitted=True, commercial_permitted=True,
            redistribution="permitted with the notice retained",
            access_mode="generated", authorized=True, cost_usd=0.0,
            bundled_third_party=False,
            collection_date="2026-11-30",
            provenance_hash=("a4351d92f78fb32566d3544e1b9c87508e82adb86a4edb2f"
                             "8835dc317ad56e31"),
            volume_estimate="1.2 MB, 132 documents",
            language="en",
            domain_areas=["programming", "language"],
            restrictions=["single origin; measures nothing about general language"],
            notes="The Milestone 5 corpus. Already frozen and governed."),

        # -- deliberately failing candidates ---------------------------------
        SourceCandidate(
            candidate_id="src2-reject-scraped-forum",
            name="General web forum scrape (REJECTED)",
            category="public_domain_literature",
            origin="unspecified web crawl",
            licence_id="UNKNOWN", licence_version="",
            licence_evidence="unknown",
            jurisdiction="unknown",
            attribution="unknown", modification="unknown",
            training_permitted=False, commercial_permitted=False,
            redistribution="unknown",
            access_mode="not_downloaded", authorized=False, cost_usd=0.0,
            volume_estimate="large",
            language="multi",
            restrictions=["no licence, no permission, no provenance"],
            notes=("Included because the catalog must be able to say no "
                   "explicitly. An unregistered licence with unknown evidence "
                   "fails four separate audit checks.")),

        SourceCandidate(
            candidate_id="src2-reject-marketing-dataset",
            name="'Open' dataset described only on its marketing page (REJECTED)",
            category="cc0_dataset",
            origin="https://example.invalid/open-dataset",
            licence_id="CC0-1.0", licence_version="claimed, unverified",
            licence_evidence="marketing_copy",
            jurisdiction="unstated",
            attribution="claimed not required",
            modification="claimed permitted",
            training_permitted=True, commercial_permitted=True,
            redistribution="claimed permitted",
            access_mode="direct_download", authorized=False, cost_usd=0.0,
            volume_estimate="claimed 50 GB",
            language="en",
            restrictions=["licence asserted only in marketing copy"],
            notes=("Included to demonstrate the milestone's fourth forbidden "
                   "assumption: a dataset's marketing description does not prove "
                   "its licence. Fails the evidence check for commercial use.")),

        SourceCandidate(
            candidate_id="src2-reject-paid-corpus",
            name="Commercial instruction-tuning corpus (REJECTED: cost)",
            category="proprietary_original",
            origin="a vendor, licensed per seat",
            licence_id="Proprietary-1.0", licence_version="1.0",
            licence_evidence="explicit_statement",
            jurisdiction="vendor jurisdiction, unstated",
            attribution="per contract",
            modification="per contract",
            training_permitted=True, commercial_permitted=True,
            redistribution="prohibited",
            access_mode="manual_download", authorized=False, cost_usd=4900.0,
            volume_estimate="~2 GB",
            language="multi",
            restrictions=["costs money", "licence is not in the registry",
                          "redistribution prohibited"],
            notes=("Included to make the cost gate concrete: a $4,900 source "
                   "with no authorisation fails, and so does its unregistered "
                   "licence.")),

        SourceCandidate(
            candidate_id="src2-reject-mit-with-vendored-gpl",
            name="MIT repository containing vendored GPL files (REJECTED)",
            category="software_repository",
            origin="https://example.invalid/mit-repo",
            licence_id="MIT", licence_version="as declared in LICENSE",
            licence_evidence="licence_file",
            jurisdiction="United States",
            attribution="required",
            modification="permitted",
            training_permitted=True, commercial_permitted=True,
            redistribution="permitted",
            access_mode="direct_download", authorized=False, cost_usd=0.0,
            bundled_third_party=True,
            bundled_check="",
            volume_estimate="~5 MB",
            language="en", domain_areas=["programming"],
            restrictions=["vendored GPL files are present and untriaged"],
            notes=("The milestone's third forbidden assumption, made concrete: "
                   "an MIT repository licence does not cover files it vendored "
                   "in. Fails because the bundled check is empty, which is the "
                   "audit refusing to guess.")),
    ]


def catalog() -> list[SourceCandidate]:
    return _candidates()


def audit(candidates: list[SourceCandidate] | None = None) -> dict:
    """Check every candidate and every category for coverage."""
    cands = candidates if candidates is not None else _candidates()
    problems: dict[str, list[str]] = {}
    for c in cands:
        p = c.problems()
        if p:
            problems[c.candidate_id] = p
    covered = {c.category for c in cands}
    missing = [c for c in CATEGORIES if c not in covered]
    approvable = [c for c in cands if c.approvable]
    return {
        "schema": "skyla-source-catalog-audit/1",
        "n_candidates": len(cands),
        "n_approvable": len(approvable),
        "approvable_ids": sorted(c.candidate_id for c in approvable),
        "categories": list(CATEGORIES),
        "categories_missing": missing,
        "problems": problems,
        "ok": not missing,
        "n_collected": sum(1 for c in cands if c.status == "collected"),
        "total_cost_usd": round(sum(c.cost_usd for c in cands), 2),
        "n_authorized": sum(1 for c in cands if c.authorized),
        "note": ("Rejected candidates are included deliberately: a catalog that "
                 "cannot name a source it refuses is not an audit. No source in "
                 "this milestone was downloaded or purchased."),
    }


def by_category(candidates: list[SourceCandidate] | None = None) -> dict[str, list[dict]]:
    cands = candidates if candidates is not None else _candidates()
    out: dict[str, list[dict]] = {c: [] for c in CATEGORIES}
    for c in cands:
        out.setdefault(c.category, []).append(c.as_dict())
    return out


def manifest(candidates: list[SourceCandidate] | None = None) -> dict:
    """The catalog as an approved-source manifest, for the ingestion pipeline."""
    cands = candidates if candidates is not None else _candidates()
    approved = [c for c in cands if c.approvable and c.authorized]
    return {
        "schema": "skyla-approved-source-manifest/1",
        "catalog_audit": audit(cands),
        "sources": [c.as_dict() for c in approved],
        "note": ("Only approveable *and* authorised sources appear. An approved "
                 "manifest with entries that failed the audit would make the "
                 "audit pointless."),
    }


def to_dicts(candidates: list[SourceCandidate] | None = None) -> list[dict]:
    return [c.as_dict() for c in (candidates if candidates is not None else _candidates())]

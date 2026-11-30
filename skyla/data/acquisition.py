"""The acquisition research plan, as data rather than prose.

Requirement 5 asks for a plan across seven categories, with per-source origin,
licence, attribution, redistribution, modification, commercial use,
restrictions, collection date and a provenance hash -- and states explicitly
that *downloadable is not trainable*, that no private user data may be
collected, and that nothing may be paid for without authorisation.

Keeping the plan here rather than in a document is deliberate. A document drifts
from reality; a table that the build path reads does not. `audit_plan()` checks
every candidate against the licence registry and refuses any entry that claims
training rights its licence does not grant, so the plan cannot quietly promote a
source.

Nothing in this module downloads anything. Every entry is a *proposal* with
`status` set to "proposed"; collection requires an explicit authorisation step
that this milestone does not perform.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import licenses


#: The seven categories the milestone names.
CATEGORIES = (
    "documentation",
    "source_code",
    "synthetic",
    "public_domain_text",
    "standards_and_specs",
    "reference_data",
    "evaluation_only",
)

STATUS_VALUES = ("proposed", "authorised", "collected", "rejected")


class AcquisitionError(ValueError):
    """A proposed source claims rights its licence does not grant."""


@dataclass
class Candidate:
    """One proposed source. All fields are required for an auditable entry."""

    candidate_id: str
    name: str
    category: str
    origin: str
    licence_id: str
    attribution: str
    redistribution: str
    modification: str
    commercial: str
    restrictions: list[str] = field(default_factory=list)
    collection_date: str = "not collected"
    provenance_hash: str = ""
    status: str = "proposed"
    notes: str = ""
    volume_estimate: str = "unknown"
    #: Whether the origin was confirmed public at proposal time. An explicit
    #: assertion beats a substring match on the URL: a check that inspects the
    #: string "public" in a hostname is satisfied by any hostname containing it
    #: and tells a reader nothing.
    public_origin_confirmed: bool = False

    def problems(self) -> list[str]:
        out: list[str] = []
        if self.category not in CATEGORIES:
            out.append(f"unknown category {self.category!r}")
        if self.status not in STATUS_VALUES:
            out.append(f"unknown status {self.status!r}")
        if not self.origin:
            out.append("no origin")
        if self.category in ("standards_and_specs", "public_domain_text",
                             "documentation") and not self.public_origin_confirmed:
            out.append("origin not confirmed public; a proposal without that "
                       "confirmation is not auditable")

        elig = licenses.check(self.licence_id,
                              purpose="commercial" if self.commercial == "yes"
                              else "research")
        if not elig.eligible:
            out.append(f"licence {self.licence_id} does not permit the claimed "
                       f"use: {elig.reasons[0]}")
        # A claim of commercial rights requires the licence to grant them.
        if self.commercial == "yes" and not licenses.get(
                self.licence_id).rights.commercial_use:
            out.append(f"claims commercial use but {self.licence_id} does not "
                       f"grant it")
        if self.commercial == "no" and licenses.get(
                self.licence_id).rights.commercial_use:
            out.append(f"{self.licence_id} does grant commercial use; the "
                       f"restriction recorded here is not from the licence")
        if self.status == "collected" and not self.provenance_hash:
            out.append("collected without a provenance hash")
        return out

    def as_dict(self) -> dict:
        return {
            "candidate_id": self.candidate_id, "name": self.name,
            "category": self.category, "origin": self.origin,
            "licence_id": self.licence_id, "attribution": self.attribution,
            "redistribution": self.redistribution,
            "modification": self.modification, "commercial": self.commercial,
            "restrictions": list(self.restrictions),
            "collection_date": self.collection_date,
            "provenance_hash": self.provenance_hash, "status": self.status,
            "notes": self.notes, "volume_estimate": self.volume_estimate,
        }


def _plan() -> list[Candidate]:
    """The proposal set.

    Deliberately small and specific. A plan of fifty sources reads as coverage
    and functions as a wish list; a plan of sources that can actually be
    collected inside 2 CPUs, 3 GB and no budget is a plan.
    """
    return [
        # 1. documentation -------------------------------------------------
        Candidate(
            candidate_id="cand-docs-python",
            name="Python standard library documentation",
            category="documentation",
            origin="https://docs.python.org/3/ (PSF)",
            licence_id="CC-BY-4.0",
            attribution="required: PSF copyright notice per page",
            redistribution="permitted with attribution",
            modification="permitted with attribution",
            commercial="yes",
            public_origin_confirmed=True,
            restrictions=["trademark: Python and the logo are PSF trademarks",
                          "some pages embed third-party examples; check per page"],
            notes="Fits the environment: the documentation is available as a "
                  "single downloadable bundle of a few tens of MB. Not "
                  "downloaded in this milestone.",
            volume_estimate="~15 MB of prose"),

        Candidate(
            candidate_id="cand-docs-mdn",
            name="MDN Web Docs (selected areas)",
            category="documentation",
            origin="https://github.com/mdn/content",
            licence_id="CC-BY-SA-4.0",
            attribution="required",
            redistribution="permitted under share-alike",
            modification="permitted under share-alike",
            commercial="no",
            public_origin_confirmed=True,
            restrictions=["share-alike propagates to derived text",
                          "some pages carry CC0-licensed examples"],
            notes="Share-alike means the licence registry flags it for review; "
                  "it is research-eligible and not commercial-eligible.",
            volume_estimate=">100 MB; would need selective extraction"),

        # 2. source code ----------------------------------------------------
        Candidate(
            candidate_id="cand-code-python-stdlib",
            name="CPython standard library source",
            category="source_code",
            origin="https://github.com/python/cpython (Lib/)",
            licence_id="PSF-2.0",
            attribution="required: PSF licence notice",
            redistribution="permitted",
            modification="permitted",
            commercial="yes",
            public_origin_confirmed=True,
            restrictions=["PSF licence is not in the registry yet; must be "
                          "added with its rights audited before collection"],
            notes="Not eligible until PSF-2.0 is registered. The build path "
                  "refuses an unregistered licence, which is the intended "
                  "behaviour and the reason this entry stays proposed.",
            volume_estimate="~10 MB"),

        # 3. synthetic ------------------------------------------------------
        Candidate(
            candidate_id="cand-synth-generated",
            name="Synthetic documents generated from the licence registry",
            category="synthetic",
            origin="generated in-repository, no external origin",
            licence_id="SKYLA-SYNTHETIC",
            attribution="not required",
            redistribution="permitted",
            modification="permitted",
            commercial="yes",
            restrictions=["must be reproducible from a committed seed",
                          "must not be presented as natural text"],
            notes="The only category that can be scaled without acquisition "
                  "risk. Useful for infrastructure testing, not for measuring "
                  "language ability.",
            volume_estimate="unbounded but of low value"),

        # 4. public domain text ---------------------------------------------
        Candidate(
            candidate_id="cand-pd-gutenberg",
            name="Project Gutenberg (US public domain subset)",
            category="public_domain_text",
            origin="https://www.gutenberg.org/",
            licence_id="PD-US",
            attribution="not legally required in the US; customary",
            redistribution="permitted for US public domain works",
            modification="permitted",
            commercial="yes",
            public_origin_confirmed=True,
            restrictions=["copyright status differs outside the US",
                          "the Project Gutenberg trademark and header must be "
                          "stripped; its licence applies to the header"],
            notes="PD-US carries 0.90 confidence, not 1.0, because a US "
                  "determination does not travel. Acceptable for research "
                  "training at the default threshold, refused above it.",
            volume_estimate="large; a curated subset is the sane scope"),

        # 5. standards and specifications -----------------------------------
        Candidate(
            candidate_id="cand-spec-ietf",
            name="IETF RFCs",
            category="standards_and_specs",
            origin="https://www.rfc-editor.org/",
            licence_id="CC-BY-4.0",
            attribution="required: IETF Trust notice",
            redistribution="permitted with attribution",
            modification="permitted with attribution",
            commercial="yes",
            public_origin_confirmed=True,
            restrictions=["some RFCs predate the current trust licence and "
                          "carry different terms; check the boilerplate"],
            notes="Small, high-value, and unambiguous once the per-document "
                  "boilerplate is checked.",
            volume_estimate="~100 MB of text"),

        # 6. reference data --------------------------------------------------
        Candidate(
            candidate_id="cand-ref-iso-codes",
            name="ISO 3166 / 639 code lists as republished openly",
            category="reference_data",
            origin="https://github.com/datasets/country-codes",
            licence_id="PD-US",
            attribution="not required",
            redistribution="permitted (compilation is public domain)",
            modification="permitted",
            commercial="yes",
            public_origin_confirmed=True,
            restrictions=["the ISO standards themselves are paid documents; "
                          "only the openly republished lists are usable"],
            notes="An explicit example of the milestone's rule: the underlying "
                  "standard is not free, and no purchase is authorised.",
            volume_estimate="<1 MB"),

        # 7. evaluation only -------------------------------------------------
        Candidate(
            candidate_id="cand-eval-heldout-synth",
            name="Synthetic held-out evaluation set",
            category="evaluation_only",
            origin="generated in-repository from a committed seed",
            licence_id="SKYLA-ORIGINAL",
            attribution="not required",
            redistribution="permitted",
            modification="permitted",
            commercial="yes",
            restrictions=["must be registered in the holdout registry",
                          "may never enter training; the access gate enforces "
                          "this by document id and content hash"],
            notes="An in-repository holdout is the only evaluation set that can "
                  "be built inside the environment constraints. Its weakness "
                  "is stated plainly: a synthetic benchmark measures whether the "
                  "pipeline works, not whether the model understands language.",
            volume_estimate="small"),
    ]


def plan() -> list[Candidate]:
    return _plan()


def by_category() -> dict[str, list[Candidate]]:
    out: dict[str, list[Candidate]] = {c: [] for c in CATEGORIES}
    for cand in _plan():
        out.setdefault(cand.category, []).append(cand)
    return out


def audit_plan(candidates: list[Candidate] | None = None) -> dict:
    """Check every candidate, and every category for coverage.

    A missing category is reported as a gap rather than silently omitted. The
    milestone asks for a plan across seven categories; a plan with five is a
    plan with two gaps, and saying so is the honest report.
    """
    cands = candidates if candidates is not None else _plan()
    problems: dict[str, list[str]] = {}
    for c in cands:
        p = c.problems()
        if p:
            problems[c.candidate_id] = p

    covered = {c.category for c in cands}
    missing = [c for c in CATEGORIES if c not in covered]

    collected = [c for c in cands if c.status == "collected"]
    return {
        "schema": "skyla-acquisition-plan/1",
        "n_candidates": len(cands),
        "categories": list(CATEGORIES),
        "categories_covered": sorted(covered),
        "categories_missing": missing,
        "problems": problems,
        "ok": not problems and not missing,
        "n_collected": len(collected),
        "note": ("All entries are proposals. No source was downloaded, no "
                 "licence was purchased, and no private data was collected. "
                 "Collection requires explicit authorisation."),
    }


def to_dicts(candidates: list[Candidate] | None = None) -> list[dict]:
    return [c.as_dict() for c in (candidates if candidates is not None else _plan())]

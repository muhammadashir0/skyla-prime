"""Licence registry and training-eligibility decisions.

The rule this module enforces: **publicly downloadable is not the same as
legally usable for model training.** Those are different questions, and the
second one has to be answered per source, in writing, before any text enters a
corpus.

Eligibility is decided from declared rights, not from a licence name. A licence
identifier is a pointer to a set of rights; what matters is whether the rights
permit what SKYLA intends to do. Two licences can share a name and differ in
practice (version drift, additional terms, "NonCommercial" suffixes), so the
registry stores the rights and records where they came from.

Nothing here is a legal opinion. The registry's job is to make the question
explicit, force an answer, and keep asking it -- it refuses to treat an
unanswered question as a yes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .ids import sha256_json, short_id


# ---------------------------------------------------------------------------
# rights
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Rights:
    """What a licence permits, as five independent booleans.

    They are independent on purpose. A licence can allow redistribution but not
    modification (some documentation licences), or modification but not
    commercial use (most research licences). Collapsing these into one
    "open/closed" flag is how a dataset ends up in a training run it cannot
    legally be in.
    """

    training_use: bool          # may the text be used to train a model
    commercial_use: bool        # may the resulting model be used commercially
    redistribution: bool        # may the text be redistributed verbatim
    modification: bool          # may the text be altered or combined
    attribution_required: bool  # must the source be credited

    def permits_training(self) -> bool:
        return self.training_use

    def as_dict(self) -> dict:
        return {
            "training_use": self.training_use,
            "commercial_use": self.commercial_use,
            "redistribution": self.redistribution,
            "modification": self.modification,
            "attribution_required": self.attribution_required,
        }


@dataclass(frozen=True)
class Licence:
    """One licence, as recorded in the registry.

    `confidence` is not decoration. A licence read off a repository's `LICENSE`
    file is high confidence; one inferred from a `README` sentence or from a
    package registry tag is low, and low-confidence licences do not clear the
    gate for commercial training without human review.
    """

    id: str
    name: str
    rights: Rights
    url: str = ""
    confidence: float = 1.0        # 0..1
    notes: str = ""
    requires_review: bool = False

    def fingerprint(self) -> str:
        return sha256_json(self.as_dict())

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "rights": self.rights.as_dict(),
            "url": self.url,
            "confidence": round(self.confidence, 3),
            "requires_review": self.requires_review,
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# the registry
# ---------------------------------------------------------------------------

# Rights are recorded as they apply to *training a model and using it*, which is
# a narrower question than "is this open source".
#
#   CC0 / public domain .... everything
#   CC BY .................. everything, with attribution
#   CC BY-SA ............... everything, but the SA term attaches to derived
#                            works; for model weights that scope is unsettled,
#                            so commercial use requires review
#   CC BY-NC ............... training permitted for research, not commercial
#   MIT / Apache-2.0 ....... code licences; permissive, attribution for Apache
#   ODbL ................... databases; share-alike on derived databases
#   UNKNOWN ................ nothing permitted. The default is refusal.

ALL_RIGHTS = Rights(training_use=True, commercial_use=True, redistribution=True,
                    modification=True, attribution_required=False)
ATTRIBUTION = Rights(training_use=True, commercial_use=True, redistribution=True,
                     modification=True, attribution_required=True)
NONCOMMERCIAL = Rights(training_use=True, commercial_use=False,
                       redistribution=True, modification=True,
                       attribution_required=True)
NO_RIGHTS = Rights(training_use=False, commercial_use=False,
                   redistribution=False, modification=False,
                   attribution_required=False)

LICENCES: dict[str, Licence] = {}


def _register(lic: Licence) -> Licence:
    LICENCES[lic.id] = lic
    return lic


_register(Licence(
    id="MIT", name="MIT License", rights=ATTRIBUTION,
    url="https://opensource.org/licenses/MIT", confidence=1.0,
    notes="Permissive code licence. Attribution via the copyright notice."))
_register(Licence(
    id="Apache-2.0", name="Apache License 2.0", rights=ATTRIBUTION,
    url="https://www.apache.org/licenses/LICENSE-2.0", confidence=1.0,
    notes="Permissive; includes an express patent grant and NOTICE requirements."))
_register(Licence(
    id="CC0-1.0", name="Creative Commons Zero 1.0", rights=ALL_RIGHTS,
    url="https://creativecommons.org/publicdomain/zero/1.0/", confidence=1.0,
    notes="Public-domain dedication; no conditions."))
_register(Licence(
    id="PD-US", name="Public domain (US)", rights=ALL_RIGHTS,
    confidence=0.9,
    notes="Expired copyright. Jurisdiction-dependent: a work in the US public "
          "domain may still be protected elsewhere, so cross-border "
          "redistribution needs review."))
_register(Licence(
    id="CC-BY-4.0", name="Creative Commons Attribution 4.0", rights=ATTRIBUTION,
    url="https://creativecommons.org/licenses/by/4.0/", confidence=1.0,
    notes="Permits commercial use and adaptation with attribution."))
_register(Licence(
    id="BSD-3-Clause", name="BSD 3-Clause \"New\" or \"Revised\" License",
    rights=Rights(training_use=True, commercial_use=True,
                  redistribution=True, modification=True,
                  attribution_required=True),
    url="https://opensource.org/licenses/BSD-3-Clause", confidence=1.0,
    notes="Permissive; requires retaining the copyright notice and forbids "
          "using the author's name to endorse derived products. That last "
          "clause constrains marketing, not training."))
_register(Licence(
    id="PSF-2.0", name="Python Software Foundation License 2.0",
    rights=Rights(training_use=True, commercial_use=True,
                  redistribution=True, modification=True,
                  attribution_required=True),
    url="https://docs.python.org/3/license.html", confidence=0.95,
    notes="Permissive and GPL-compatible; requires retaining the PSF notice. "
          "Confidence 0.95 rather than 1.0 because a few bundled files in "
          "CPython carry third-party notices that must be checked per file."))
_register(Licence(
    id="CC-BY-SA-4.0", name="Creative Commons Attribution-ShareAlike 4.0",
    rights=Rights(training_use=True, commercial_use=False,
                  redistribution=True, modification=True,
                  attribution_required=True),
    url="https://creativecommons.org/licenses/by-sa/4.0/", confidence=1.0,
    requires_review=True,
    notes="ShareAlike's scope over trained weights is unsettled. Training is "
          "permitted; commercial deployment requires a legal review before "
          "this is treated as safe."))
_register(Licence(
    id="CC-BY-NC-4.0", name="Creative Commons Attribution-NonCommercial 4.0",
    rights=NONCOMMERCIAL,
    url="https://creativecommons.org/licenses/by-nc/4.0/", confidence=1.0,
    notes="Research use only. Must not enter a corpus that trains a "
          "commercially deployed model."))
_register(Licence(
    id="ODbL-1.0", name="Open Database License 1.0",
    rights=Rights(training_use=True, commercial_use=False,
                  redistribution=True, modification=True,
                  attribution_required=True),
    url="https://opendatacommons.org/licenses/odbl/1-0/", confidence=1.0,
    requires_review=True,
    notes="Share-alike applies to derived databases."))
_register(Licence(
    id="SKYLA-ORIGINAL", name="SKYLA original work", rights=ALL_RIGHTS,
    confidence=1.0,
    notes="Written for SKYLA and owned by it. No third-party rights attach."))
_register(Licence(
    id="SKYLA-SYNTHETIC", name="SKYLA-generated synthetic text", rights=ALL_RIGHTS,
    confidence=1.0,
    notes="Model-generated and human-reviewed under SKYLA policy. Carries no "
          "third-party rights, but see the contamination rule in sources.py: "
          "synthetic text generated by a model may reproduce its training "
          "distribution."))
_register(Licence(
    id="UNKNOWN", name="Unknown or undeclared", rights=NO_RIGHTS, confidence=0.0,
    requires_review=True,
    notes="The default. Absence of a licence is not permission; it is the "
          "absence of permission."))


# ---------------------------------------------------------------------------
# decisions
# ---------------------------------------------------------------------------

@dataclass
class Eligibility:
    """The answer to "may this text be used, for what?"."""

    eligible: bool
    reasons: list[str] = field(default_factory=list)
    licence_id: str = "UNKNOWN"
    commercial_ok: bool = False
    attribution_required: bool = False
    requires_review: bool = False

    def as_dict(self) -> dict:
        return {
            "eligible": self.eligible,
            "licence_id": self.licence_id,
            "commercial_ok": self.commercial_ok,
            "attribution_required": self.attribution_required,
            "requires_review": self.requires_review,
            "reasons": list(self.reasons),
        }


def get(licence_id: str) -> Licence:
    """Look up a licence; unknown ids resolve to UNKNOWN, never to permissive."""
    return LICENCES.get(licence_id, LICENCES["UNKNOWN"])


def check(licence_id: str, *, purpose: str = "research",
          min_confidence: float = 0.8) -> Eligibility:
    """Decide whether a licence permits `purpose`.

    `purpose` is "research" or "commercial". Training for research may proceed
    under a non-commercial licence; commercial deployment may not. The caller
    has to say which it is -- there is no default that guesses.
    """
    lic = get(licence_id)
    reasons: list[str] = []
    ok = True

    if lic.id == "UNKNOWN" or lic_id_unknown(licence_id):
        return Eligibility(False, [f"licence {licence_id!r} is not in the "
                                   f"registry; unknown licences are refused"],
                           licence_id=licence_id)

    if not lic.rights.training_use:
        ok = False
        reasons.append(f"{lic.id} does not permit training use")

    if purpose == "commercial" and not lic.rights.commercial_use:
        ok = False
        reasons.append(f"{lic.id} does not permit commercial use")

    if lic.confidence < min_confidence:
        ok = False
        reasons.append(f"licence confidence {lic.confidence:.2f} below "
                       f"threshold {min_confidence:.2f}; human review required")

    if ok:
        reasons.append(f"{lic.id} permits {purpose} training use")
    if lic.requires_review:
        reasons.append("flagged for human review")

    return Eligibility(
        eligible=ok,
        reasons=reasons,
        licence_id=lic.id,
        commercial_ok=lic.rights.commercial_use,
        attribution_required=lic.rights.attribution_required,
        requires_review=lic.requires_review or not ok,
    )


def lic_id_unknown(licence_id: str) -> bool:
    return licence_id not in LICENCES


def fingerprint() -> str:
    """Hash of the whole registry, so a licence edit is visible."""
    return sha256_json({k: v.as_dict() for k, v in sorted(LICENCES.items())})


def registry_id() -> str:
    return f"lic-{short_id(fingerprint())}"

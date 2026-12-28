"""Document metadata and the trust gate.

Every chunk that enters the index carries metadata, and every chunk that leaves
the index as a *result* passes an admission check. The two are separate on
purpose:

* **Index-time admission** decides what may be retrieved at all.
* **Result-time admission** re-checks what actually came back.

One gate would be enough if the index were immutable and the quarantine registry
were too. Neither is true -- a document can be quarantined after indexing, and
an index can be loaded from a file built earlier. Re-checking is cheap and the
failure it prevents (returning material that is supposed to be excluded) is the
one requirement 5 is entirely about.

Metadata is derived from `skyla.data` (the immutable registry), never stored
twice. The index holds *keys*; the registry holds the truth.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..data import licenses as lic_mod

# ---------------------------------------------------------------------------
# trust classification
# ---------------------------------------------------------------------------

# Ordered worst-to-best. A corpus mixes these; the ranking must be able to use
# the difference, and the report must never average them away.
TRUST_LEVELS = ("unverified", "verified", "reviewed")

# Freshness applies to sources that have a notion of edition. A 1908 translation
# is not "stale"; it is a fixed historical text. Only sources whose upstream
# changes are meaningful get a freshness value, and the rest say None rather
# than 0.
FRESHNESS_NOT_APPLICABLE = "n/a"


@dataclass
class DocMeta:
    """Metadata for one indexed document."""
    doc_id: str
    dataset_version: str
    dataset_fingerprint: str
    source_id: str
    path: str
    url: str = ""
    licence_id: str = ""
    licence_verified: bool = False
    domain: str = ""
    language: str = ""
    script: str | None = None
    trust: str = "unverified"
    collected: str = ""
    freshness: str | None = None
    char_offset_base: int = 0        # offset of this text within the source file
    text_sha256: str = ""
    quarantine: tuple[str, ...] = ()
    extra: dict = field(default_factory=dict)

    def admits(self) -> tuple[bool, str]:
        """May this document be returned to a user, and if not, why not.

        The order matters: quarantine is checked before licence because a
        document can be both quarantined and unlicensed, and "quarantined" is the
        more specific and more actionable reason.
        """
        if self.quarantine:
            return False, f"quarantined:{','.join(sorted(set(self.quarantine)))}"
        if not self.licence_id:
            return False, "no_licence"
        # `licenses.get()` returns an UNKNOWN sentinel rather than None for an
        # unregistered id. That is the right behaviour there and a trap here:
        # `if lic is None` would let every unregistered licence through, since
        # the sentinel has training_use=False and would then be caught by the
        # *next* check under the wrong label. Test the id explicitly.
        lic = lic_mod.get(self.licence_id)
        if lic.id == "UNKNOWN":
            return False, f"unknown_licence:{self.licence_id}"
        if not lic.rights.training_use:
            return False, f"licence_forbids_training:{self.licence_id}"
        if lic.requires_review:
            return False, f"licence_requires_review:{self.licence_id}"
        if not self.licence_verified:
            return False, f"licence_unverified:{self.licence_id}"
        return True, "admitted"


def licence_summary(meta: DocMeta) -> dict:
    """Everything a reader needs to judge a citation's legal status."""
    lic = lic_mod.get(meta.licence_id)
    if lic.id == "UNKNOWN":
        return {"licence_id": meta.licence_id, "name": "unknown",
                "url": "", "attribution_required": False, "commercial_use": False,
                "verified": False, "confidence": 0.0, "requires_review": True}
    return {
        "licence_id": meta.licence_id,
        "name": lic.name,
        "url": lic.url,
        "attribution_required": bool(lic.rights.attribution_required),
        "commercial_use": bool(lic.rights.commercial_use),
        "verified": meta.licence_verified,
        "confidence": lic.confidence,
        "requires_review": bool(lic.requires_review),
    }


def conflicting_freshness(a: DocMeta, b: DocMeta) -> bool:
    """Do two documents describe a source at different points in time?

    Only meaningful when both have a freshness value. Two documents with
    `None` are not 'conflicting' -- they are both editionless.
    """
    if a.freshness is None or b.freshness is None:
        return False
    return a.freshness != b.freshness

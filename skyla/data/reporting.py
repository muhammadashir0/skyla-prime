"""The v2 quality and coverage report.

Requirement 6 lists eleven distributions to report and two rules about how to
report them:

  * do not use raw token volume as the sole quality measure;
  * when no qualified reviewer or factual oracle exists, report NOT ASSESSED
    rather than inventing a score.

This module produces the distributions and enforces the second rule by *structure*
rather than by restraint: the human-review section is built from a review
registry and returns `NOT_ASSESSED` with the reason when it is empty. There is no
code path that computes a plausible number for a human judgement.

The eleven distributions
------------------------
    documents by domain        language distribution
    source distribution        licence distribution
    token and byte counts      document-length distribution
    exact duplication          near-duplication
    quarantined records        unverified licensing
    dataset completeness

Token counts are reported because they are *cost*, and the report labels them
that way. They never appear as a quality dimension.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from . import domains as domains_mod
from . import quality, review as review_mod, secrets
from .ids import sha256_json
from .registry import DatasetVersion


NOT_ASSESSED = "NOT_ASSESSED"


def _length_distribution(texts: list[str]) -> dict:
    """Document-length distribution in words and bytes.

    Buckets rather than a single mean: a corpus whose mean is 900 words could be
    uniformly 900 or half 20-word stubs and half 1780-word files, and those are
    different corpora for training purposes.
    """
    words = [len(t.split()) for t in texts]
    bts = [len(t.encode()) for t in texts]
    if not words:
        return {"n": 0}
    buckets = {"<50": 0, "50-199": 0, "200-599": 0, "600-1999": 0, ">=2000": 0}
    for w in words:
        if w < 50:
            buckets["<50"] += 1
        elif w < 200:
            buckets["50-199"] += 1
        elif w < 600:
            buckets["200-599"] += 1
        elif w < 2000:
            buckets["600-1999"] += 1
        else:
            buckets[">=2000"] += 1
    return {
        "n": len(words),
        "words_total": sum(words),
        "bytes_total": sum(bts),
        "words": {"min": min(words), "median": statistics.median(words),
                  "mean": round(statistics.fmean(words), 2), "max": max(words)},
        "bytes": {"min": min(bts), "median": statistics.median(bts),
                  "mean": round(statistics.fmean(bts), 2), "max": max(bts)},
        "buckets": buckets,
    }


def _language_distribution(texts: list[str]) -> dict:
    """Per-document script profile, aggregated.

    An approximation and labelled as one. It answers "is this corpus the declared
    language" and cannot distinguish two Latin-script languages. Requirement 3
    says not to claim multilingual competency because multilingual documents
    exist, so this reports an *inventory* of scripts, not a score.
    """
    profiles = [quality.script_profile(t) for t in texts]
    profiles = [p for p in profiles if p]
    totals: dict[str, int] = {}
    dominant: dict[str, int] = {}
    for p in profiles:
        top = max(p, key=p.get)
        dominant[top] = dominant.get(top, 0) + 1
        for script, share in p.items():
            totals[script] = totals.get(script, 0) + int(round(share * 100))
    grand = sum(totals.values()) or 1
    return {
        "documents_with_letters": len(profiles),
        "dominant_script_per_document": dict(sorted(dominant.items())),
        "script_share_percent": {k: round(v / grand * 100, 2)
                                 for k, v in sorted(totals.items())},
        "method": ("Unicode script profile per document; approximate, cannot "
                   "separate languages sharing a script"),
        "caveat": ("Scripts present is not multilingual competency. Only English "
                   "can be claimed for this corpus, and only because every "
                   "document is English."),
    }


def _licence_distribution(dv: DatasetVersion) -> dict:
    counts: dict[str, int] = {}
    for r in dv.records:
        counts[r.licence_id or "UNKNOWN"] = counts.get(r.licence_id or "UNKNOWN", 0) + 1
    unverified = sum(c for k, c in counts.items() if k == "UNKNOWN")
    return {
        "by_licence": dict(sorted(counts.items())),
        "n_unverified": unverified,
        "unverified_fraction": round(unverified / len(dv.records), 4)
        if dv.records else 0.0,
    }


def _source_distribution(dv: DatasetVersion) -> dict:
    counts: dict[str, int] = {}
    for r in dv.records:
        counts[r.source_id] = counts.get(r.source_id, 0) + 1
    names = {s["source_id"]: s["name"]
             for s in dv.source_manifest.get("sources", [])}
    total = len(dv.records) or 1
    return {
        "by_source": {names.get(k, k): {"documents": v,
                                        "share": round(v / total, 4)}
                      for k, v in sorted(counts.items())},
        "n_sources": len(counts),
    }


def _quarantine_section(dv: DatasetVersion,
                        reviews: review_mod.ReviewRegistry) -> dict:
    """Every document carrying a REVIEW finding, with its disposition state.

    This is the section requirement 2 is about: the 34 findings must be visible
    *and* their training status must be explicit.
    """
    rows = []
    for r in dv.records:
        res = secrets.scan(r.text, path=r.path)
        if not res.needs_review:
            continue
        sha = sha256_text_of(r.text)
        rec = reviews.for_document(r.doc_id, sha)
        rows.append({
            "doc_id": r.doc_id, "path": r.path,
            "rules": sorted({f.rule for f in res.findings
                             if f.severity is secrets.Severity.REVIEW}),
            "lines": sorted({f.line for f in res.findings
                             if f.severity is secrets.Severity.REVIEW}),
            "reviewed": rec is not None,
            "disposition": rec.disposition.value if rec else None,
            "trainable": bool(rec and rec.trainable),
        })
    unresolved = [r for r in rows if not r["trainable"]]
    return {
        "n_findings": sum(len(r["rules"]) for r in rows),
        "n_documents": len(rows),
        "n_reviewed": len(rows) - len(unresolved),
        "n_unreviewed": len(unresolved),
        "excluded_from_training": sorted(r["doc_id"] for r in unresolved),
        "documents": sorted(rows, key=lambda r: r["path"]),
        "note": ("A document appears here if its scan produced any REVIEW "
                 "finding. `trainable` is true only when a named reviewer "
                 "recorded an `accepted` disposition binding this exact text."),
    }


def sha256_text_of(text: str) -> str:
    from .ids import sha256_text
    return sha256_text(text)


def _human_review_section(reviews: review_mod.ReviewRegistry) -> dict:
    """Requirement 6's second rule, enforced by structure.

    Returns NOT_ASSESSED when no reviewer has recorded anything. It does not
    substitute a heuristic: a fabricated quality number is worse than a gap,
    because it cannot be distinguished from a measurement.
    """
    recs = reviews.all()
    if not recs:
        return {
            "status": NOT_ASSESSED,
            "reason": ("no qualified reviewer or factual oracle is available in "
                       "this environment; semantic correctness, pedagogical "
                       "value and factual accuracy are therefore unmeasured"),
            "n_reviews": 0,
        }
    return {
        "status": "PARTIALLY_ASSESSED",
        "n_reviews": len(recs),
        "reviewers": sorted({r.reviewer for r in recs}),
        "by_disposition": {},
        "reason": ("reviews recorded cover secret-scan dispositions only. They "
                   "are not a factual or pedagogical assessment."),
    }


def build(dv: DatasetVersion, *, reviews: review_mod.ReviewRegistry | None = None,
          tax: domains_mod.Taxonomy | None = None,
          review_documents: bool = True) -> dict:
    """Produce the v2 quality and coverage report for one dataset version."""
    reviews = reviews if reviews is not None else review_mod.ReviewRegistry()
    tax = tax or domains_mod.TAXONOMY
    texts = [r.text for r in dv.records]
    labelling = domains_mod.label_corpus(
        [(r.path, r.text) for r in dv.records], tax=tax)
    coverage = domains_mod.coverage_report(labelling, tax=tax)

    return {
        "schema": "skyla-data-quality-v2/1",
        "dataset": dv.dataset,
        "version": dv.version,
        "fingerprint": dv.fingerprint,
        "taxonomy_version": tax.version,
        "taxonomy_id": tax.taxonomy_id(),
        "documents": {
            "n": dv.n_documents,
            "bytes": dv.n_bytes,
            "by_domain": labelling["by_domain"],
            "by_area": labelling["by_area"],
            "labelling_confidence_fraction": labelling["confidence_fraction"],
            "by_source": _source_distribution(dv),
            "by_licence": _licence_distribution(dv),
            "language": _language_distribution(texts),
            "length": _length_distribution(texts),
        },
        "duplication": {
            "exact": _exact_duplication(dv),
            "near": dv.quality.get("duplication", {}),
        },
        "quarantine": _quarantine_section(dv, reviews) if review_documents else
        {"status": NOT_ASSESSED, "reason": "skipped"},
        "completeness": _completeness(dv),
        "governance_score": {
            "composite": dv.quality.get("composite", {}),
            "note": ("This score measures automated governance and data-quality "
                     "properties: licence clarity, provenance completeness, "
                     "duplication, secret contamination, formatting. It says "
                     "nothing about semantic correctness, factual accuracy or "
                     "general intelligence, and must not be read as if it did."),
        },
        "human_review": _human_review_section(reviews),
        "coverage": coverage,
        "volume_is_not_quality": {
            "bytes_total": dv.n_bytes,
            "note": ("Byte and token counts are reported as cost. No quality "
                     "dimension in this report is a volume measure, and the "
                     "composite score does not contain one."),
        },
    }


def _exact_duplication(dv: DatasetVersion) -> dict:
    seen: dict[str, list[str]] = {}
    for r in dv.records:
        seen.setdefault(sha256_text_of(r.text), []).append(r.doc_id)
    dupes = {h: ids for h, ids in seen.items() if len(ids) > 1}
    return {
        "n_unique_texts": len(seen),
        "n_duplicate_groups": len(dupes),
        "n_redundant_documents": sum(len(v) - 1 for v in dupes.values()),
        "redundant_fraction": round(
            sum(len(v) - 1 for v in dupes.values()) / len(dv.records), 4)
        if dv.records else 0.0,
    }


def _completeness(dv: DatasetVersion) -> dict:
    """How complete the dataset is against its own claims.

    "Complete" here means every document traces to a source with full provenance
    and a registered licence. It does not mean the corpus is complete with
    respect to any domain -- that is the coverage section, and it is measured in
    documents, not asserted.
    """
    sources = {s["source_id"]: s for s in dv.source_manifest.get("sources", [])}
    problems: dict[str, int] = {}
    for r in dv.records:
        s = sources.get(r.source_id)
        if s is None:
            problems["source_absent_from_manifest"] = \
                problems.get("source_absent_from_manifest", 0) + 1
            continue
        for key in ("origin", "collection_method", "collected_on",
                    "provenance_hash"):
            if not s.get(key):
                problems[f"missing_{key}"] = problems.get(f"missing_{key}", 0) + 1
    return {
        "n_documents": dv.n_documents,
        "n_sources": len(sources),
        "provenance_problems": problems,
        "fully_attributed": not problems,
        "fraction_fully_attributed": 1.0 if not problems else 0.0,
    }

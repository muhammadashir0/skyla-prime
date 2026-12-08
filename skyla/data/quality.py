"""Data quality assessment.

The instruction this module implements: **do not treat raw token count as the
primary measure of dataset quality.** Volume is a cost, not an achievement. A
corpus that is three times larger but is 40% duplicated, drawn from one source
and unlicensed is worse than a smaller one that is clean, diverse and provable.

Nine dimensions, each scored 0..1 and each reported with its method, so a
disagreement is about the method rather than about a missing number:

    language        share of text in the declared primary languages
    diversity       spread across sources and domains (entropy, not count)
    document        per-document quality: length, structure, boilerplate
    duplication     redundant fraction from clustering, inverted
    formatting      parseable and consistent structure, low noise
    completeness    documents that are not fragments or stubs
    source          provenance completeness and licence confidence
    licence         eligibility margin: how much of the corpus is unambiguous
    contamination   inverse of secret / self-reference / report content

Two dimensions have no automatic implementation and say so:

    technical_accuracy  needs a human or an executable oracle
    domain_expertise    needs labelled data this project does not have

Reporting them as `NOT_ASSESSED` is the honest choice. Scoring them from a
heuristic would produce a number that looks like a measurement and is not.

The composite score is a *weighted geometric* mean, not arithmetic. A dataset
with a zero on duplication or contamination should not be rescued by high
marks on length: geometric aggregation punishes a single failure, which is the
intended behaviour for a gate.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum

from . import secrets


class Dimension(str, Enum):
    LANGUAGE = "language"
    DIVERSITY = "diversity"
    DOCUMENT = "document"
    DUPLICATION = "duplication"
    FORMATTING = "formatting"
    COMPLETENESS = "completeness"
    SOURCE = "source"
    LICENCE = "licence"
    CONTAMINATION = "contamination"
    TECHNICAL_ACCURACY = "technical_accuracy"
    DOMAIN_EXPERTISE = "domain_expertise"


# Dimensions that gate a dataset. A corpus can be "good but a bit narrow"; it
# cannot be "good but contaminated".
GATING = (Dimension.DUPLICATION, Dimension.CONTAMINATION, Dimension.LICENCE)


@dataclass
class DimensionScore:
    dimension: Dimension
    score: float | None          # None means NOT_ASSESSED
    method: str
    detail: dict = field(default_factory=dict)

    @property
    def assessed(self) -> bool:
        return self.score is not None

    def as_dict(self) -> dict:
        return {
            "dimension": self.dimension.value,
            "score": None if self.score is None else round(self.score, 4),
            "status": "assessed" if self.assessed else "NOT_ASSESSED",
            "method": self.method,
            "detail": self.detail,
        }


# ---------------------------------------------------------------------------
# language
# ---------------------------------------------------------------------------

# A full language identifier is a model. This is a character-class profile,
# which is enough to answer the question a corpus actually asks: "is this the
# declared language, or did something else get mixed in?"
#
# It is documented as approximate. It cannot distinguish Spanish from
# Portuguese on short text, and it does not try.
_SCRIPT_RANGES = {
    "latin": [(0x0041, 0x024F)],
    "greek": [(0x0370, 0x03FF)],
    "cyrillic": [(0x0400, 0x04FF)],
    "arabic": [(0x0600, 0x06FF)],
    "han": [(0x4E00, 0x9FFF)],
    "hiragana": [(0x3040, 0x309F)],
    "katakana": [(0x30A0, 0x30FF)],
    "hangul": [(0xAC00, 0xD7AF)],
    "devanagari": [(0x0900, 0x097F)],
}


def script_of(ch: str) -> str:
    cp = ord(ch)
    for name, ranges in _SCRIPT_RANGES.items():
        for lo, hi in ranges:
            if lo <= cp <= hi:
                return name
    return "other"


def script_profile(text: str) -> dict[str, float]:
    """Share of alphabetic characters by script."""
    counts: dict[str, int] = {}
    total = 0
    for ch in text:
        if ch.isalpha():
            s = script_of(ch)
            counts[s] = counts.get(s, 0) + 1
            total += 1
    if not total:
        return {}
    return {k: round(v / total, 4) for k, v in sorted(counts.items())}


def language_score(texts: list[str], expected_scripts: tuple[str, ...] = ("latin",)
                   ) -> DimensionScore:
    """Fraction of documents whose dominant script is expected.

    Documents that are pure code (no alphabetic characters or dominated by
    punctuation) are excluded from the denominator rather than counted as
    failures, because scoring a Python file as bad English is not useful.
    """
    ok = 0
    checked = 0
    mixed = 0
    for t in texts:
        prof = script_profile(t)
        if not prof:
            continue
        checked += 1
        top = max(prof, key=prof.get)
        if top in expected_scripts and prof[top] >= 0.85:
            ok += 1
        else:
            mixed += 1
    score = ok / checked if checked else None
    return DimensionScore(
        Dimension.LANGUAGE, score,
        "dominant Unicode script per document; documents must be >=85% one "
        "expected script",
        {"documents_checked": checked, "expected_scripts": list(expected_scripts),
         "off_profile": mixed})


# ---------------------------------------------------------------------------
# diversity
# ---------------------------------------------------------------------------

def shannon(counts: dict[str, int]) -> float:
    total = sum(counts.values())
    if total <= 0 or len(counts) <= 1:
        return 0.0
    return -sum((c / total) * math.log(c / total) for c in counts.values() if c)


def diversity_score(source_counts: dict[str, int],
                    domain_counts: dict[str, int] | None = None
                    ) -> DimensionScore:
    """Normalised entropy over sources, blended with domain spread.

    Entropy, not count. A corpus of 100,000 documents from one repository has a
    diversity score of 0, which is the correct answer and the one a token count
    conceals.
    """
    h_source = shannon(source_counts)
    n_source = len([k for k, v in source_counts.items() if v > 0])
    norm_source = h_source / math.log(n_source) if n_source > 1 else 0.0

    if domain_counts:
        h_dom = shannon(domain_counts)
        n_dom = len([k for k, v in domain_counts.items() if v > 0])
        norm_dom = h_dom / math.log(n_dom) if n_dom > 1 else 0.0
        score = 0.5 * norm_source + 0.5 * norm_dom
        detail = {"source_entropy": round(h_source, 4),
                  "domain_entropy": round(h_dom, 4),
                  "n_sources": n_source, "n_domains": n_dom}
    else:
        score = norm_source
        detail = {"source_entropy": round(h_source, 4), "n_sources": n_source}

    return DimensionScore(
        Dimension.DIVERSITY, score,
        "normalised Shannon entropy over source distribution, optionally "
        "blended with domain distribution",
        detail)


def infer_domains(paths: list[str]) -> dict[str, int]:
    """Cheap domain labelling from path structure.

    Not a classifier. It groups by the first two path components, which for
    this repository separates docs/, tests/unit, tests/security, skyla/deploy
    and so on. Good enough to detect a corpus that has collapsed into one area,
    which is the failure mode that matters.
    """
    counts: dict[str, int] = {}
    for p in paths:
        parts = p.split("/")
        key = "/".join(parts[:2]) if len(parts) > 1 else parts[0]
        counts[key] = counts.get(key, 0) + 1
    return counts


# ---------------------------------------------------------------------------
# per-document quality
# ---------------------------------------------------------------------------

_MIN_WORDS = 30
_MAX_BOILERPLATE_RATIO = 0.5


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text)


def boilerplate_ratio(text: str) -> float:
    """Share of lines that are blank, separators or repeated markers.

    Generated files and vendored dumps are dominated by these. Training on them
    teaches formatting rather than content.
    """
    lines = [ln.strip() for ln in text.split("\n")]
    if not lines:
        return 0.0
    boiler = sum(1 for ln in lines
                 if not ln
                 or set(ln) <= set("-=_*#/| +=>")
                 or ln.startswith(("#!/", "# -*-", "// SPDX", "/*")))
    return boiler / len(lines)


def document_quality(text: str) -> dict:
    """Per-document signals, returned raw rather than pre-scored.

    Raw signals are more useful than a single number here: a reviewer can see
    *why* a document scored badly, and a threshold can be re-tuned without
    recomputing the corpus.
    """
    words = _words(text)
    n_words = len(words)
    lines = text.split("\n")
    non_empty = [ln for ln in lines if ln.strip()]
    unique_words = len({w.lower() for w in words})
    return {
        "n_words": n_words,
        "n_chars": len(text),
        "n_lines": len(lines),
        "mean_line_chars": round(sum(len(ln) for ln in lines) / max(1, len(lines)), 2),
        "boilerplate_ratio": round(boilerplate_ratio(text), 4),
        "type_token_ratio": round(unique_words / n_words, 4) if n_words else 0.0,
        "non_ascii_ratio": round(
            sum(1 for c in text if ord(c) > 127) / max(1, len(text)), 4),
        "replacement_chars": text.count("\ufffd"),
        "too_short": n_words < _MIN_WORDS,
        "mostly_boilerplate": boilerplate_ratio(text) > _MAX_BOILERPLATE_RATIO,
    }


def document_score(texts: list[str]) -> DimensionScore:
    """Fraction of documents that clear the per-document bar."""
    if not texts:
        return DimensionScore(Dimension.DOCUMENT, None, "no documents")
    good = 0
    reasons: dict[str, int] = {}
    for t in texts:
        q = document_quality(t)
        problems = [k for k in ("too_short", "mostly_boilerplate") if q[k]]
        if q["replacement_chars"]:
            problems.append("mojibake")
        if problems:
            for p in problems:
                reasons[p] = reasons.get(p, 0) + 1
        else:
            good += 1
    return DimensionScore(
        Dimension.DOCUMENT, good / len(texts),
        f"documents with >= {_MIN_WORDS} words, <= "
        f"{int(_MAX_BOILERPLATE_RATIO*100)}% boilerplate, no replacement chars",
        {"documents": len(texts), "flagged": reasons})


# ---------------------------------------------------------------------------
# formatting
# ---------------------------------------------------------------------------

def formatting_score(texts: list[str]) -> DimensionScore:
    """Structural regularity: encodable, no NULs, sane line lengths.

    Binary content that survived a text filter, or a file with 4,000-character
    lines, is not a training document. Both are cheap to detect and both were
    present in earlier corpus builds.
    """
    if not texts:
        return DimensionScore(Dimension.FORMATTING, None, "no documents")
    good = 0
    issues: dict[str, int] = {}
    for t in texts:
        bad = []
        if "\x00" in t:
            bad.append("nul_bytes")
        try:
            t.encode("utf-8")
        except UnicodeEncodeError:
            bad.append("unencodable")
        longest = max((len(ln) for ln in t.split("\n")), default=0)
        if longest > 2000:
            bad.append("very_long_line")
        if bad:
            for b in bad:
                issues[b] = issues.get(b, 0) + 1
        else:
            good += 1
    return DimensionScore(
        Dimension.FORMATTING, good / len(texts),
        "UTF-8 encodable, no NUL bytes, longest line <= 2000 chars",
        {"documents": len(texts), "issues": issues})


# ---------------------------------------------------------------------------
# completeness / source / licence / contamination
# ---------------------------------------------------------------------------

def completeness_score(texts: list[str], declared_lengths: dict[int, int] | None = None
                       ) -> DimensionScore:
    """Detects truncated documents.

    Without a declared length, "complete" means "does not end mid-token or
    mid-sentence". With one -- a file whose size was recorded at collection
    time -- truncation is detectable exactly, which is why collection records
    the byte length of every document.
    """
    if not texts:
        return DimensionScore(Dimension.COMPLETENESS, None, "no documents")
    intact = 0
    truncated = 0
    for i, t in enumerate(texts):
        if declared_lengths and i in declared_lengths:
            if len(t.encode()) < declared_lengths[i]:
                truncated += 1
                continue
        stripped = t.rstrip()
        if not stripped:
            truncated += 1
            continue
        # A document ending in the middle of a word with no terminator is
        # suspicious; one ending in a closing bracket, quote or period is not.
        if stripped[-1] not in '.!?)]}>`"\'*|:;,\n-=#/\u2026' and len(stripped) > 200:
            truncated += 1
        else:
            intact += 1
    return DimensionScore(
        Dimension.COMPLETENESS, intact / len(texts),
        "declared byte length satisfied and text does not end mid-token",
        {"documents": len(texts), "suspected_truncation": truncated})


def source_score(source_records: list[dict]) -> DimensionScore:
    """Provenance completeness across contributing sources."""
    if not source_records:
        return DimensionScore(Dimension.SOURCE, None, "no sources")
    complete = 0
    for rec in source_records:
        required = ("source_id", "origin", "licence_id", "collection_method",
                    "collected_on", "provenance_hash", "reviewed_by")
        if all(rec.get(k) for k in required) and rec.get("licence_confidence", 1.0) >= 0.8:
            complete += 1
    return DimensionScore(
        Dimension.SOURCE, complete / len(source_records),
        "every required provenance field present and licence confidence >= 0.8",
        {"sources": len(source_records)})


def licence_score(eligibility: list[dict]) -> DimensionScore:
    """Share of documents under an unambiguous, training-permitted licence.

    A document with an unclear licence is not neutral -- it is a liability, and
    this scores it as a failure rather than excluding it silently.
    """
    if not eligibility:
        return DimensionScore(Dimension.LICENCE, None, "no eligibility records")
    clear = sum(1 for e in eligibility
                if e.get("eligible") and not e.get("requires_review"))
    return DimensionScore(
        Dimension.LICENCE, clear / len(eligibility),
        "documents whose licence is training-eligible and not flagged for review",
        {"documents": len(eligibility), "unclear": len(eligibility) - clear})


def contamination_score(texts: list[str], scan_results: list[secrets.ScanResult],
                        protected_hits: int = 0) -> DimensionScore:
    """Inverse of secret, self-reference and protected-set contamination.

    This is the dimension Milestone 4 failed on. It is scored, it gates, and a
    non-zero protected-set hit drives it to zero outright -- not "reduced".
    """
    if not texts:
        return DimensionScore(Dimension.CONTAMINATION, None, "no documents")
    if protected_hits:
        return DimensionScore(
            Dimension.CONTAMINATION, 0.0,
            "any protected evaluation document in the corpus is disqualifying",
            {"protected_hits": protected_hits})
    blocked = sum(1 for r in scan_results if r.blocked)
    review = sum(1 for r in scan_results if r.needs_review and not r.blocked)
    n = len(texts)
    # A review finding is a fraction of a failure: it must be triaged, but it is
    # not proof of contamination. A block finding is all the way there.
    score = 1.0 - (blocked / n) - (0.25 * review / n)
    return DimensionScore(
        Dimension.CONTAMINATION, max(0.0, score),
        "1 - blocked_fraction - 0.25*review_fraction; any protected-set hit "
        "forces zero",
        {"documents": n, "blocked": blocked, "review": review,
         "protected_hits": protected_hits})


# ---------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------

# Weights sum to 1 over the assessed dimensions. Duplication, contamination and
# licence carry the most weight because they are the ones that make a dataset
# unusable rather than merely mediocre.
WEIGHTS: dict[Dimension, float] = {
    Dimension.LANGUAGE: 0.08,
    Dimension.DIVERSITY: 0.12,
    Dimension.DOCUMENT: 0.12,
    Dimension.DUPLICATION: 0.16,
    Dimension.FORMATTING: 0.06,
    Dimension.COMPLETENESS: 0.08,
    Dimension.SOURCE: 0.08,
    Dimension.LICENCE: 0.15,
    Dimension.CONTAMINATION: 0.15,
}


def composite(scores: list[DimensionScore]) -> dict:
    """Weighted geometric mean over the assessed dimensions.

    Geometric, not arithmetic: a dataset with a zero on any gating dimension is
    zero, regardless of how well it scores elsewhere. That is what "gating"
    has to mean to be worth writing down.
    """
    assessed = [s for s in scores if s.assessed and s.dimension in WEIGHTS]
    if not assessed:
        return {"score": None, "status": "NOT_ASSESSED",
                "weights": {k.value: v for k, v in WEIGHTS.items()}}

    total_w = sum(WEIGHTS[s.dimension] for s in assessed)
    if any(s.score == 0.0 for s in assessed if s.dimension in GATING):
        gate = min(assessed, key=lambda s: s.score if s.dimension in GATING else 1)
        return {
            "score": 0.0,
            "status": "FAILED_GATE",
            "failed_dimension": gate.dimension.value,
            "weights": {k.value: v for k, v in WEIGHTS.items()},
        }
    # Floor at 1e-4 so a single near-zero dimension does not make the product
    # underflow to exactly zero and hide the other scores.
    prod = 1.0
    for s in assessed:
        prod *= max(s.score, 1e-4) ** (WEIGHTS[s.dimension] / total_w)
    return {
        "score": round(prod, 4),
        "status": "SCORED",
        "method": "weighted geometric mean over assessed dimensions",
        "weights": {k.value: v for k, v in WEIGHTS.items()},
        "assessed": [s.dimension.value for s in assessed],
        "not_assessed": [s.dimension.value for s in scores if not s.assessed],
    }

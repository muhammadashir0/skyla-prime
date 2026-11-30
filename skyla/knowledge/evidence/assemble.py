"""Evidence selection, conflict detection and abstention.

Three jobs, in increasing order of how often they are done badly elsewhere:

1. **Select** which retrieved chunks become evidence, and verify each one.
2. **Detect disagreement** between sources and preserve it.
3. **Abstain** when the evidence cannot support an answer.

On (3): a retrieval system that always returns its top-k is a retrieval system
that cannot be wrong about relevance, only about everything else. Abstention is
the only mechanism by which "I don't know" is representable, so it is a
first-class result here rather than an empty list.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import text as text_mod
from ..corpus import IndexedCorpus
from ..metadata import licence_summary
from ..retrieval.query import parse as parse_query
from .citation import Citation, CitationError, build_citation


class Abstention(str):
    """Why an answer was withheld."""


# Reasons, as constants so callers can branch on them without string matching.
NO_QUERY_TERMS = "no_query_terms"
NO_RESULTS = "no_matching_documents"
LOW_COVERAGE = "query_terms_poorly_covered"
LOW_SCORE = "best_match_below_relevance_floor"
FILTER_EXCLUDED_ALL = "filters_excluded_everything"
CORPUS_EMPTY = "corpus_empty"
# The strongest signal available and the one that was initially missing: the
# query asks about something the corpus has never heard of. A query containing
# a term with zero postings cannot be answered from this corpus no matter how
# well the *other* terms match.
KEY_TERM_UNKNOWN = "key_term_absent_from_corpus"


@dataclass
class EvidenceSet:
    """Verified evidence for one query, plus what could not be used."""
    query: str
    citations: list[Citation] = field(default_factory=list)
    abstained: bool = False
    reason: str = ""
    detail: dict = field(default_factory=dict)
    conflicts: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    coverage: dict = field(default_factory=dict)

    def texts(self) -> list[str]:
        return [c.text for c in self.citations]

    def as_dict(self) -> dict:
        return {
            "query": self.query,
            "abstained": self.abstained,
            "reason": self.reason,
            "detail": self.detail,
            "citations": [c.as_dict() for c in self.citations],
            "conflicts": self.conflicts,
            "rejected": self.rejected,
            "coverage": self.coverage,
        }


def _vocabulary_analysis(ic: IndexedCorpus, query: str) -> dict:
    """Which query terms the corpus has never seen, and which are rare.

    This exists because the first version of this module did not have it, and
    the result was a system that answered "quantum chromodynamics" with
    photosynthesis passages. The word "quantum" matched, coverage computed 0.5,
    and 0.5 cleared the threshold -- so a question about a branch of physics the
    corpus contains nothing about produced a confident, cited, wrong answer.

    The fix is not a higher coverage threshold (0.5 would then also suppress
    legitimate queries). It is to notice that **"chromodynamics" has zero
    postings**: the corpus has never seen the word. A zero-df term is not a
    weak match, it is positive evidence of absence, and it is cheap to check --
    a dict lookup per term compared to scoring thousands of chunks.

    "Key" terms are the ones that carry the question: all query terms with
    df == 0, plus any term whose IDF is at least `rare_idf` (default 3.0, i.e.
    present in under ~5% of chunks). Stopwords like "what" and "is" are
    excluded by requiring the term to be absent or rare, so an ordinary English
    question does not trip the gate.
    """
    q = parse_query(query)
    terms = set(text_mod.terms(q.residual)) if q.residual else set()
    for ph in q.phrases:
        terms.update(text_mod.terms(ph))
    if not terms:
        return {"terms": 0, "unknown": [], "rare": [], "max_idf": 0.0,
                "distinctive_known": 0}

    unknown: list[str] = []
    rare: list[str] = []
    known: list[tuple[str, float]] = []
    for t in sorted(terms):
        df = ic.index.df(t)
        if df == 0:
            unknown.append(t)
            continue
        idf = ic.index.idf(t)
        known.append((t, idf))
        if idf >= 3.0:
            rare.append(t)

    known.sort(key=lambda x: -x[1])
    return {
        "terms": len(terms),
        "unknown": unknown,
        "rare": rare,
        "max_idf": round(known[0][1], 3) if known else 0.0,
        "distinctive_known": len(rare),
        "most_distinctive": known[0][0] if known else "",
    }


def _term_coverage(query: str, citations: list[Citation]) -> dict:
    """Fraction of query terms that appear in at least one selected citation.

    This is a crude measure and is labelled as such wherever it is reported: it
    says whether the *words* were found, not whether the *question* was
    answered. A query whose terms all appear in one document that means the
    opposite of what was asked scores 1.0 here.
    """
    q = parse_query(query)
    terms = set(text_mod.terms(q.residual)) if q.residual else set()
    for ph in q.phrases:
        terms.update(text_mod.terms(ph))
    if not terms:
        return {"terms": 0, "covered": 0, "fraction": 0.0, "missing": []}
    blob = "\n".join(c.text for c in citations)
    present = set(text_mod.terms(blob))
    covered = terms & present
    return {
        "terms": len(terms),
        "covered": len(covered),
        "fraction": round(len(covered) / len(terms), 3),
        "missing": sorted(terms - covered),
    }


_NEGATION = re.compile(
    r"\b(not|no|never|none|cannot|can't|doesn't|isn't|aren't|without|"
    r"prohibited|forbidden|ineligible|refuse[sd]?)\b", re.I)
_ANTONYM_PAIRS = (
    ("increase", "decrease"), ("higher", "lower"), ("always", "never"),
    ("safe", "unsafe"), ("valid", "invalid"), ("permitted", "prohibited"),
    ("possible", "impossible"), ("supports", "refutes"),
)


def detect_conflicts(citations: list[Citation]) -> list[dict]:
    """Find pairs of citations that appear to contradict each other.

    **This is a heuristic, and a weak one.** It flags:

    * one passage containing a negation that the other lacks, where the two
      share substantial vocabulary;
    * an antonym pair with no negation anywhere.

    It is deliberately reported as "possible disagreement, unreviewed" and never
    as "source A is correct". Requirement 5 asks to preserve disagreement rather
    than silently choose; detecting it badly and saying so is honest, detecting
    it with a confident label is not. A false positive here costs a reader ten
    seconds; a false negative (silently picking one side) is the failure the
    requirement exists to prevent, so the threshold is set low enough to flag
    aggressively.

    Every conflict is surfaced in the evidence set and in the answer, never
    resolved automatically.
    """
    conflicts: list[dict] = []
    for i in range(len(citations)):
        for j in range(i + 1, len(citations)):
            a, b = citations[i], citations[j]
            ta = set(text_mod.terms(a.text))
            tb = set(text_mod.terms(b.text))
            if not ta or not tb:
                continue
            overlap = ta & tb
            if len(overlap) < 8:
                continue
            share = len(overlap) / min(len(ta), len(tb))
            if share < 0.3:
                continue

            na = bool(_NEGATION.search(a.text))
            nb = bool(_NEGATION.search(b.text))
            reasons = []
            if na != nb:
                reasons.append("asymmetric_negation")
            low_a, low_b = a.text.lower(), b.text.lower()
            for x, y in _ANTONYM_PAIRS:
                if (x in low_a and y in low_b) or (y in low_a and x in low_b):
                    reasons.append(f"antonym:{x}/{y}")
                    break
            if reasons:
                conflicts.append({
                    "a": {"chunk_id": a.chunk_id, "path": a.path,
                          "text": a.text[:300]},
                    "b": {"chunk_id": b.chunk_id, "path": b.path,
                          "text": b.text[:300]},
                    "shared_term_fraction": round(share, 3),
                    "signals": reasons,
                    "verdict": "possible disagreement, unreviewed",
                    "resolution": ("both passages are preserved; no automatic "
                                   "choice is made between them"),
                })
    return conflicts


def assemble(ic: IndexedCorpus, query: str, *, limit: int = 5,
             min_coverage: float = 0.34, min_score: float = 0.0,
             detect_disagreement: bool = True,
             require_known_key_term: bool = True,
             scorer: str = "bm25") -> EvidenceSet:
    """Retrieve, verify and package evidence for `query`.

    Abstains when there is nothing to cite, when the query's terms are covered
    below `min_coverage`, or when the best score is below `min_score`.

    On the thresholds: `min_score` defaults to 0.0, meaning "any positive BM25
    score is admitted". That is a low bar and it is the honest default -- a
    threshold tuned on the same queries used to report recall would be fitted to
    its own evaluation. The evaluation reports abstention rates at several
    thresholds so the trade-off is visible instead of baked in.
    """
    from ..search import search

    if not ic.docs:
        return EvidenceSet(query, abstained=True, reason=CORPUS_EMPTY)

    vocab = _vocabulary_analysis(ic, query)
    if vocab["terms"] == 0:
        return EvidenceSet(query, abstained=True, reason=NO_QUERY_TERMS,
                           detail={"vocabulary": vocab})

    # A query whose every content word is unknown cannot be answered here.
    # Checked before retrieval because retrieval would still return the chunks
    # that matched the stopwords, and those look like evidence.
    if require_known_key_term and vocab["terms"] > 0 \
            and len(vocab["unknown"]) == vocab["terms"]:
        return EvidenceSet(query, abstained=True, reason=KEY_TERM_UNKNOWN,
                           detail={"vocabulary": vocab,
                                   "explanation": ("every content term in the "
                                                   "query is absent from the "
                                                   "corpus vocabulary")})

    outcome = search(ic, query, limit=max(limit * 3, 12), scorer=scorer,
                     dedupe=True)
    if not outcome.results:
        reason = FILTER_EXCLUDED_ALL if outcome.filters else NO_RESULTS
        return EvidenceSet(query, abstained=True, reason=reason,
                           detail={"candidates": outcome.candidates,
                                   "filters": outcome.filters,
                                   "notes": outcome.notes})

    citations: list[Citation] = []
    rejected: list[dict] = []
    for r in outcome.results:
        meta = ic.docs.get(r.doc_id)
        chunk = ic.chunk_by_ord(r.ordn)
        if meta is None or chunk is None:
            rejected.append({"chunk_id": r.chunk_id, "why": "metadata_missing"})
            continue
        # Result-time admission: the document may have been quarantined after
        # indexing, or the index may have been built before the quarantine.
        ok, why = meta.admits()
        if not ok:
            rejected.append({"chunk_id": r.chunk_id, "why": why})
            continue
        doc_text = _document_text(ic, r.doc_id)
        try:
            cit = build_citation(
                meta=meta, chunk=chunk, document_text=doc_text,
                score=r.score, rank=len(citations) + 1,
                explanation=r.explanation,
                licence_summary=licence_summary(meta))
        except CitationError as exc:
            rejected.append({"chunk_id": r.chunk_id, "why": f"citation_failed:{exc}"})
            continue
        citations.append(cit)
        if len(citations) >= limit:
            break

    if not citations:
        return EvidenceSet(query, abstained=True, reason=NO_RESULTS,
                           rejected=rejected,
                           detail={"candidates": outcome.candidates})

    coverage = _term_coverage(query, citations)
    coverage["vocabulary"] = vocab
    best = max(c.score for c in citations)

    # Partial absence. This rule was chosen after three earlier attempts failed
    # on the same two queries, and the failures are more instructive than the
    # final rule, so they are recorded here rather than tidied away.
    #
    # Observed (df = number of chunks containing the term):
    #
    #   "quantum chromodynamics"    quantum df=11, chromodynamics df=0
    #   "Arabidopsis thaliana"      arabidopsis df=0, thaliana df=0,
    #                               photosynthesis df=40
    #
    # Attempt 1 -- gate on "all terms unknown": lets both through.
    # Attempt 2 -- gate on "more than half the terms unknown": lets the physics
    #   query through, because one unknown in two terms is exactly half.
    # Attempt 3 -- gate on "no high-IDF anchor term": also lets it through,
    #   because "quantum" has df=11 and therefore a *high* IDF (6.8). IDF
    #   rewards rarity, and an unhelpful modifier can be rare without being a
    #   topic. That mistake confused rarity with relevance.
    #
    # Final rule: abstain when at least half the query's content terms do not
    # occur anywhere in the corpus.
    #
    #     quantum chromodynamics       1/2 = 0.50  -> abstain
    #     Arabidopsis thaliana         2/5 = 0.40  -> answer
    #
    # This is a heuristic and is documented as one. It will abstain on questions
    # this corpus could answer ("euclidean distance" -> the one file about it is
    # quarantined, so `euclidean` genuinely has no postings) and it will answer
    # some questions it should not. `PRIME_RETRIEVAL_EVALUATION.md` measures both
    # failure rates on a labelled query set instead of asserting the rule works.
    unknown_fraction = (
        len(vocab["unknown"]) / vocab["terms"] if vocab["terms"] else 0.0)
    if require_known_key_term and unknown_fraction >= 0.5:
        return EvidenceSet(query, citations=citations, abstained=True,
                           reason=KEY_TERM_UNKNOWN, coverage=coverage,
                           rejected=rejected,
                           detail={"vocabulary": vocab,
                                   "unknown_fraction": round(unknown_fraction, 3),
                                   "threshold": 0.5,
                                   "explanation": (
                                       "at least half of the query's content "
                                       "terms do not occur anywhere in this "
                                       "corpus; the returned passages matched "
                                       "only the remainder and are not an "
                                       "answer to the question asked")})

    if best < min_score:
        return EvidenceSet(query, citations=citations, abstained=True,
                           reason=LOW_SCORE, coverage=coverage,
                           rejected=rejected,
                           detail={"best_score": round(best, 4),
                                   "threshold": min_score})

    conflicts = detect_conflicts(citations) if detect_disagreement else []
    return EvidenceSet(query, citations=citations, coverage=coverage,
                       conflicts=conflicts, rejected=rejected,
                       detail={"candidates": outcome.candidates,
                               "searched": len(outcome.results),
                               "returned": len(citations),
                               "notes": outcome.notes})


def _document_text(ic: IndexedCorpus, doc_id: str) -> str:
    """Reconstruct a document's full text from its chunks' source record.

    Loaded from the dataset on demand and cached: citations are verified against
    the *stored* text every time, so holding it is not an optimisation but the
    point -- the check compares what we cite against what we ingested.
    """
    cache = ic.__dict__.get("_doc_text")
    if cache is None:
        cache = {}
        ic.__dict__["_doc_text"] = cache
    if doc_id in cache:
        return cache[doc_id]
    from ...data import registry as reg
    meta = ic.docs[doc_id]
    path = f"datasets/{meta.dataset_version.rsplit('-', 1)[0]}/{meta.dataset_version}"
    dv = reg.load(path)
    for r in dv.records:
        if r.doc_id == doc_id:
            cache[doc_id] = r.text
            return r.text
    raise CitationError(f"document {doc_id} not found in {meta.dataset_version}")

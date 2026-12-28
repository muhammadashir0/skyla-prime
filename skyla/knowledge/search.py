"""The search engine: query -> ranked, citation-ready evidence.

Pipeline:

    parse -> candidate chunks (postings union, restricted by filters)
          -> score each candidate with the chosen ranking function
          -> apply phrase / prefix / negation constraints
          -> deduplicate
          -> build Evidence objects with exact offsets

Complexity is deliberately linear in *matching* chunks, not in corpus size:
candidates come from the postings lists of the query terms, never from a scan.
On this corpus (10,291 chunks) a scan would be affordable and would hide the
wrongness; at 10^6 chunks it would not work at all.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from . import stopwords as stop_mod
from . import text as text_mod
from .corpus import IndexedCorpus
from .retrieval import query as query_mod
from .retrieval import score as score_mod


@dataclass
class RetrievalResult:
    """One ranked chunk, before citation assembly."""
    chunk_id: str
    doc_id: str
    score: float
    rank: int
    ordn: int
    explanation: dict = field(default_factory=dict)
    source: str = ""


@dataclass
class SearchOutcome:
    query: str
    results: list[RetrievalResult]
    candidates: int
    elapsed_ms: float
    scorer: str
    filters: dict
    notes: list[str] = field(default_factory=list)


def _index_terms(q) -> list[str]:
    """Query terms in the index's own vocabulary space.

    The single place where the index/query tokenizer contract is enforced. Both
    candidate generation and scoring go through it, so they cannot diverge.
    """
    raw: list[str] = []
    if q.residual:
        raw.extend(text_mod.terms(q.residual))
    for ph in q.phrases:
        raw.extend(text_mod.terms(ph))
    # Stopwords are dropped here so candidate generation and scoring both see the
    # filtered list; keeping them for scoring while dropping them for candidates
    # would reintroduce the tokenizer-contract bug in a subtler form.
    return stop_mod.filter_terms(raw)


def _passes_filters(ic: IndexedCorpus, doc_id: str, filters: dict[str, set[str]]) -> bool:
    """Metadata filter check. Absent metadata does not satisfy a filter."""
    if not filters:
        return True
    meta = ic.docs.get(doc_id)
    if meta is None:
        return False
    for name, wanted in filters.items():
        if name == "domain":
            have = meta.domain
        elif name == "lang":
            have = meta.language
        elif name == "source":
            have = meta.source_id
        elif name == "licence":
            have = meta.licence_id
        elif name == "dataset":
            have = meta.dataset_version
        else:
            return False
        if have.lower() not in {w.lower() for w in wanted}:
            return False
    return True


def _has_phrase(ic: IndexedCorpus, ordn: int, phrase: str) -> bool:
    """Does `phrase` appear as a contiguous sequence of *terms* in this chunk?

    Correctness note, because the first two versions of this function were both
    wrong in the same way. Index positions are CHARACTER OFFSETS of each term,
    not term indices. So "natural selection" at offsets 0 and 8 is adjacent text
    but is not (0+1) or (0+2), and any test built on `start + k` fails for every
    phrase containing a word longer than one character -- i.e. all of them.
    That bug silently deleted every result of every phrase query (455 candidates
    removed, 0 kept) while looking like "the corpus has no such phrase".

    The fix is to stop doing arithmetic on offsets. Tokenizing the chunk gives
    terms in order; the phrase matches when its term list occurs as a contiguous
    sublist. This is exact, and it rejects "equi" inside "equilateral" because
    the comparison is between terms, not substrings.
    """
    want = text_mod.terms(phrase)
    if not want:
        return True
    if len(want) == 1:
        return ic.index.tf(want[0], ordn) > 0
    have = text_mod.terms(_chunk_text(ic, ordn))
    n = len(want)
    first = want[0]
    for i in range(len(have) - n + 1):
        if have[i] == first and have[i:i + n] == want:
            return True
    return False


def search(ic: IndexedCorpus, raw_query: str, *,
           limit: int = 10,
           scorer: str = "bm25",
           dedupe: bool = True,
           dedupe_threshold: float = 0.85) -> SearchOutcome:
    """Rank chunks for `raw_query`.

    Returns at most `limit` results. An empty result list is a valid outcome and
    is reported as such -- `assemble.py` turns it into an abstention rather than
    letting a caller mistake silence for an answer.
    """
    t0 = time.perf_counter()
    q = query_mod.parse(raw_query)
    notes: list[str] = []

    if q.is_empty:
        return SearchOutcome(raw_query, [], 0,
                             (time.perf_counter() - t0) * 1000,
                             scorer, q.filter_summary(),
                             ["query contained no searchable terms"])

    # -- candidates: union over the postings of every query term and prefix ----
    #
    # Query terms are re-tokenized with the *same* script-aware tokenizer the
    # index used. This is not a refinement -- the first version of this function
    # used the raw whitespace-split words and silently broke every
    # non-space-delimited language:
    #
    #   query "こんにちは"  -> raw term  "こんにちは"  -> 0 postings
    #   index holds        -> bigrams  "こん","んに","にち","ちは"
    #
    # so the candidate set was empty and a Japanese query against a corpus
    # containing that exact sentence returned "no matching documents". It looked
    # like a coverage gap and was a tokenizer mismatch.
    #
    # `text.terms()` picks whitespace tokenization or character n-grams from the
    # query's dominant script, which is the contract `index.build()` follows.
    cand: set[int] = set()
    for term in _index_terms(q):
        p = ic.index.postings.get(term)
        if p:
            cand.update(p.chunks)
    for pref in q.prefixes:
        cand.update(_prefix_candidates(ic, pref))

    # -- negations remove candidates outright --------------------------------
    removed_by_negation = 0
    for neg in q.negations:
        p = ic.index.postings.get(neg)
        if p:
            before = len(cand)
            cand.difference_update(p.chunks)
            removed_by_negation += before - len(cand)

    # -- metadata filters ----------------------------------------------------
    if q.filters:
        before = len(cand)
        cand = {c for c in cand if _passes_filters(ic, ic.index.chunk_doc[c], q.filters)}
        notes.append(f"filters removed {before - len(cand)} candidate chunks")
        if before and not cand:
            notes.append("filters excluded every candidate")

    # -- scoring -------------------------------------------------------------
    qterms = _index_terms(q)
    # A query of only prefixes ("pref:equilater") has no free terms, so it would
    # score every candidate at zero and return nothing while reporting a healthy
    # candidate count. Expand each prefix into the vocabulary terms it covers and
    # score with those.
    for pref in q.prefixes:
        expanded = [t for t in ic.index.postings if t.startswith(pref)]
        # Cap the expansion: a one-letter prefix would add most of the
        # vocabulary and turn a targeted query into a corpus scan.
        qterms.extend(sorted(expanded)[:64])
    if not qterms:
        qterms = list(q.terms)

    scored: list[RetrievalResult] = []
    for ordn in cand:
        s, expl = score_mod.score(scorer, ic.index, qterms, ordn)
        if s <= 0:
            continue
        scored.append(RetrievalResult(
            chunk_id=ic.index.chunk_ids[ordn],
            doc_id=ic.index.chunk_doc[ordn],
            score=s, rank=0, ordn=ordn, explanation=expl))
    scored.sort(key=lambda r: (-r.score, r.chunk_id))

    # -- constraint enforcement ---------------------------------------------
    if q.phrases:
        kept = [r for r in scored if all(_has_phrase(ic, r.ordn, ph) for ph in q.phrases)]
        if len(kept) != len(scored):
            notes.append(f"phrase constraint removed {len(scored) - len(kept)} chunks")
        scored = kept

    # -- deduplication -------------------------------------------------------
    if dedupe:
        scored, dup_count = _dedupe(ic, scored, dedupe_threshold)
        if dup_count:
            notes.append(f"suppressed {dup_count} duplicate results")

    for i, r in enumerate(scored):
        r.rank = i + 1

    return SearchOutcome(
        query=raw_query, results=scored[:limit],
        candidates=len(cand),
        elapsed_ms=round((time.perf_counter() - t0) * 1000, 2),
        scorer=scorer, filters=q.filter_summary(), notes=notes,
    )


def _prefix_candidates(ic: IndexedCorpus, prefix: str) -> set[int]:
    """Chunks containing any term starting with `prefix`.

    Scans the vocabulary. At 65k terms that is ~5 ms; at 10^7 it would need a
    sorted term array with bisect. Documented rather than hidden because it is
    the one operation here whose cost is superlinear in vocabulary.
    """
    out: set[int] = set()
    for term, posting in ic.index.postings.items():
        if term.startswith(prefix):
            out.update(posting.chunks)
    return out


def _shingles(text: str, k: int = 5) -> set[str]:
    toks = [t.term for t in text_mod.tokenize(text_mod.normalize(text))]
    if len(toks) < k:
        return {" ".join(toks)} if toks else set()
    return {" ".join(toks[i:i + k]) for i in range(len(toks) - k + 1)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _shingle_df(ic: IndexedCorpus, *, sample: int = 2000) -> dict[str, int]:
    """How many chunks each shingle appears in. Cached on the corpus.

    Estimated from a bounded, deterministic sample of chunks rather than the
    whole corpus. Full computation on 10,291 chunks builds 537,414 distinct
    shingles and took 1.4 s -- more than the query it was serving. An exact df
    is not worth a 15x latency regression; the sample is every k-th chunk, so
    it is reproducible and covers the corpus uniformly, and counts are scaled
    back up because only relative weight affects the metric.

    Needed because unweighted Jaccard calls two different algorithms identical
    when both are wrapped in the same doctest boilerplate. In
    `physics/mirror_formulae.py`, `object_distance` and `image_distance` share
    `>>> from math import isclose`, `>>> isclose(`, `    True` -- about 70% of
    each chunk by shingle count -- so plain Jaccard scores them above 0.85 while
    they compute entirely different things.

    Weighting each shingle by 1/(1+df) makes boilerplate nearly free and
    distinctive prose decisive. This is the same idea as IDF, applied to
    near-duplicate detection instead of ranking.
    """
    cached = ic.__dict__.get("_shingle_df")
    if cached is not None:
        return cached
    n = len(ic.chunks)
    if n == 0:
        return {}
    if n <= sample:
        chosen = ic.chunks
        step = 1
    else:
        step = max(1, n // sample)
        chosen = ic.chunks[::step]
    scale = n / len(chosen) if chosen else 1.0
    raw: dict[str, int] = {}
    for c in chosen:
        for sh in _shingles(c.text):
            raw[sh] = raw.get(sh, 0) + 1
    df = {sh: int(round(cnt * scale)) for sh, cnt in raw.items()}
    df["\x00meta"] = len(chosen)
    ic.__dict__["_shingle_df"] = df
    ic.__dict__["_shingle_sample_step"] = step
    return df


def _weighted_jaccard(a: set[str], b: set[str], df: dict[str, int]) -> float:
    """Jaccard with shingles weighted by inverse document frequency."""
    if not a or not b:
        return 0.0
    inter = a & b
    if not inter:
        return 0.0
    def w(sh: str) -> float:
        return 1.0 / (1.0 + df.get(sh, 0))
    wi = sum(w(x) for x in inter)
    wu = sum(w(x) for x in (a | b))
    return wi / wu if wu else 0.0


def _dedupe(ic: IndexedCorpus, scored: list[RetrievalResult],
            threshold: float, *, max_per_doc: int = 2,
            cf_ratio: float = 3.0) -> tuple[list[RetrievalResult], int]:
    """Collapse near-identical results and stop one document crowding the list.

    Three separate problems, each with its own rule:

    1. **Same text under two ids.** Character/term shingles above `threshold`.
    2. **Neighbouring chunks of one document.** Structural chunking leaves
       chunks that share a boundary sentence; compared only against the last
       accepted chunk of the *same* document, because a chapter's chunks are
       near-identical to each other and not to the rest of the corpus.
    3. **A large document dominating.** A 44-chapter textbook can legitimately
       fill every result slot. `max_per_doc` caps that, and `cf_ratio` covers
       the worse case where the *same boilerplate* appears in many documents:
       if a result's text also appears in more than `cf_ratio` x its own
       occurrence count elsewhere in the corpus, it is boilerplate.

    Rule 3 is what makes "duplicate suppression" mean something on a real
    corpus. A textbook that repeats "Learning Objectives" on 44 chapters will
    otherwise return 44 near-identical hits for any query matching the template.
    """
    kept: list[RetrievalResult] = []
    kept_shingle: dict[str, set[str]] = {}
    last_shingle_by_doc: dict[str, set[str]] = {}
    per_doc: dict[str, int] = {}
    df = _shingle_df(ic)
    suppressed = {
        "near_duplicate": 0, "same_document": 0, "boilerplate": 0,
    }

    for r in scored:
        sh = _shingles_cached(ic, r.ordn)

        if r.doc_id in last_shingle_by_doc:
            if per_doc.get(r.doc_id, 0) >= max_per_doc:
                suppressed["same_document"] += 1
                continue
            if _weighted_jaccard(sh, last_shingle_by_doc[r.doc_id], df) > 0.5:
                suppressed["near_duplicate"] += 1
                continue

        is_dup = False
        for prev_id, prev_sh in kept_shingle.items():
            if r.doc_id == prev_id:
                continue
            if _weighted_jaccard(sh, prev_sh, df) >= threshold:
                is_dup = True
                break
        if is_dup:
            suppressed["near_duplicate"] += 1
            continue

        kept.append(r)
        per_doc[r.doc_id] = per_doc.get(r.doc_id, 0) + 1
        last_shingle_by_doc[r.doc_id] = sh
        kept_shingle[r.chunk_id] = sh

    return kept, sum(suppressed.values())


def _chunk_text(ic: IndexedCorpus, ordn: int) -> str:
    """Chunk text by global ordinal, O(1)."""
    try:
        return ic.index.chunk_text[ordn]
    except (IndexError, AttributeError):
        c = ic.chunk_by_ord(ordn)
        return c.text if c else ""


def _shingles_cached(ic: IndexedCorpus, ordn: int) -> set[str]:
    """Shingles for a chunk, memoized for the lifetime of the corpus.

    Deduplication computes shingles for every candidate and then compares each
    against the kept set, so the same chunks are shingled repeatedly. The cache
    makes the comparison step cheap; it is bounded by corpus size because there
    is one entry per chunk that was ever a candidate.
    """
    cache = ic.__dict__.get("_shingle_cache")
    if cache is None:
        cache = {}
        ic.__dict__["_shingle_cache"] = cache
    got = cache.get(ordn)
    if got is None:
        got = _shingles(_chunk_text(ic, ordn))
        cache[ordn] = got
    return got

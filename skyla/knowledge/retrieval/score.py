"""Ranking functions, implemented separately so they can be compared.

Four scorers, each honest about what it does:

* `bm25`   -- Robertson/Sparck-Jones with length normalization. The default.
* `tfidf`  -- cosine-normalized TF-IDF. Included because it is the baseline
              everyone expects, and because on short chunks it often *beats*
              BM25 -- a claim the evaluation tests rather than assumes.
* `exact`  -- count of query terms present, no weighting. The floor. If a
              clever scorer does not beat this, it is not earning its keep.
* `phrase` -- BM25 plus a bonus for query terms appearing adjacently.

Why no learned/probabilistic re-ranker: there is no labelled training set of
relevance judgements, so any learned weights would be fit to nothing and would
be indistinguishable from hand-tuned constants presented as a model.

All scorers return `(score, explanation)`. The explanation is not decoration --
requirement 4 demands a ranking explanation, and reconstructing one after the
fact from a score is not possible.
"""
from __future__ import annotations

import math

from .. import text as text_mod
from .index import InvertedIndex

SCORERS = ("bm25", "tfidf", "exact", "phrase")


def query_terms(query: str, *, ngram: int = 2) -> list[str]:
    """Query side of the tokenizer contract, identical to the index side.

    Duplicated term occurrences are preserved (they carry TF information) but
    reported separately so `exact` can count unique terms.
    """
    return text_mod.terms(query, ngram=ngram)


def _tf_table(index: InvertedIndex, terms: list[str], ordn: int) -> dict[str, int]:
    """Term frequency of each query term in one chunk."""
    out: dict[str, int] = {}
    for t in terms:
        if t in out:
            continue
        n = index.tf(t, ordn)
        if n:
            out[t] = n
    return out


def bm25(index: InvertedIndex, terms: list[str], ordn: int, *,
         k1: float = 1.2, b: float = 0.75) -> tuple[float, dict]:
    """Okapi BM25.

    k1=1.2, b=0.75 are the standard defaults and are *not* tuned on the
    evaluation set -- tuning them there would make the reported numbers a
    property of the benchmark rather than of the method. The evaluation does
    report a sensitivity check over a small grid so the reader can see how much
    the choice matters.
    """
    tf = _tf_table(index, terms, ordn)
    if not tf:
        return 0.0, {"matched_terms": 0}
    dl = index.chunk_lens[ordn] or 1
    avg = index.avg_len or 1.0
    score = 0.0
    contrib: dict[str, float] = {}
    for t, f in tf.items():
        idf = index.idf(t)
        denom = f + k1 * (1 - b + b * dl / avg)
        c = idf * (f * (k1 + 1)) / denom
        contrib[t] = round(c, 4)
        score += c
    return score, {"matched_terms": len(tf), "term_scores": contrib,
                   "doc_len": dl, "avg_len": round(avg, 1)}


def tfidf(index: InvertedIndex, terms: list[str], ordn: int) -> tuple[float, dict]:
    """Cosine-normalized TF-IDF over the query.

    Uses raw TF (not 1+log) and the same IDF as BM25 so the two differ only in
    length normalization and saturation -- which is the comparison worth making.
    """
    tf = _tf_table(index, terms, ordn)
    if not tf:
        return 0.0, {"matched_terms": 0}
    dl = index.chunk_lens[ordn] or 1
    dot = 0.0
    qnorm = 0.0
    contrib: dict[str, float] = {}
    for t, f in tf.items():
        w = index.idf(t) * f
        dot += w
        contrib[t] = round(w, 4)
    for t in set(terms):
        qnorm += index.idf(t) ** 2
    # Chunk vector norm approximated by sum of squared idf*count over the chunk.
    # Computing it exactly means a pass over every term in the chunk, which at
    # 454 documents is affordable and is what the evaluation uses; the cached
    # form is what retrieval uses.
    cnorm = index.chunk_norm(ordn) if hasattr(index, "chunk_norm") else 1.0
    denom = math.sqrt(qnorm) * (cnorm or 1.0)
    score = dot / denom if denom else 0.0
    return score, {"matched_terms": len(tf), "term_scores": contrib,
                   "cosine": True}


def exact(index: InvertedIndex, terms: list[str], ordn: int) -> tuple[float, dict]:
    """Unweighted count of distinct query terms present. The floor baseline."""
    tf = _tf_table(index, terms, ordn)
    return float(len(tf)), {"matched_terms": len(tf)}


def phrase(index: InvertedIndex, terms: list[str], ordn: int, *,
           bonus: float = 0.5) -> tuple[float, dict]:
    """BM25 plus a bonus for adjacent query-term occurrences.

    `bonus` is a single constant, deliberately small. Adjacency is a weak signal
    on this corpus because the sources are dialogue and classical prose where
    the query phrases rarely appear verbatim; a large bonus would let one
    lucky bigram outrank a better topical match.
    """
    base, expl = bm25(index, terms, ordn)
    if not index.with_positions or len(terms) < 2:
        return base, {**expl, "phrase_hits": 0}
    uniq = []
    for t in terms:
        if not uniq or uniq[-1] != t:
            uniq.append(t)

    # Adjacency is measured over ALL adjacent query pairs, not only the first.
    #
    # The first implementation checked `uniq[0]` against `uniq[1]` and nothing
    # else, and its word-distance fallback tried only the single string
    # "{uniq[0]} {uniq[1]}". Two consequences, both measured in Milestone 10:
    #
    # 1. The signal was effectively binary. Over the 93 candidates for
    #    "natural selection", phrase_hits was 0 for 69 chunks and exactly 1 for
    #    24 -- never 2 or more, because only one pair was ever tested.
    # 2. A *constant* bonus cannot reorder anything. Every chunk with a hit
    #    received the same +0.5, and those chunks happened to be contiguous at
    #    the top of the ranking, so the order was preserved exactly. That is why
    #    `phrase` and `bm25` reported identical aggregate metrics on the
    #    Milestone 9 benchmark while still not being the same function: the
    #    bonus fired, and could not matter.
    #
    # Measuring every adjacent pair makes the bonus vary with how much of the
    # query appears as running text, which is what the scorer claims to reward.
    # It is still a bounded, hand-set constant -- see the module docstring on why
    # there is no learned re-ranker.
    hits = word_distance = 0
    body = index.chunk_text[ordn].lower() if getattr(
        index, "chunk_text", None) else None
    for a, b in zip(uniq, uniq[1:]):
        pa = index.positions_of(a, ordn)
        pb = index.positions_of(b, ordn)
        offset_hit = False
        if pa and pb:
            sb = set(pb)
            n = sum(1 for p in pa if (p + 1) in sb or (p + 2) in sb)
            hits += n
            offset_hit = n > 0
        # Word-distance fallback, keyed on whether the pair *matched*, not on
        # whether both terms were present.
        #
        # The previous condition was `if body and not (pa and pb)`, which asks
        # whether the two terms appear anywhere in the chunk -- almost always
        # true -- rather than whether the offset arithmetic *found* the pair.
        # So the fallback ran only when a term was entirely absent, and a genuine
        # adjacent phrase whose offsets did not line up scored 0. Positions are
        # CHARACTER OFFSETS, so "lower activation energy" at offsets 63, 69 and
        # 80 fails `p+1`/`p+2` for every pair and then fell through the guard
        # that existed to catch exactly that case. Measured: 0 phrase hits across
        # all 104 candidates for that query, while the string is present verbatim.
        if body and not offset_hit:
            if f"{a} {b}" in body:
                word_distance += 1
    total = hits + word_distance
    return base + bonus * total, {
        **expl, "phrase_hits": total,
        "phrase_hits_by_offsets": hits,
        "phrase_hits_by_words": word_distance,
        "pairs_tested": max(0, len(uniq) - 1),
    }


def score(scorer: str, index: InvertedIndex, terms: list[str],
          ordn: int) -> tuple[float, dict]:
    if scorer == "bm25":
        return bm25(index, terms, ordn)
    if scorer == "tfidf":
        return tfidf(index, terms, ordn)
    if scorer == "exact":
        return exact(index, terms, ordn)
    if scorer == "phrase":
        return phrase(index, terms, ordn)
    raise ValueError(f"unknown scorer {scorer!r}; expected one of {SCORERS}")

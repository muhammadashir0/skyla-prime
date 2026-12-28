"""Stopwords, and why there is no stemmer.

BM25 gives a stopword almost no weight through IDF, but it still costs a posting
merge and a score computation for every chunk containing it. On this corpus
"and" occurs in 6,953 of 10,291 chunks: a query containing it scored 15,498
candidate chunks instead of ~900, and took 4.9 s instead of 90 ms.

Two things follow, and they are different:

1. **Excluding stopwords is a latency optimisation that also improves ranking**
   slightly, because a term with near-zero IDF still contributes a small
   positive score and can break ties in favour of longer chunks.

2. **No stemming.** Porter/Snowball would merge "select"/"selection" and help
   recall here, but a stemmer's errors are silent: it merges "universe" and
   "universal", "organ" and "organisation", and nothing in the evaluation
   distinguishes a good merge from a bad one without word-level labels. The
   `pref:` query operator covers the inflection cases a user actually types.

The list is English-only, and that is stated rather than papered over: for the
27 non-English corpora there is no stopword list here, so their function words
are indexed normally. Their documents are short (median 33 words), so the cost
is bounded, but it is a real asymmetry between languages and
`PRIME_RETRIEVAL_DESIGN.md` records it.
"""
from __future__ import annotations

ENGLISH = frozenset("""
a about above after again against all am an and any are aren't as at be because
been before being below between both but by can cannot can't could couldn't did
didn't do does doesn't doing don't down during each few for from further had
hadn't has hasn't have haven't having he her here hers herself him himself his how
i i'm if in into is isn't it it's its itself just me more most mustn't my myself no
nor not of off on once only or other ought our ours ourselves out over own same
shan't she should shouldn't so some such than that that's the their theirs them
themselves then there these they this those through to too under until up very was
wasn't we were weren't what when where which while who whom why will with won't
would wouldn't you your yours yourself yourselves
""".split())


def is_stopword(term: str) -> bool:
    return term in ENGLISH


def filter_terms(terms: list[str], *, keep_if_all: bool = True) -> list[str]:
    """Drop stopwords, unless doing so would leave nothing.

    `keep_if_all` matters: the query "what is it" is all stopwords, and returning
    zero terms would make it an unsearchable query rather than a bad one. With
    the flag, such a query is searched as typed and produces low-quality results
    that the abstention gate can then reject on coverage.
    """
    kept = [t for t in terms if t not in ENGLISH]
    if not kept and keep_if_all:
        return list(terms)
    return kept

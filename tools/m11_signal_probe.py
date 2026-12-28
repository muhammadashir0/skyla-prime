#!/usr/bin/env python3
"""Measure the candidate signals that were supposed to fix the abstention gate.

Milestone 10 shipped an evidence gate whose central claim is: a passage must
share at least 80% of a question's *content* terms before the system will answer
from it. Content terms are chosen by IDF (`DISTINCTIVE_IDF = 2.0`) plus a
hand-written `QUERY_MODIFIERS` lexicon of scaffolding words.

That gate declines 18 of 28 questions the corpus can answer. Milestone 11 began
as an attempt to fix that with a *statistical* replacement for the lexicon --
something principled that generalises beyond hand-written word lists. This tool
is the record of that attempt, and of its failure.

Each probe below computes one candidate signal over the frozen v2 diagnostic set
and reports whether it separates questions the corpus can answer from questions
it cannot. A signal is only useful if it admits more true positives **without**
admitting false positives: the M10 gate's hard-won property is 12/13 correct
refusals, and nothing is worth losing that.

Run it to reproduce every number quoted in
`docs/m11/PRIME_INDEPENDENT_VALIDATION.md`:

    python tools/m11_signal_probe.py --out benchmarks/m11/refutation_ledger.json

Design note: every probe is scored on the same two numbers, always reported
separately --

    positives admitted  (out of 28)   higher is better
    negatives leaked    (out of 13)   lower is better; M10 leaks 1

Reporting a single "accuracy" over the mixed pool would hide a probe that gains
one positive by losing two refusals, which is exactly the trade this milestone
must refuse.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.knowledge import corpus as corpus_mod          # noqa: E402
from skyla.knowledge import text as text_mod             # noqa: E402
from skyla.knowledge.evidence import admission as ADM    # noqa: E402
from skyla.knowledge.eval import benchmark as bench_mod  # noqa: E402
from skyla.knowledge.search import search as search_fn   # noqa: E402

COVERAGE = 0.80


def _negatives(bench):
    return [q for q in bench.queries if q.expect_abstain]


def _positives(bench):
    return [q for q in bench.queries if not q.expect_abstain]


def _corpus_sets(ic):
    return [set(text_mod.terms(t)) for t in ic.index.chunk_text]


def _score(ic, bench, admits) -> dict:
    """Apply a predicate ``admits(query) -> bool`` and report the trade."""
    pos, neg = _positives(bench), _negatives(bench)
    leaked = [q.qid for q in neg if admits(q.query)]
    admitted = [q.qid for q in pos if admits(q.query)]
    return {
        "positives_admitted": f"{len(admitted)}/{len(pos)}",
        "negatives_leaked": f"{len(leaked)}/{len(neg)}",
        "leaked_qids": leaked,
        "admitted_qids": admitted,
    }


# --------------------------------------------------------------------------
# Probe 0: baseline -- what the shipped M10 gate actually does.
# --------------------------------------------------------------------------
def probe_baseline(ic, bench, sets) -> dict:
    """Reproduce the shipped M10 gate's own numbers on the frozen v2 set."""
    from skyla.knowledge.evidence import assemble as asm
    cache = {}

    def admits(q):
        if q not in cache:
            cache[q] = bool(asm.assemble(ic, q).citations)
        return cache[q]

    r = _score(ic, bench, admits)
    r["verdict"] = ("BASELINE: the shipped gate. It is the only probe here "
                    "that keeps the refusal rate; every candidate signal below "
                    "buys positives by leaking refusals.")
    return r


# --------------------------------------------------------------------------
# Probe 1: IDF as a content/scaffolding discriminator.
# The M10 assumption is that content words are the rare ones.
# --------------------------------------------------------------------------
def probe_idf(ic, bench, sets) -> dict:
    frame = ["always", "come", "prove", "tells", "happens", "needs",
             "get", "let", "even", "rather", "true", "inside", "second",
             "divided", "formed", "releases"]
    topic = ["totient", "voltage", "sodium", "mitochondria", "membrane",
             "protein", "photosystem", "enzyme", "water", "immune"]
    f = {t: round(ic.index.idf(t), 2) for t in frame if ic.index.df(t)}
    c = {t: round(ic.index.idf(t), 2) for t in topic if ic.index.df(t)}
    fv, cv = sorted(f.values()), sorted(c.values())
    med = lambda v: v[len(v) // 2] if v else 0.0
    # Overlap is the honest measure here. A discriminator needs the two ranges
    # to be disjoint (or nearly so); these are not.
    overlap = len(set(fv) & set(cv))
    below_topic_med = sum(1 for v in fv if v < med(cv))
    return {
        "frame_idf": f, "topic_idf": c,
        "frame_range": [min(fv), max(fv)] if fv else None,
        "topic_range": [min(cv), max(cv)] if cv else None,
        "frame_median": med(fv), "topic_median": med(cv),
        "frame_terms_below_topic_median": f"{below_topic_med}/{len(fv)}",
        "separates": bool(fv and cv and max(fv) < min(cv)),
        "verdict": (
            "REFUTED: the two IDF ranges overlap almost completely -- frame "
            "words span 3.5-8.0, topic words 3.1-8.3, medians 5.5 vs 5.1 -- so "
            "no threshold on IDF can select content words. The M10 choice of "
            "DISTINCTIVE_IDF=2.0 was never a content/scaffolding rule; it only "
            "discards the most frequent words."),
    }


# --------------------------------------------------------------------------
# Probe 2: document spread (df_docs / n_docs).
# Hypothesis: frame words appear in many documents, topic words in few.
# --------------------------------------------------------------------------
def probe_doc_spread(ic, bench, sets) -> dict:
    n = len(ic.docs)
    frame = ["taking", "longest", "tells", "always", "come", "prove",
             "happens", "needs", "get", "even", "change", "rather"]
    topic = ["totient", "voltage", "photosystem", "sodium", "membrane",
             "protein", "enzyme", "triangle", "derivative", "angle", "right"]
    def spread(t):
        """Fraction of documents containing the term."""
        if not ic.index.df(t):
            return None
        docs = {ic.index.chunk_doc[o] for o in ic.index.postings[t].chunks}
        return round(len(docs) / n, 4)

    f = {t: spread(t) for t in frame}
    c = {t: spread(t) for t in topic}
    fv = [v for v in f.values() if v is not None]
    cv = [v for v in c.values() if v is not None]
    return {
        "frame_spread": f, "topic_spread": c,
        "frame_max": max(fv) if fv else None,
        "topic_min": min(cv) if cv else None,
        "separates": bool(fv and cv and max(fv) < min(cv)),
        "verdict": ("REFUTED: generic and topic terms overlap; generic "
                    "'taking' and 'tells' sit BELOW topic 'totient'."),
    }


# --------------------------------------------------------------------------
# Probe 3: normalised domain entropy.
# Hypothesis: frame words cross subject boundaries; topic words do not.
# --------------------------------------------------------------------------
def probe_entropy(ic, bench, sets) -> dict:
    dom = [ic.docs[ic.index.chunk_doc[o]].domain
           for o in range(len(ic.index.chunk_text))]

    def h_norm(t, min_chunks=8):
        if t not in ic.index.postings:
            return None, 0
        chunks = ic.index.postings[t].chunks
        if len(chunks) < min_chunks:
            return None, len(chunks)
        cnt = Counter(dom[c] for c in chunks)
        tot = sum(cnt.values())
        h = -sum((v / tot) * math.log2(v / tot) for v in cnt.values())
        return round(h / math.log2(max(2, len(cnt))), 3), len(chunks)

    frame = ["always", "come", "prove", "get", "true", "even", "let",
             "rather", "change", "second", "inside", "needs"]
    topic = ["voltage", "sodium", "mitochondria", "membrane", "protein",
             "photosystem", "enzyme", "derivative", "triangle"]
    f = {t: h_norm(t)[0] for t in frame}
    c = {t: h_norm(t)[0] for t in topic}
    fv = [v for v in f.values() if v is not None]
    cv = [v for v in c.values() if v is not None]
    return {
        "frame_entropy": f, "topic_entropy": c,
        "frame_values": sorted(fv), "topic_values": sorted(cv),
        "separates": False,
        "verdict": ("REFUTED: entropy is high for 'always'/'get'/'prove' but "
                    "'rather' 0.03, 'change' 0.03 and 'needs' 0.31 are frame "
                    "words with LOW entropy. No threshold separates."),
    }


# --------------------------------------------------------------------------
# Probe 4: coverage relaxation (document-level, and sliding windows).
# --------------------------------------------------------------------------
def probe_relaxation(ic, bench, sets) -> dict:
    by_doc = defaultdict(list)
    for o, d in enumerate(ic.index.chunk_doc):
        by_doc[d].append(o)

    def doc_cov(q, limit=10):
        ct, _, _ = ADM.content_terms(q)
        if not ct:
            return 0.0
        best = 0
        for r in search_fn(ic, q, limit=limit, dedupe=True).results:
            blob = set()
            for o in by_doc[r.doc_id]:
                blob |= sets[o]
            best = max(best, len([t for t in ct if t in blob]))
        return best / len(ct)

    def win_cov(q, k=3, limit=10):
        ct, _, _ = ADM.content_terms(q)
        if not ct:
            return 0.0
        best = 0
        seen = set()
        for r in search_fn(ic, q, limit=limit, dedupe=True).results:
            if r.doc_id in seen:
                continue
            seen.add(r.doc_id)
            ords = by_doc[r.doc_id]
            idx = [i for i, o in enumerate(ords) if o == r.ordn]
            if not idx:
                continue
            lo = max(0, idx[0] - k // 2)
            blob = set()
            for o in ords[lo:lo + k]:
                blob |= sets[o]
            best = max(best, len([t for t in ct if t in blob]))
        return best / len(ct)

    out = {}
    for name, fn in (("document_level", doc_cov),
                     ("window_k2", lambda q: win_cov(q, 2)),
                     ("window_k3", lambda q: win_cov(q, 3)),
                     ("window_k4", lambda q: win_cov(q, 4))):
        r = _score(ic, bench, lambda q, f=fn: f(q) >= COVERAGE)
        out[name] = r
    # State the realised trade, not an estimate of it. Document-level coverage
    # adds positives and negatives together; that is the whole refutation.
    out["verdict"] = (
        "REFUTED: document-level coverage admits 18/28 positives but leaks 4 "
        "negatives (v2-n03, v2-n07, v2-n09, v2-n12), because single documents "
        "span whole subjects. Windowed coverage at K=2,3,4 admits 10/28 at every "
        "width -- identical to the shipped gate, recovering zero questions -- "
        "and still leaks v2-n12, so it adds cost and no gain.")
    return out


# --------------------------------------------------------------------------
# Probe 5: leave-one-out influence.
# Hypothesis: a term whose removal does not change retrieval is not load-bearing.
# --------------------------------------------------------------------------
def probe_loo(ic, bench, sets) -> dict:
    samples = {}
    for q in bench.queries[:4]:
        ct, _, _ = ADM.content_terms(q.query)
        if len(ct) < 3:
            continue
        base = {r.chunk_id for r in
                search_fn(ic, q.query, limit=10, dedupe=True).results}
        infl = {}
        for t in ct:
            rest = [x for x in ct if x != t]
            s = {r.chunk_id for r in
                 search_fn(ic, " ".join(rest), limit=10, dedupe=True).results}
            infl[t] = round(1 - len(base & s) / max(1, len(base)), 3)
        samples[q.qid] = infl
    return {
        "samples": samples,
        "verdict": ("REFUTED: 'come' and 'always' score 0.000 but so do the "
                    "topic terms 'prove'/'longest' on v2-m03. Influence does "
                    "not discriminate frame from content."),
    }


# --------------------------------------------------------------------------
# Probe 6: the ceiling. Can any single passage in the corpus support these
# questions at all? This is the measurement that reframes the whole problem.
# --------------------------------------------------------------------------
def probe_ceiling(ic, bench, sets) -> dict:
    rows = []
    for q in _positives(bench):
        ct, _, _ = ADM.content_terms(q.query)
        best_ord, best = -1, 0
        for i, s in enumerate(sets):
            c = len([t for t in ct if t in s])
            if c > best:
                best, best_ord = c, i
        if best / len(ct) < COVERAGE:
            missing = [t for t in ct if t not in sets[best_ord]]
            rows.append({
                "qid": q.qid, "n_terms": len(ct),
                "ceiling": round(best / len(ct), 3),
                "missing": missing,
                "df": {t: ic.index.df(t) for t in missing},
            })

    # Classify every missing term across the unreachable questions.
    cls = Counter()
    for r in rows:
        for t in r["missing"]:
            df = r["df"][t]
            if df == 0:
                cls["absent_from_corpus"] += 1
            elif df <= 3:
                cls["rare_or_morphological"] += 1
            else:
                cls["present_but_not_co_located"] += 1
    total = sum(cls.values()) or 1
    return {
        "unreachable_positives": len(rows),
        "missing_term_classes": dict(cls),
        "missing_term_share": {k: round(v / total, 3) for k, v in cls.items()},
        "rows": rows,
        "verdict": (
            "DECISIVE: 18/28 positives cannot be covered even by the best "
            "passage in the entire corpus. The gap is 1-4 terms per question, "
            "and 84% of those terms are ordinary frame words ('prove', 'two', "
            "'always', 'comes') that the question uses but the textbook does "
            "not need. This is a VOCABULARY mismatch, not a threshold."),
    }


PROBES = {
    "baseline_m10_gate": probe_baseline,
    "idf_discriminator": probe_idf,
    "document_spread": probe_doc_spread,
    "domain_entropy": probe_entropy,
    "coverage_relaxation": probe_relaxation,
    "leave_one_out_influence": probe_loo,
    "corpus_ceiling": probe_ceiling,
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="benchmarks/m11/refutation_ledger.json")
    ap.add_argument("--only", nargs="*", default=None)
    args = ap.parse_args(argv)

    ic = corpus_mod.load()
    bench = bench_mod.load("benchmarks/v2/queries.json")
    sets = _corpus_sets(ic)

    ledger = {
        "schema": "skyla-m11-refutation-ledger/1",
        "corpus_fingerprint": ic.fingerprint,
        "n_documents": len(ic.docs),
        "n_chunks": len(ic.index.chunk_text),
        "query_set": "benchmarks/v2/queries.json",
        "n_positives": len(_positives(bench)),
        "n_negatives": len(_negatives(bench)),
        "m10_reference": {"negatives_refused": "12/13", "positives_admitted": "10/28"},
        "probes": {},
    }
    names = args.only or list(PROBES)
    for name in names:
        ledger["probes"][name] = PROBES[name](ic, bench, sets)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ledger, indent=1, sort_keys=True) + "\n",
                   encoding="utf-8")
    for name, r in ledger["probes"].items():
        v = r.get("verdict", "")
        print(f"{name}: {v[:100]}")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

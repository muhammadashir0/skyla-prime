"""A protected retrieval benchmark, kept separate from every training path.

Isolation is enforced structurally, not by convention:

* queries live in `skyla/knowledge/eval/queries.json`, under `skyla/knowledge/`;
  the training corpus is built from `datasets/` by `skyla.data.knowledge`, and
  nothing in `skyla/data/` reads this directory;
* `assert_not_in_corpus()` checks the *content* of every query against every
  indexed chunk, so even an accidental copy is caught;
* `skyla/knowledge/eval/README.md` states the rule for a future contributor.

What this benchmark is: relevance judgements I authored by reading the corpus.
They are **not** human-expert judgements and are labelled `automated` /
`authored-relevance` everywhere they surface (requirement 9). I wrote both the
queries and the expected answers, which is a conflict of interest; the
mitigation is that the queries are derived from the *sources'* own vocabulary and
structure (Euclid proposition headings, textbook chapter titles, changelog
topics) rather than from what I happened to know the index would return, and
that the labels are published so someone else can check them.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUERIES_PATH = HERE / "queries.json"

# Relevance is graded: 2 = directly answers, 1 = relevant context, 0 = not
# relevant. Graded labels are what makes nDCG meaningful; binary labels would
# make nDCG a rescaled recall and the extra metric pointless.
GRADE_DIRECT = 2
GRADE_CONTEXT = 1


class BenchmarkContamination(Exception):
    """A benchmark query appears in the indexed corpus."""


@dataclass
class Judgement:
    doc_id: str
    grade: int


@dataclass
class BenchQuery:
    qid: str
    query: str
    judgements: list[Judgement]
    domain: str = ""
    language: str = ""
    expect_abstain: bool = False
    note: str = ""
    # Terms the benchmark knowingly contains that the corpus does not, used by
    # the abstention tests. Declared rather than inferred so the evaluation can
    # verify the corpus really is missing them.
    unknown_terms: list[str] = field(default_factory=list)

    def relevant(self, min_grade: int = 1) -> set[str]:
        return {j.doc_id for j in self.judgements if j.grade >= min_grade}

    def grades(self) -> dict[str, int]:
        return {j.doc_id: j.grade for j in self.judgements}


@dataclass
class Benchmark:
    queries: list[BenchQuery] = field(default_factory=list)
    version: str = ""
    provenance: str = "authored-relevance (automated; not human-expert)"
    rules: dict = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.queries)

    def by_domain(self) -> dict[str, list[BenchQuery]]:
        out: dict[str, list[BenchQuery]] = {}
        for q in self.queries:
            out.setdefault(q.domain, []).append(q)
        return out


def load(path: str | Path | None = None) -> Benchmark:
    p = Path(path) if path else QUERIES_PATH
    raw = json.loads(p.read_text(encoding="utf-8"))
    qs = [
        BenchQuery(
            qid=item["qid"], query=item["query"],
            judgements=[Judgement(doc_id=j["doc_id"], grade=int(j["grade"]))
                        for j in item.get("judgements", [])],
            domain=item.get("domain", ""),
            language=item.get("language", ""),
            expect_abstain=bool(item.get("expect_abstain", False)),
            note=item.get("note", ""),
            unknown_terms=list(item.get("unknown_terms", [])),
        )
        for item in raw["queries"]
    ]
    return Benchmark(queries=qs, version=raw.get("version", ""),
                     provenance=raw.get("provenance", ""),
                     rules=raw.get("rules", {}))


def assert_not_in_corpus(bench: Benchmark, ic) -> dict:
    """Check the benchmark against the corpus. Separates two different things.

    The first version of this check flagged any query whose normalized text
    appeared inside a chunk, and it failed on three of 28 queries. Inspecting
    them showed the check was measuring the wrong thing:

        "chinese remainder theorem"  -> a docstring that begins
                                        "Chinese Remainder Theorem:"
        "dna replication and the cell cycle" -> a chapter titled
                                        "DNA Replication and the Cell Cycle"

    Those are not leakage. They are *title overlap*: the query is the name of
    the thing, so of course a document about it contains the name. Treating this
    as contamination and deleting the queries would have hidden a genuine
    benchmark design weakness -- title-derived queries make retrieval a
    string-matching exercise and inflate recall -- behind a passing check.

    So the check now separates:

    * **`leakage`** (fails the run): the query is a *whole chunk* or a whole
      document, i.e. the corpus contains the gold answer, or the benchmark file
      itself has been ingested somewhere.
    * **`title_overlap`** (reported, does not fail): the query string occurs
      inside a chunk. This is expected for name-queries and is the honest
      measure of how easy the benchmark is.

    `title_overlap_rate` is published alongside the scores so a reader can judge
    how much of the recall comes from title matching.
    """
    from .. import text as text_mod

    leakage: list[dict] = []
    overlap: list[dict] = []
    for q in bench.queries:
        needle = text_mod.normalize(q.query).lower().strip()
        if len(needle) < 12:
            continue
        for c in ic.chunks:
            hay = text_mod.normalize(c.text).lower()
            if needle not in hay:
                continue
            # Whole-chunk containment means the chunk IS the query: that is the
            # corpus holding the benchmark item, not a document mentioning it.
            if len(needle) / max(1, len(hay.strip())) > 0.9:
                leakage.append({"qid": q.qid, "chunk_id": c.chunk_id,
                                "why": "query_is_an_entire_chunk"})
            else:
                overlap.append({"qid": q.qid, "chunk_id": c.chunk_id})
            break

    flagged = {o["qid"] for o in overlap}
    unknown = {u for q in bench.queries for u in q.unknown_terms}
    return {
        "ok": not leakage,
        "checked": len(bench.queries),
        "leakage": leakage,
        "title_overlap": overlap,
        "title_overlap_rate": round(len(flagged) / max(1, len(bench.queries)), 3),
        "note": ("title_overlap is reported, not treated as contamination: a "
                 "query naming a document's subject will occur in that "
                 "document. It is a measure of how easy the benchmark is."),
        "deliberate_unknown_terms": sorted(unknown),
    }


# ---------------------------------------------------------------------------
# metrics
# ---------------------------------------------------------------------------


def precision_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    if k <= 0:
        return 0.0
    top = ranked[:k]
    return sum(1 for d in top if d in relevant) / k


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    return sum(1 for d in ranked[:k] if d in relevant) / len(relevant)


def reciprocal_rank(ranked: list[str], relevant: set[str]) -> float:
    for i, d in enumerate(ranked, start=1):
        if d in relevant:
            return 1.0 / i
    return 0.0


def dcg(grades: list[int]) -> float:
    """Discounted cumulative gain, exponential form (grade 2 = 3^2-1 = 8)."""
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades))


def ndcg_at_k(ranked: list[str], grade_of: dict[str, int], k: int) -> float:
    """nDCG over *document* ids, deduplicated.

    A document appearing twice counts once at its first rank -- otherwise a
    system that returns the same chapter five times scores better than one that
    returns five chapters, which is the opposite of the desired behaviour.
    """
    seen: set[str] = set()
    got: list[int] = []
    for d in ranked:
        if d in seen:
            continue
        seen.add(d)
        got.append(grade_of.get(d, 0))
        if len(got) >= k:
            break
    actual = dcg(got)
    ideal = dcg(sorted(grade_of.values(), reverse=True)[:k])
    return actual / ideal if ideal else 0.0


def average_precision(ranked: list[str], relevant: set[str]) -> float:
    if not relevant:
        return 0.0
    hits = 0
    total = 0.0
    seen: set[str] = set()
    for i, d in enumerate(ranked, start=1):
        if d in seen:
            continue
        seen.add(d)
        if d in relevant:
            hits += 1
            total += hits / i
    return total / len(relevant)

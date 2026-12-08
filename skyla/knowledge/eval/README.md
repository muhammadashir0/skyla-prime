# Protected retrieval benchmark

**This directory must never feed a training pipeline.**

## Files

| File | Purpose |
|---|---|
| `queries.json` | 28 queries with graded relevance labels |
| `benchmark.py` | loading, isolation checks, metric implementations |
| `harness.py` | runs every scorer, produces `m8_retrieval_eval.json` |

## Rules

1. **Nothing under `datasets/` may include these files.** The training corpus is
   built by `skyla.data.knowledge` from `datasets/`; no module in `skyla/data/`
   reads this directory.
2. **Queries are never added to a corpus.** `assert_not_in_corpus()` re-checks
   the text of every query against every indexed chunk on each evaluation run,
   and distinguishes genuine leakage (a query equal to a whole chunk) from
   title overlap (a query naming a document's subject).
3. **Labels are `automated-authored-relevance`, not human-expert.**
   `benchmark.py` records this in `provenance`, and the report repeats it.
   Never describe these numbers as human evaluation.
4. **Adding a query requires a judgement for every document you believe is
   relevant.** An unjudged relevant document counts as a miss and silently
   depresses the score.
5. **Never tune ranking parameters on this set and then report the tuned
   score.** If you tune, report both the tuned and untuned numbers, and say
   which is which.

## What the labels mean

* `grade 2` — the passage directly answers the query.
* `grade 1` — relevant context; does not answer alone.
* absent — not relevant. There is no `grade 0` entry: absence *is* zero, and
  listing negatives would make the file grow without adding information.

`expect_abstain: true` marks a query whose *correct* behaviour is to return no
evidence. These are scored in their own bucket; they never enter recall or nDCG,
because both metrics are undefined when the answer set is empty.

## Known limitation

Ten per cent of queries (`title_overlap_rate` in the evaluation output) are
close to a document's own title. That makes them easier than a natural question
and inflates recall. The rate is reported so a reader can discount it; the
queries were derived from source structure rather than invented, which keeps
them checkable against the corpus but also makes them title-like.

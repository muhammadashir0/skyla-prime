# M25 benchmark specification and generator invariants

Standalone specification for `tests/m25/retrieval_v2.py`. Every property below is enforced at
generation time and re-checked from the outside by `tests/m25/test_benchmark_invariants.py`.

## Episode contract

An episode renders as `key₁ value₁ key₂ value₂ … SEP query`, and the target is the value bound
to `query`. The following must hold for every episode, in every split:

| property | check |
|---|---|
| exactly `n_pairs` real pairs | `len(pairs) == n_pairs` |
| keys unique within the episode | `len(set(keys)) == len(keys)` |
| values unique within the episode and across distractors | `len(set(vals)) == len(vals)` |
| the query is one of the episode's keys | `query in keys` |
| exactly one correct answer | `len([v for k,v in pairs if k==query]) == 1` |
| the declared target equals that answer | `matches[0] == target` |
| SEP precedes the query, query is final | structural check on `seq` |
| the rendered body matches the pair list | structural check on `seq[:-1]` |

Failure raises `InvariantViolation`. A model is never trained on an episode that failed.

## Properties measured rather than assumed

| property | how | result |
|---|---|---|
| no fixed slot predicts the answer | share of episodes where slot 0's value is the target, n=400 | 0.35–0.65 in all splits |
| chance is `1/n_pairs` | computed per episode, averaged | 0.500 at 2 pairs, 0.250 at 4 |
| strongest query-independent strategy | `copy first / last / mode / second`, measured on n=5000 | 0.500–0.542 |
| generation reproducibility | SHA-256 over the sequence stream | equal seeds ⇒ equal fingerprint |
| splits are distinct | fingerprints pairwise compared | all distinct |
| held-out bindings are unseen | training/episode binding intersection | 0 / 1200 |

## Split definitions (what is held out)

Pools: 8 training keys `100–107`, 8 training values `200–207`. There are **64 possible
bindings**; that number is why the holdout is declared explicitly rather than sampled.

| split | symbols | bindings | role |
|---|---|---|---|
| `memorized` | train keys, train values | one fixed map, train = test | control: proves the model can fit a table |
| `A_novel_train` | train keys, train values | the 48 **non-withheld** bindings | training stream for the primary test |
| **`A_novel`** | train keys, train values — **all familiar** | the **16 withheld** bindings | **primary evaluation** |
| `B_unseen_keys` | keys never seen in training, familiar values | any | diagnostic |
| `C_unseen_vals` | familiar keys, values never seen | any | diagnostic; failure expected |
| `D_permutation` | train keys/values | the fixed map, new orderings and queries | order-sensitivity check |

The 16 withheld bindings are `(kᵢ, v₍₃ᵢ₎)` and `(kᵢ, v₍₃ᵢ₊₁₎)` for i = 0..7, covering **all 8
keys and all 8 values**, so every symbol remains familiar in training. An earlier version took
every 4th binding in row-major order, which concentrated the holdout on two keys and two values
and made the split unfair; that is recorded in the M25 report as defect D4.

`C_unseen_vals` cannot be passed by a model with a learned output layer, because the target token
has no trained row. It is reported separately and is never used as evidence about relational
learning. Reporting it as 0.000 is the correct outcome, not a finding.

## Baselines

All evaluated on identical episode sets, every example scored, none skipped:

- uniform random — `1/n_pairs`, computed per episode
- copy first / copy last / most-frequent / copy second value — query-agnostic shortcuts
- order-k n-gram with **correctly indexed** contexts (context length = order), k = 1..7
- the native transformer, supervised with the M24 loss mask

"The strongest query-independent baseline" is reported, not the most convenient one.

## Counterfactual requirement

For a fixed context, changing only the query token must change the required answer. Measured on
600 held-out episodes: sensitivity 6.43 bits, directed movement +0.809, tracking 0.000. A
query-independent predictor is structurally unable to pass this test, because it must give the
same answer to both queries while only one can be correct.

# M17 — Arena Architecture and Data Schema

Status: implemented and tested. Two documents are combined here because the
architecture is small and its schema is the interesting part.

---

## Part 1 — What the Arena is, and what it is not

The Arena collects human preference between two generated responses. In this
milestone it compares **decoding configurations of the single SKYLA checkpoint**.
It does not compare different models, because there is only one model and it has no
approved peers.

That distinction is displayed in the interface, in the API response, and in the
ranking footnote:

> Both responses come from the same SKYLA checkpoint under different decoding
> configurations. This is a preference comparison, not a comparison of different
> models.

Three prohibitions are enforced in code rather than trusted to the UI:

| Prohibition | Enforcement | Test |
|---|---|---|
| Never fabricate a battle from one candidate | `create_battle` raises `InsufficientCandidates` when `len(candidates) < 2` | `test_arena_pipeline.py::test_one_candidate_is_refused_not_duplicated` |
| Never update weights from a vote | `record_vote` writes one row; no checkpoint path is imported | `::test_identity_revealed_only_after_vote` |
| Never show a leaderboard from a few votes | `standings()` returns `credible=False` and `leaderboard=None` below thresholds | `::test_no_leaderboard_from_a_few_votes` |

---

## 2. Battle flow

```
POST /api/m17/arena/battle
  ├─ engine.load()                     # verified checkpoint or 503
  ├─ generate_candidates()             # one real decode per configuration
  │     └─ InsufficientCandidates if < 2 non-empty
  ├─ random side assignment            # shuffle_seed recorded
  └─ INSERT arena_battles (unvoted)
        ← UI shows "Response A" / "Response B", identities hidden

POST /api/m17/arena/battle/{id}/vote
  ├─ reject if already voted
  ├─ outcome ∈ {a, b, tie, both_poor}
  └─ INSERT outcome + reason, then reveal configuration labels
        ← no weight change; note explains the signal is a preference only
```

### Configuration variants

`configuration_variants()` returns four decoding settings: deterministic
(temperature 0), sampled (0.8 / top-k 40), focused (0.5 / top-k 20) and wide
(1.1 / top-k 100). They share the same weights. The UI labels them by *what they
do*, not as "Model A" and "Model B".

---

## 3. Schema

```sql
CREATE TABLE arena_battles (
    id              TEXT PRIMARY KEY,
    owner_id        TEXT NOT NULL,          -- who was shown the battle
    prompt          TEXT NOT NULL,
    variant_a       TEXT NOT NULL,          -- configuration JSON, side A
    variant_b       TEXT NOT NULL,          -- configuration JSON, side B
    text_a          TEXT NOT NULL,
    text_b          TEXT NOT NULL,
    model_version   TEXT NOT NULL,          -- checkpoint hash prefix
    created_at      REAL NOT NULL,
    voted_at        REAL,                   -- NULL until voted
    outcome         TEXT,                   -- a | b | tie | both_poor
    reason          TEXT,
    shown_order     TEXT NOT NULL DEFAULT 'ab',
    telemetry       TEXT                    -- per-side generation telemetry JSON
);
```

Design notes:

- `variant_a`/`variant_b` store the **configuration**, not a model name, because
  no model comparison is possible or claimed.
- `voted_at` is the credibility signal: unvoted battles are excluded from every
  statistic, so a user who abandons a battle contributes nothing.
- `shown_order` records the visible left/right order so a position-bias analysis is
  possible later without new data. Position bias is **not** measured in this
  milestone; the field exists so it can be, and its absence is in the gap register.

---

## 4. Ranking

Bradley-Terry by maximum likelihood with a ridge prior, fitted with the standard
MM (Zermelo) fixed-point iteration:

```
p_i   = sigmoid(beta_i)
beta_i ← log( (W_i + λ p_i) / (Σ_j n_ij p_j + λ p_i) )
```

The iteration is monotone in the likelihood, so no learning rate is tuned.
Reference: Bradley & Terry (1952); Hunter (2004) for the MM derivation.

### Why ties are excluded

A tie says the two responses were of similar quality. It is evidence of *equality*,
not of a direction, and folding it in as half a win invents precision the data does
not contain. `both_poor` says neither was acceptable and carries no directional
information at all. Both are counted and displayed, excluded from the fit, and the
exclusion is stated in the response (`ties_and_both_poor_excluded_from_fit: true`).

Tests: `::test_ties_and_both_poor_excluded_from_fit`.

### Confidence intervals

Observed Fisher information on the log-strength scale;

```
se(beta_i) = sqrt( [(X'WX + λI)^-1]_ii )
CI95 on the score scale: p_i ± 1.96 · se(beta_i) · p_i(1-p_i)     (delta method)
```

With a ridge prior this is a posterior curvature and is labelled as such, not as a
frequentist interval. Tests: `::test_bt_recovers_a_known_ordering`,
`::test_bt_is_symmetric_under_relabelling`.

### Thresholds

| Constant | Value | Meaning |
|---|---|---|
| `MIN_BATTLES_PER_PAIR` | 30 | decisive battles between a configuration pair |
| `MIN_DISTINCT_USERS` | 5 | distinct owners contributing to that pair |

Below either threshold the response carries `problems[]` naming exactly which pair
is short and by how much, so "collecting comparisons" is actionable rather than
vague.

---

## 5. Manipulation resistance

One account cannot move the ranking, by two independent mechanisms:

1. **Owner de-duplication in the fit.** `_pairs()` keys on
   `(owner, variant_a, variant_b, prompt)` and keeps one decisive observation per
   key. Fifty votes from one account on the same prompt count once.
2. **Threshold on distinct users.** A pair needs five distinct owners regardless of
   volume. `::test_single_owner_cannot_create_a_leaderboard` creates 100 battles
   from one account and asserts the leaderboard stays absent.

`manipulation_report()` additionally reports vote concentration so a human reviewer
can see an anomaly. It is explicitly descriptive — it states that concentration is
*not proof* of manipulation.

**Not implemented, and therefore in the gap register:** account creation limits,
IP or device correlation, and per-owner vote weighting by history. The Arena has no
defence against a determined operator creating five accounts.

---

## 6. What the leaderboard claims

Every standings response carries:

> SKYLA-internal preference ranking over decoding configurations of one
> checkpoint. It is not a claim of competitiveness with any external model.

This is the M17 constraint made literal. A user reading a ranked table will assume
it means "better model" unless told otherwise, so it is told at the point of
display rather than in a footnote file.

### Unresolved

| ID | Item | Severity |
|---|---|---|
| G-ARENA-1 | No position-bias measurement (field recorded, analysis absent) | P2 |
| G-ARENA-2 | No defence against multiple account creation | P2 |
| G-ARENA-3 | Thresholds (30 / 5) are chosen, not derived from a power analysis | P2 |
| G-ARENA-4 | Preference is collected only from operators, so the sample is not representative of any end-user population | P2 |

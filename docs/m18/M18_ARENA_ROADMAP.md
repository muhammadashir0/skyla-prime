# M18 Arena Roadmap

The Arena collects human preference between model outputs. This document states what is
built, what is missing, and the rules that keep the collected signal meaningful.

**The distinction that governs everything here:** an Arena measures *preference*. It
does not measure correctness, capability, or competitiveness against anything outside
itself.

---

## 1. What is built and validated

| Component | State | Evidence |
|---|---|---|
| Anonymous pairwise presentation | built | UI shows A/B without model identity |
| Vote recording with provenance | built | model id, version, timestamp, category per vote |
| Bradley–Terry fitting | built | validated against closed form |
| Elo-style rating | built | — |
| Degenerate-case detection | built | reports `identified: false` rather than a fabricated ranking |
| Statistical error | **validated** | SE vs `sqrt(1/W + 1/L)·p(1−p)`: 90/10 → 0.03212 vs 0.03000; 30/30 → 0.06455 exact |

The BT validation is the strongest quantitative result in the Arena subsystem and it
matters: a rating whose error bars are wrong produces confident nonsense.

### What the validation does *not* establish

- That the **votes** are good. Only that the arithmetic on them is right.
- That **sample sizes** are adequate. They are not (see §2).
- That two models were genuinely different. If they were the same model, the Arena
  would produce a rating difference indistinguishable from noise, which is correct but
  useless.

---

## 2. What is missing — and these are blocking

| ID | Gap | Severity | Why it blocks |
|---|---|---|---|
| G-ARENA-1 | No minimum sample floor before a model appears on a board | **P2, effectively blocking** | A few votes must never produce a ranking. Until enforced, any board is a random number generator with a caption. |
| G-ARENA-2 | No anti-manipulation controls | **P2** | No detection of ballot stuffing, no per-voter rate limits, no duplicate-session detection |
| G-ARENA-3 | No per-language leaderboards | **P2** | Aggregating across languages hides that a model may be strong in one and absent in another |
| G-ARENA-4 | No public transparency page | **P2** | Protocol, sample sizes and exclusion rules are not published |

None of these is exotic. All four are required before any Arena number can be shown to
a user as a *ranking*.

---

## 3. The rules

### 3.1 Identity and anonymity

| Rule | Implementation |
|---|---|
| Voting is anonymous | the voter sees A/B, never a model name |
| Model identity is verified **at record time** | stored server-side, never inferable from the UI |
| Never two responses from one model presented as two models | prohibited — this is fabrication of a battle |
| No fabricated battles | every vote corresponds to two real generations |

### 3.2 Sample size

| Requirement | Value | Rationale |
|---|---|---|
| Minimum votes per model pair | **≥100** before an ordinal claim | at n=100 the 95% CI half-width at p=0.5 is ±0.10 — the smallest difference worth naming |
| Minimum votes per category | **≥100** | per-category boards are sparser than the aggregate and fail first |
| Below the floor | show **"insufficient data"**, never a rank | |
| Confidence interval | always shown with the rating | |
| Point estimate without CI | not displayed | |

### 3.3 Categories

Leaderboards are **per category**. There is no composite Arena score, because
comparing "better at arithmetic" with "better at creative writing" is a value
judgement, not a measurement.

| Category | Comparable within itself | Comparable to other categories |
|---|---|---|
| Arithmetic | yes | **no** |
| Factual QA | yes | **no** |
| Summarisation | yes | **no** |
| Coding | yes | **no** |
| Multilingual (per language) | yes | **no — and not across languages** |

### 3.4 Anti-manipulation

| Control | Requirement |
|---|---|
| Per-voter rate limit | cap votes per hour and per day |
| Session integrity | one vote per pair per voter, deduplicated by session |
| Statistical anomaly detection | flag distributions that are too uniform or too bimodal for a real population |
| Exclusion log | every excluded vote is recorded with a reason; exclusions are published in aggregate |
| No incentive to vote a particular way | no rewards tied to outcomes |

Not implemented. Listed here so that the absence is visible.

### 3.5 What a vote is not

> A thumbs-up is a preference signal, not proof of correctness.

The Arena must never be used to:

- certify a factual answer as true,
- promote a model into production automatically,
- train on preference data without a separate consent record and adequate volume,
- update live weights (prohibited outright; promotion is offline and versioned),
- claim frontier competitiveness.

---

## 4. Learning loop — the global pipeline

The three learning layers are preserved, and the pipeline order is fixed:

```
USER CONTRIBUTION → CONSENT → VALIDATION → PRIVACY → QUALITY
   → PREFERENCE DATASET → CANDIDATE → INDEPENDENT EVAL
   → HUMAN APPROVAL → PROMOTION → MONITORING → ROLLBACK
```

| Stage | Gate | Failure behaviour |
|---|---|---|
| Consent | participation consent **and** data-use permission are separate flags | opt-in to data use is honoured even when participation is off |
| Validation | schema, duplicate, adversarial-pattern check | rejected records are logged, not silently dropped |
| Privacy | PII screen, per-user isolation | a PII hit blocks the record |
| Quality | minimum length, language, coherence floor | low-quality records do not become training data |
| Preference dataset | versioned, immutable once sealed | never edited in place |
| Candidate | offline training only | no live-weight change from a vote, ever |
| Independent eval | a different model or a human — **never SKYLA judging itself** | failing candidates do not proceed |
| Human approval | explicit sign-off | no auto-promotion |
| Promotion | versioned, reversible | rollback target retained |
| Monitoring | quality drift, complaint rate | triggers rollback |
| Rollback | one command, restores prior version | tested |

**Withdrawal is supported at every stage**: a user withdrawing consent removes their
records from future datasets. Records already sealed into a training set remain in
historical artefacts but are excluded going forward — and this limitation is stated to
the user rather than glossed over.

---

## 5. Roadmap

### Phase 1 — make the existing Arena honest (no model dependency)

| Task | Effort | Blocks |
|---|---|---|
| Enforce the ≥100-vote floor in the API, not the UI | 1 day | G-ARENA-1 |
| Show "insufficient data" instead of a rank below the floor | hours | G-ARENA-1 |
| Attach CIs to every displayed rating | 1 day | G-ARENA-1 |
| Split boards by category, no composite | 1 day | G-ARENA-3 |
| Per-voter rate limiting | 1 day | G-ARENA-2 |
| Duplicate-session detection | 1 day | G-ARENA-2 |
| Public transparency page: protocol, floors, exclusion rules | 1 day | G-ARENA-4 |

This phase requires **no better model**. It can and should be done now, because every
vote collected before the floor is enforced is a vote that cannot be used to support a
ranking.

### Phase 2 — make the signal usable

Only after Phase 1 and only with adequate volume:

| Task | Entry condition |
|---|---|
| Inter-rater agreement study | ≥1,000 votes |
| Preference model validation on held-out pairs | agreement above chance |
| First preference-optimisation run | offline, versioned, SFT baseline exists |
| Independent evaluation of the candidate | a non-SKYLA judge |

### Phase 3 — external comparability

Not planned. Comparing internal Arena ratings to public leaderboards requires the
external result to be authorised, verifiable, and produced under a matching protocol.
No such comparison is made or implied.

---

## 6. Status

| Item | State |
|---|---|
| Pairwise collection | built |
| BT/Elo with validated error bars | built |
| Degenerate-case honesty | built |
| Sample-size floor | **missing** |
| Anti-manipulation | **missing** |
| Per-category boards | **missing** |
| Transparency page | **missing** |
| Preference training | **blocked** |
| Internal leaderboard presented as competitiveness | **never** |

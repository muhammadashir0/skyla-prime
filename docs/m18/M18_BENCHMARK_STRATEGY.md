# M18 Benchmark Strategy

**Rule at the top, because it governs everything below:** no frontier claim may rest on
one benchmark, a small sample, or the internal Arena leaderboard. SKYLA is never the
sole judge of SKYLA. Scores are never compared across fundamentally different
evaluation categories.

---

## 1. The benchmark record — mandatory fields

Every reported number carries all of these or it is not reported.

| Field | Example | Why it is mandatory |
|---|---|---|
| `benchmark_id` | `skyla-arithmetic-v1` | immutable identity |
| `dataset_version` | `sha256:ab12…` | content hash, so "v1" cannot drift |
| `split` | `test` | never `train`, never `val` |
| `model_version` | `skyla-224k-lvl4-72e101fd` | weights hash, not a nickname |
| `tokenizer_version` | `nvtok-v1` | token-boundary effects are real |
| `prompt_protocol` | full template, verbatim | prompt changes move scores by points |
| `sampling` | `greedy` / `T=0.7,top_p=0.9,seed=…` | sampling is part of the result |
| `tasks` | `200` | n must be visible |
| `trials_per_task` | `3` | single-sample results are noise |
| `scoring` | `exact_match` | never "similarity" or "coherence" |
| `uncertainty` | `95% CI [0.71, 0.84]` | a point estimate alone is not a result |
| `reviewer_requirement` | `none` / `2 independent humans` | machine-scored and human-scored are different claims |
| `contamination_check` | `ngram-13 + fingerprint: pass` | and its known limits |
| `date` | `2026-12-04` | prices, models and data change |

A result missing any field is marked **INCOMPLETE**, not reported with a caveat.

---

## 2. Categories and their independence

| # | Category | Oracle | Comparable across categories? |
|---|---|---|---|
| 1 | General knowledge | curated gold answers | no |
| 2 | Mathematics | exact answer | no |
| 3 | Science | curated gold | no |
| 4 | Software engineering | repo-level tests | no |
| 5 | Coding (function-level) | unit tests | no |
| 6 | Agentic tasks | environment state after execution | no |
| 7 | Tool use | tool return values | no |
| 8 | Long context | retrieval at depth + QA accuracy | no |
| 9 | Multilingual | per-language gold | **no — and not across languages either** |
| 10 | Vision | curated VQA | no |
| 11 | Audio | ASR WER / curated | no |
| 12 | Documents | field-level extraction accuracy | no |
| 13 | Factual accuracy | claim-by-claim verification | no |
| 14 | Instruction following | constraint satisfaction | no |
| 15 | Reliability / safety | violation rate on adversarial set | no |
| 16 | Arena preference | human pairwise votes | **no — preference ≠ correctness** |

**Why the last column is all "no":** a 70% on coding and a 70% on multilingual measure
different things on different scales with different chance rates. Averaging them
produces a number that is not a measurement of anything. Leaderboards are per-category;
there is no composite SKYLA score.

---

## 3. What SKYLA can be benchmarked on today

Being honest about this is the point of the document.

| Category | Status | Reason |
|---|---|---|
| Language modelling | **measured** | bits/token in and out of distribution |
| Coding (function-level) | **weak signal** | 0.333 on a 3-case probe — too small to be a result |
| Arithmetic | **measured at 0.00** | cannot do it |
| Reasoning | **measured at 0.00** | cannot do it |
| General knowledge | **measured at 0.00** | cannot do it |
| Multilingual | **measured, 11.795 bpb** | poor but non-zero |
| Everything else | **not measurable** | the model cannot attempt the task |

Publishing a benchmark score for categories 4, 6, 7, 10–16 would be reporting a model's
failure to attempt a task as a capability measurement. Those are marked
`NOT ATTEMPTED`, which is not the same as 0% and must not be reported as 0%.

---

## 4. Immutable evaluation sets

| Rule | Implementation |
|---|---|
| Eval sets are content-hashed | `dataset_version` is a SHA-256 of the file, recorded per run |
| Eval sets are never edited | a correction means a new version; the old one stays |
| No tuning on public test answers | enforced by keeping test partitions out of every dev loop; fresh partitions are never tuned against (M16 rule) |
| Source-group splitting | a document's variants stay in one partition |
| Contamination check | 13-gram overlap + corpus fingerprint. **Known limitation: this does not catch paraphrase or translation.** G-EVAL-3 open. |

A fingerprint-only check is explicitly **not** sufficient evidence of no
contamination. It is one check among several, and its limits are recorded rather than
papered over.

---

## 5. Contamination risk by category

| Category | Risk | Why | Mitigation |
|---|---|---|---|
| General knowledge | **high** | the facts are on the open web | hold-out by source, not by string |
| Mathematics | medium | competition problems circulate | generate fresh problems from templates |
| Coding | **high** | solutions are indexed | fresh problems, private test suites |
| Long context | low | synthesised documents | generate at eval time |
| Multilingual | medium | parallel corpora leak | hold out whole languages |
| Arena preference | low (different failure) | votes are fresh but sparse | sample-size floors |

---

## 6. Human review

| Tier | What it can claim | Requirement |
|---|---|---|
| Machine-scored only | "passed N/M tests" | dataset hash + protocol + trials |
| Machine + 1 human | "one reviewer judged…" | reviewer identity recorded, disagreements kept |
| Machine + ≥2 independent humans | "human-evaluated" | inter-rater agreement reported |
| **No human review** | **cannot claim quality** | — |

**Current state: no human has reviewed output. L5 is BLOCKED.** Any statement about
output *quality* — as opposed to loss, bits/token, or test pass rate — is therefore not
made anywhere in this project.

---

## 7. Arena results

| Rule | Reason |
|---|---|
| Anonymous pairwise | identity must not influence the vote |
| Verified model identity in the record | provenance |
| Per-category leaderboards | cross-category comparison is meaningless |
| Minimum sample floor before a model appears | a few votes must never produce a ranking |
| Confidence intervals on every rating | BT gives them; withhold the point estimate otherwise |
| Bradley–Terry / Elo | validated against a closed form (90/10 → 0.03212 vs 0.03000; 30/30 → 0.06455 exact; degenerate → `identified: false`) |
| Separate from capability benchmarks | **preference ≠ correctness** |
| No fabricated battles, no model impersonation | prohibited |

**Internal leaderboard ≠ frontier competitiveness.** The Arena measures what users
prefer among the models *it* serves. It says nothing about how those models compare to
anything outside.

---

## 8. External comparison

Permitted only when:

1. The external result is **authorised and verifiable** — a published leaderboard with
   a documented protocol, or a public API under its terms.
2. Attribution is **exact**: model name, version, date, and the protocol under which the
   number was produced.
3. The comparison is **like-for-like**: same benchmark version, same split, same
   prompt protocol, same sampling.
4. Model identities are **never fabricated** and results are never extrapolated from a
   different setting.

Where any of these fail, the external number is cited as context and **not** compared
numerically to ours. "We score 5.668 bits/token and GPT-4 scores 0.9 on MMLU" is not a
comparison; it is two unrelated numbers in one sentence.

---

## 9. Uncertainty and sample size

| n (tasks × trials) | 95% CI half-width at p=0.5 | Usable for |
|---|---|---|
| 10 | ±0.31 | nothing — do not report |
| 100 | ±0.10 | gross sanity checks |
| 400 | ±0.049 | coarse comparison |
| 1,000 | ±0.031 | a real result |
| 10,000 | ±0.0098 | fine distinctions |

At the sample sizes this project can currently afford, differences under ~10 percentage
points are not resolvable. Any claim of a smaller difference is noise.

---

## 10. Status

| Item | State |
|---|---|
| Record schema defined | yes |
| Immutable eval sets | yes for language modelling; no others exist |
| Contamination checking | fingerprint + 13-gram; paraphrase blind spot open |
| Human review | **none — L5 blocked** |
| Per-category leaderboards | not built |
| Cross-category composite score | **deliberately absent** |
| External comparison | **none made** |
| Frontier claim | **none made** |

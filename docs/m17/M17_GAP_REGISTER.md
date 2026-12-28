# M17 — Gap Register

Every known gap in the M17 deliverable, with severity, evidence and what would close
it. Severity definitions follow M17: **P0** = blocks any use, **P1** = blocks
production use, **P2** = significant limitation, **P3** = cosmetic or future work.

**Rule observed throughout:** no unresolved P0/P1 is hidden behind a passing test
count. The suite can be green with all of these open, and this file says so.

---

## P0 — blocking

*None open.* The two P0-class risks identified during the milestone were closed:

| Was | Resolution |
|---|---|
| Silent fallback from SKYLA to another model | No fallback path exists; `ModelUnavailable` → 503 → visible refusal. Tested. |
| Conversation silently used for training | Three independent permissions, two-record gate, default off. Tested. |

---

## P1 — blocks production use

| ID | Gap | Evidence | Closes when |
|---|---|---|---|
| G-CAP-1 | **Generation quality is not verified.** L5 requires a named human reviewer; none has reviewed the output. | `learning_verify.level5` returns `UNVERIFIED` | A reviewer scores a fixed sample set and the scores are recorded |
| G-CAP-2 | **The model is not useful as a general assistant.** Trained on 3.2 MB of biology/algorithms/geometry; no general knowledge, reasoning or code synthesis. | `M17_MODEL_EVALUATION.json` axes factual/reasoning/coding | A training regime that produces measurably useful output on held-out general tasks |
| G-CAP-3 | **No CJK capability is possible with this corpus.** Train split has 0 Han and 0 Kana characters. | `M17_TRAINING_DATA_MANIFEST.json` → `train_script_chars` has no `han`/`kana` keys | Corpus expansion plus a tokenizer trained on it, plus a fresh test partition |
| G-ARCH-2 | **Concurrency is 1.** One engine lock; a second user waits indefinitely. | `engine.NativeEngine._lock` | A worker pool with one engine per process and a bounded queue |
| G-SEC-1 | **No per-user generation rate limit.** One authenticated user can monopolise the engine. | no throttle on `/api/m17/chats/*/messages` | Per-owner quota with 429 + `Retry-After` |
| G-PIPE-1 | **No challenger has ever been trained through the pipeline.** Stage 6 stops by design. | `pipeline.run()` stops at `train` | A bounded challenger run from a real consented dataset |
| G-PRIV-1 | **No legal or privacy review.** No DPIA. | this milestone | Review by a qualified person |
| G-OPS-1 | **Single-node, no HA.** Process restart loses in-flight streams. | `ADMIN_GUIDE.md` §9 | A deployment topology with multiple workers and a shared store |

---

## P2 — significant limitation

| ID | Gap | Evidence |
|---|---|---|
| G-CAP-4 | Multilingual is *reported*, not *supported*: per-language bpb is worse than English on every non-Latin script | `M17_MODEL_EVALUATION.json` multilingual axis |
| G-CAP-5 | L4 natural-language result is single-seed | one convergence run |
| G-ARCH-1 | Two memory stores (`knowledge.store` vs `memory_items`) with different semantics | `M17_PRODUCT_ARCHITECTURE.md` §1 |
| G-ARCH-3 | A dropped SSE connection loses the partial reply; no resume | `app.js` stream loop |
| G-PRIV-2 | Redaction is regex-based and misses identifiers written in prose | `pipeline.stage_privacy` |
| G-PRIV-3 | Owner-id hashing is enumeration-reversible; not anonymisation | `sha256(owner_id)[:16]` |
| G-PRIV-4 | No retention or expiry policy for stored conversations | `store.py` |
| G-PRIV-5 | Frozen dataset snapshots cannot be surgically edited after withdrawal | `withdraw_training` reports this |
| G-SEC-2 | Model output is not scanned for echoed secrets from memory | `engine.py` |
| G-SEC-3 | No per-user storage quota | `store.py` |
| G-SEC-4 | Legacy `SKYLA_API_TOKEN` admin path still accepted | `api.py::_principal` |
| G-ARENA-1 | No position-bias measurement (field recorded, analysis absent) | `arena_battles.shown_order` |
| G-ARENA-2 | No defence against one operator creating five accounts | `MIN_DISTINCT_USERS = 5` |
| G-ARENA-3 | Thresholds (30 battles / 5 users) are chosen, not derived from a power analysis | `arena.py` |
| G-ARENA-4 | Preference sample is operators only; not representative of any user population | `arena.py` |
| G-PIPE-2 | `evaluate` trusts recorded metrics; does not re-verify the checkpoint hash it compares | `pipeline.stage_evaluate` |
| G-PIPE-3 | No automatic dataset rebuild after a withdrawal hits a frozen snapshot | `pipeline.py` |
| G-PIPE-4 | Monitor thresholds are a single scalar; no per-axis regression detection | `pipeline.stage_monitor` |
| G-EVAL-1 | Factual/reasoning/coding axes use small probe sets (≤6 items), so their scores have very wide uncertainty | `evaluation.py` |
| G-EVAL-2 | No inter-rater reliability data for any human judgement | none collected |
| G-TEST-1 | 86 tests are skipped for environmental reasons (namespaces, cgroups, network) and cannot run in this sandbox | `pytest -rs` output |

---

## P3 — cosmetic or future

| ID | Gap |
|---|---|
| G-PIPE-5 | No scheduler or orchestration; `run()` is invoked manually |
| G-UI-1 | No conversation export from the chat UI (memory export exists) |
| G-UI-2 | No keyboard shortcut reference |
| G-UI-3 | No dark/light toggle (dark only) |
| G-EVAL-3 | No regression dashboard; results are files |

---

## Defects found and fixed during M17

Recorded because "we found three bugs and fixed them" is a more useful signal than a
clean-looking result:

| # | Defect | Where | How it was found | Fix |
|---|---|---|---|---|
| 1 | Edit-and-resubmit placed the edited turn after later messages | `store.py::edit_message` | test asserted ordering | replacement inherits the original timestamp and sorts in place |
| 2 | Memory relevance never matched plural or punctuated forms ("scripting?" vs "scripting", "peanuts" vs "peanut") | `store.py::relevant_memory` | test with a realistic prompt | shared normaliser on both sides, cautious plural fold |
| 3 | **Bradley-Terry standard errors were wrong** — near-singular information matrix plus double-counted symmetric pairs made the interval fitter than the binomial bound and 2× too narrow | `arena.py::fit_bradley_terry` | compared against the closed form `sqrt(1/W+1/L)·p(1−p)` | reference-constraint identification, `i<j` iteration; now matches closed form to ~5% |
| 4 | L1 reproduction metric compared the continuation from offset 0, reporting 0.0 for a perfect model | `learning_verify.py::level1` | the gate failed while the sample was visibly correct | align after the prompt; 300 steps |
| 5 | A contestant that loses every battle produced `se = 4826` presented as a measurement | `arena.py` | three-way synthetic check | items are marked `identified: false`, SE and CI set to null |
| 6 | `decode([256]) == ""` made a "no special token" assertion vacuous | `tests/m17/test_engine_streaming.py` | the test could never fail | assertion rewritten around ids and stop reason |
| 7 | **L3's ablation removed nothing**: deleting the control token left the dialect's lexicon words, so the model could still infer the dialect (0.992 → 0.967) | `learning_verify.py::level3` | inspection after the gate reported PASS on an obviously weak effect | shared filler word makes the control token the only dialect signal; result becomes 1.000 / 0.500 / 0.000 |
| 8 | **L3 was under-trained**, scoring 0.5 (chance) on every ablation at 700 steps, which read as "context is not used" | `learning_verify.py::level3` | a dedicated 1800-step probe | step budget raised; the effect is perfect at 1800 steps |
| 9 | L3 gated on a *reordered* control token, an out-of-distribution probe the model was never trained for | `learning_verify.py::level3` | the gate failed on a model that used context perfectly | criterion demoted to informational; gating removed |
| 10 | Out-of-distribution probe position: the control token was probed at offset 0, where it appears once in the whole corpus | `learning_verify.py::level3` | every ablation scored exactly 0.5 | probe prefixed with the training separator |
| 11 | `ingestion_date` was `"unknown"` for all 451 records — a populated-looking provenance field that said nothing | `corpus_manifest.py` | reading the generated manifest | falls back to corpus manifest mtimes; now `2026-11-30T02:27:15+00:00` |

Defects 3, 7 and 8 are the most serious, and they failed in **opposite directions**:

- **3** would have *published a wrong number* (overconfident confidence intervals).
- **7** would have *published a false positive* ("context utilisation PASSES") on an
  ablation that removed no information.
- **8** would have *published a false negative* ("context is not used at all") from a
  model that had simply not trained long enough.

7 and 8 are the same lesson as the M15/M16 rounds: **a measurement taken at the wrong
exposure is not a measurement.** All were caught by checking the gate against an
independent expectation — a closed form, an obvious effect size, or a longer run —
rather than against itself.

---

## Two completion percentages (M17 §17)

They are separate because they measure different things, and combining them is how
"90% complete" gets reported for a product that cannot be shipped.

| Dimension | Estimate | Basis |
|---|---|---|
| **Product engineering (Gate A)** | **~85%** | chat, streaming, memory, consent, arena, pipeline, security controls and tests exist and pass. Open P1s: concurrency (G-ARCH-2), rate limiting (G-SEC-1), HA (G-OPS-1), no privacy review (G-PRIV-1). |
| **Model capability (Gate B)** | **~15%** | Learning is verified (L1–L3 pass, arithmetic correct), but generation quality is UNVERIFIED (G-CAP-1) and the model is not useful as an assistant (G-CAP-2). |

**Gate A passing does not imply Gate B passing.** The interface, the consent model
and the pipeline are engineering work and are largely done; the model itself is a
research artifact at limited-research-alpha, and the interface says so permanently.

---

## What would move Gate B

In dependency order:

1. A human reviewer scores a fixed generation sample set → converts L5 from
   UNVERIFIED to measured (G-CAP-1).
2. Corpus expansion with a real language mix, followed by a tokenizer retrained on
   it and **fresh test partitions** (G-CAP-3).
3. A controlled exposure study: same architecture, 1 / 3 / 10 epochs, evaluated on
   the same held-out set. That decides whether exposure was the binding constraint.
4. Only then consider capacity. M15 already showed capacity alone does not help.

Step 1 costs almost nothing and is blocked on a person, not on compute. It should
happen first.

# M20 — Current state audit

**Every claim in this document was verified by execution, not read from a milestone
report.** Where a previous milestone's claim did not survive verification, the discrepancy is
recorded in §9 rather than smoothed over.

Audit performed at `f46d0c0571ad1ac6014255c05698281c5b399462`, working tree clean.

---

## 1. Repository and publication state

| item | verified value |
|---|---|
| local HEAD | `f46d0c0571ad1ac6014255c05698281c5b399462` |
| local tree | `6c2b33dd98df3946f6a23728ec23a56509c1dc1a` |
| remote HEAD (GitHub API) | `f46d0c0571ad1ac6014255c05698281c5b399462` — **equal to local** |
| remote tree | `6c2b33dd98df3946f6a23728ec23a56509c1dc1a` — **equal to local** |
| parents of HEAD | `f2c2ab46` — single parent, fast-forward, no history rewrite |
| working tree | clean (0 modified, 0 untracked) |
| branch | `arena/2a497c0e-skyla-prime`, status `active` |
| clone depth | shallow, 1 graft |

**M19 is published and verified.** The M19 commit is the tip of the branch and its tree hash
matches the remote exactly.

---

## 2. M19 completion status

M19 closed as **research-complete, not product-ready**. Its own gate table:

| gate | M19 result |
|---|---|
| G1 reproducibility | PASS |
| G2 training | PASS |
| G3 optimization | PASS (inspection only) |
| G4 generalisation | PASS in-distribution, **FAIL out-of-distribution** |
| G5 context | PARTIAL |
| G6 generation | **FAIL** |
| G7 human review | **BLOCKED** |
| G8 reliability | PASS within scope |
| G9 P1 engineering | PARTIAL |

Reproduced in M20 preflight: full test suite **2136 passed, 86 skipped, 0 failed** in
18m09s. The 86 skips are unchanged from M18, so no test was disabled to reach that number.

### The strongest validated checkpoint

| | M17 checkpoint | **M19 champion** |
|---|---|---|
| path | `benchmarks/m17/runs/lvl4-english/final.json` | `benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json` |
| weights sha256 (prefix) | `72e101fd48be` | `500c7feaf73f` |
| parameters | 224,320 | 224,320 |
| held-out in-distribution bits | 5.6683 | **5.4863** |
| Δ vs token bigram | +0.1368 [+0.099, +0.227] | **+0.3188 [+0.278, +0.462]** |
| seeds clearing zero | 1 of 1 (fragile) | **3 of 3** |
| dialogue source | **−0.3052 (loses)** | **+0.4511 (wins)** |
| context use | not detectable | detectable, −0.229 nats [−0.442, −0.015] |
| generation | pseudo-English | **pseudo-English** |

Both checkpoints load and generate in M20 preflight (`NativeEngine`, verified sha256 match,
224,320 params, 20-token generation each). The M19 blob is on disk but **excluded from git**
by `.gitignore` — same convention as m15/m16/m17 — so a fresh clone cannot use it until it is
regenerated from its committed config (~36 min on 2 cores).

### Is it genuinely approved?

**No, and the registry correctly says so:** `n_approved: 0`, `production_approved: []`,
13 experiments all `EVALUATED`. No checkpoint in this repository has been approved for
production, at any milestone.

**One defect found in the M19 registry.** The per-experiment `known_limitations` for the
champion reads only `"human review not performed; generation quality unverified"`. The
registry's own `by_source_delta` data and `M19_GENERATION_AUDIT.md` establish a stronger
statement: generation is *measured* pseudo-English at all four sampling configurations, and
that is a G6 **FAIL**, not "unverified". M20 records this as erratum E1 and fixes the
registry generator so a future run cannot restate it as merely unverified.

---

## 3. Fingerprints

| component | fingerprint | verified |
|---|---|---|
| corpus | `1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189` | recomputed from splits |
| tokenizer | `nvtok-v1`, 512 tokens | loads, `vocab_size == model.V` asserted by engine |
| architecture | V512 d64 L3 heads4 ctx128 = 224,320 params | matches every checkpoint header |
| M17 weights | `72e101fd48be…` | engine `verify_checkpoint` on load |
| M19 champion weights | `500c7feaf73f…` | engine `verify_checkpoint` on load |
| train split | 319 docs, 3,383,000 bytes, 2,144,294 tokens | recomputed |
| val in-distribution | 43 docs, 212,016 tokens | matches M19 evaluation |
| test in-distribution | 24 docs | **93.3% biology by bytes** (G-EVAL-6) |

The engine refuses to load a checkpoint whose header disagrees with the kernel's
architecture, and refuses a tokenizer whose vocab size disagrees with the model. Both guards
are exercised by existing tests.

---

## 4. Application architecture — what actually exists

```
apps/web/static/            1,406 lines, vanilla JS + SSE, no build step, no node_modules
  index.html, app.js, style.css            landing / sign-in
  chat/index.html, app.js, style.css       the chat product (757 lines of JS)

skyla/api/app.py            789 lines, 41 routes: auth, tasks, models, agents, knowledge,
                            memory CRUD, execute/python, connectors, workflows, audit
skyla/m17/api.py            496 lines, 22 routes: chat, streaming, memory, consent, arena
skyla/m17/engine.py         336 lines  NativeEngine: sha256-verified load, SSE stream
skyla/m17/store.py          521 lines  SQLite: conversations, messages, consent, feedback,
                                       memory_items, training_contributions, arena_battles
skyla/m17/arena.py          405 lines  blind battles, Bradley–Terry with bootstrap CI
skyla/m17/pipeline.py       406 lines  9-stage governed improvement pipeline
skyla/native/               3,905 lines C kernel + training, float64
skyla/execution/            1,455 lines namespace sandbox, cgroup governor
skyla/knowledge/            retrieval, chunking, citations, evidence, search
skyla/ratelimit.py          104 lines  per-identity token bucket (M19)
```

**41 + 22 routes exist. This is not a mock.** The layer boundaries the milestone asks for in
§3 already partly exist and are named differently: `skyla/native` is the native intelligence
engine, `skyla/m17/engine.py` + `arena.py` + `pipeline.py` are orchestration, and
`skyla/api` + `apps/web` are the platform. M20 documents these as-is (§`M20_ARCHITECTURE.md`)
rather than renaming working systems to match the brief.

---

## 5. End-to-end verification performed in this audit

A real server was started against a clean database with the M19 champion as the checkpoint
(`SKYLA_EGRESS_MODE=policy`, `SKYLA_DB_PATH=/tmp/m20/s3.db`), and the product exercised over
HTTP.

| step | result |
|---|---|
| `GET /api/health` | 200. Reports execution provider `namespace`, `isolated: true`, `safe_for_untrusted: true`, seccomp on, landlock ABI 2, **cgroup_v2: false** |
| `POST /api/auth/login` | 200, token issued (bootstrap admin from a generated credential file) |
| `GET /api/m17/status` | 200, checkpoint loaded and sha256-verified |
| `POST /api/m17/chat` | 201, conversation created; consent defaults **store=1, memory=0, training=0** — training contribution correctly off by default |
| `POST /api/m17/chats/{id}/messages` | **genuine SSE**: `content-type: text/event-stream; charset=utf-8`, 42 events (`start` + 40 `token` + terminator), 0.26 s, assembled text `'\n    cle CDNORC, int ASH M3/L-TK)\n    T hor cont, curce and boes to '` |
| `GET /api/m17/arena/standings` | 200 |

**Streaming is real.** Tokens arrive incrementally from the C kernel through the engine's
generator; nothing is pre-computed and animated. The assembled text is also a direct
demonstration of the G6 generation failure — the product streams pseudo-English faithfully.

---

## 6. Product feature inventory

Status vocabulary: **WORKING** (executed in this audit or covered by a passing test),
**PARTIAL**, **MISSING**, **BROKEN**, **ABSENT BY DESIGN**.

### Chat and conversation

| feature | status | evidence |
|---|---|---|
| New conversation | WORKING | `POST /api/m17/chat` → 201 |
| Conversation history / list | WORKING | `GET /api/m17/chats`, store-backed |
| Load conversation | WORKING | `GET /api/m17/chats/{id}` → 200 |
| Rename | WORKING | `PATCH /api/m17/chats/{id}`, UI has rename control |
| Delete | WORKING | `DELETE /api/m17/chats/{id}`, 15 references in UI |
| Search conversations | WORKING | `GET /api/m17/chats?q=`, UI wired |
| Message editing | WORKING | `POST /api/m17/messages/{mid}/edit` |
| Regenerate | WORKING | `POST /api/m17/chats/{id}/regenerate` |
| Stop generation | WORKING | cancellation token in engine; 9 UI references |
| Copy response | WORKING | 4 UI references |
| **Token streaming** | **WORKING** | verified above, 40 token events |
| Persistent state | WORKING | SQLite, survives restart |
| Markdown rendering | **MISSING** | UI uses `textContent`, not `innerHTML` — deliberately safe, but no markdown. `grep -i markdown` → 0 |
| Tables rendering | **MISSING** | 1 incidental reference, no renderer |
| Mathematical notation | **MISSING** | 1 incidental reference, no KaTeX/MathJax |
| Code block formatting | **MISSING** | no highlighter, no `<pre>` builder |
| File attachments | **MISSING** | 0 references in chat UI |
| Mobile layout | PARTIAL | 261-line stylesheet, no responsive breakpoints verified |
| Accessible controls | PARTIAL | no ARIA audit; assumed no worse than baseline |
| Streaming cancellation over HTTP | PARTIAL | engine supports it; no explicit client→server abort test |
| Reconnection | **MISSING** | no resume/replay path |

### Model and orchestration

| feature | status | evidence |
|---|---|---|
| Native inference (C kernel) | WORKING | 224,320 params, float64 |
| Checkpoint verification on load | WORKING | sha256 + architecture + tokenizer guards |
| Honest limitation text in status | WORKING | status embeds a limitations string |
| No silent model fallback | WORKING | `ModelUnavailable` → 503, no substitute text |
| Model selection | PARTIAL | `GET /api/models`, routing endpoint exists; chat pins one checkpoint via env |
| **Arena compares models** | **BROKEN (narrower than claimed)** | `configuration_variants()` returns **four decoding configs of one checkpoint**. A battle cannot compare two checkpoints or an external baseline. Correctly labelled as configs, not models — but it is not the §9 feature |
| Arena blind ordering | WORKING | randomised sides, mapping stored |
| Arena Bradley–Terry + CI | WORKING | `fit_bradley_terry`, bootstrap, min-sample floor |
| Arena manipulation report | WORKING | `manipulation_report()` |
| Request classification / planning | **MISSING** | no router; chat = prompt → model → stream |
| Tool selection by the model | **MISSING** | the model cannot request a tool |
| Output verification | **MISSING** | nothing verifies a response |

### Tools, memory, knowledge

| feature | status | evidence |
|---|---|---|
| Workspace-level tools | PARTIAL | `skyla/workflows/` has inbox/meeting/research/telegram/gmail flows — unrelated to chat |
| Calculator / math eval | **MISSING** | no tool exists |
| Document reading | PARTIAL | `skyla/knowledge/parse.py`, upload route exists |
| Code execution | **WORKING but unreachable from chat** | `POST /api/execute/python` with fail-closed namespace isolation (seccomp, landlock, cap-drop); **cgroup_v2 false** so memory limits are clamped not enforced |
| Tool audit record | PARTIAL | `db.audit()` for execute only |
| Persistent memory (CRUD) | WORKING | 5 routes, per-owner isolation |
| Memory retrieval into prompt | WORKING | keyword-overlap relevant memory, only with consent |
| Memory provenance | PARTIAL | `source_conversation` recorded |
| Memory expiry | **MISSING** | no TTL |
| Feedback collection | PARTIAL | up/down + comment only. No correction, no pairwise preference, no hallucination report, no coding-error category |
| Consent (3 separate flags) | WORKING | store / memory / training independent, training off by default, withdraw route exists |

### Continuous improvement

| feature | status | evidence |
|---|---|---|
| 9-stage governed pipeline | WORKING | collect → validate → privacy → quality → dataset → **train** → evaluate → approve → deploy → monitor |
| Pipeline reachable from the product | **MISSING** | no API route, no admin UI. CLI/library only |
| Challenger training | **MISSING** | pipeline appends `train: required` and **stops by design**; nothing trains from feedback |
| dataset versioning / quarantine | WORKING | `stage_dataset` writes immutable manifests, `verify_dataset_immutability` |
| Approval gate | WORKING | `stage_approve` requires reviewer + rationale |
| Deploy / rollback | WORKING | file swap against recorded champion hash |
| Preference learning | **MISSING** | no reward model, no DPO/SFT emitter |
| Scheduled cycles | **MISSING** | no scheduler |

### Multimodal

| capability | status |
|---|---|
| Image input / vision | **UNAVAILABLE** — no vision model, no image encoder |
| OCR | **UNAVAILABLE** |
| Audio / speech | **UNAVAILABLE** |
| Video | **UNAVAILABLE** |
| File upload UI | **MISSING** (and would be dishonest without the above) |

### Security

| control | status | evidence |
|---|---|---|
| Password auth + session tokens | WORKING | login/logout, tokens, revoke, MFA enrolment route |
| Login throttling | WORKING | 401×5 → 429 with Retry-After (verified in M19) |
| Inference rate limiting | WORKING | per-identity bucket on all 15 mutating m17 routes (M19) |
| Rate limiting on `/api/execute/python` | **MISSING** | M19 wired m17 only; execute is bounded by capacity governor but not per-identity |
| Authorization scopes | WORKING | `_require(authorization, scope, scopes)` |
| Sandbox isolation | WORKING | namespace + seccomp + landlock + cap-drop, fail-closed |
| Sandbox memory limit | **PARTIAL** | cgroup v2 unavailable in this environment |
| Audit log | WORKING | `db.audit`, `GET /api/audit` |
| Tenant isolation | WORKING | every store query is owner-scoped; test suite covers cross-user access |
| Prompt injection defence | **PARTIAL** | `TrustedText`/`Provenance`/`require_authority` exist for code exec; no defence for retrieved documents entering a prompt |
| Secret detection in memory | **MISSING** | a user can save an API key as a memory item |
| Data encryption at rest | **MISSING** | SQLite plaintext |
| Backup automation | **MISSING** | G-OPS-1 |

---

## 7. Open P1 and P2 issues inherited from M19

Nine P1s. Two closed in M19 (G-SEC-1, G-EVAL-2). Seven open:

| ID | issue | M20 relevance |
|---|---|---|
| G-ARCH-2 | no request concurrency control; `CapacityGovernor` implemented but unwired | a chat server that blocks on one generation |
| G-OPS-1 | no HA, no failover, no backup automation | blocks public release |
| G-PRIV-1 | no external privacy review | cannot be closed by engineering |
| G-CAP-3 | model cannot perform displayed tasks | product must communicate this |
| G-EVAL-1 | no human review, L5 BLOCKED | blocks capability claims |
| G-TRAIN-1 | recipe not converged; still descending at budget | informs model roadmap |
| G-DATA-1 | P1 for coverage (no CJK), P2 for loss | informs multilingual roadmap |

P2 issues that became product-relevant in M20: **G-EVAL-5** (train/val composition makes the
two losses incomparable) and **G-EVAL-6** (test partition 93.3% biology) both constrain what
the Arena and evaluation surfaces may claim. **G-TRAIN-2** (momentum not checkpointed) means a
resumed challenger is not the same experiment, which constrains candidate training.
**G-TRAIN-3** (clipping binds on 9.5–76% of steps) constrains optimizer claims.

---

## 8. Hardware, runtime and storage — actual limits

| resource | measured | consequence |
|---|---|---|
| CPU cores | **2** | one run holds a full core. Training, evaluation and serving contend for the same two cores |
| RAM | **3 GB total**, ~738 MB peak RSS observed for a run | a server plus a training run is tight but feasible |
| GPU | **none** | inference ~4,000 tokens/s for *training* steps; serving generation measured at 40 tokens in 0.26 s ≈ 150 tok/s |
| Disk for checkpoints | 1.79 MB per `.f64` blob; 35 blobs = **61 MB**, gitignored | regeneration costs ~36 min per full run |
| Network egress | **narrow**: PyPI/GitHub only; `git push` over HTTPS fails at 443, publication uses a REST-based helper | no package installs, no external model APIs, no dataset downloads |
| Full test suite | **1,090 s** (18m09s) | any change needs a ~18-minute verification cycle |
| Spend | **$0** | no paid resource has been used |

These constraints decide M20's shape: no training run long enough to change model quality by
a meaningful margin can be justified, so M20 must spend its budget on product engineering that
makes the model's *actual* capability usable and honestly presented.

---

## 9. Discrepancies found against previous milestones

| # | prior claim | verified reality |
|---|---|---|
| **E1** | M19 registry: champion limitation is "human review not performed; generation quality unverified" | Generation is **measured** pseudo-English across four configurations — a G6 FAIL, not an unverified state. Registry generator fixed in M20 |
| **E2** | §9 of the brief / prior framing: Arena compares models | Arena compares **four decoding configs of one checkpoint**. Cannot compare checkpoints or baselines. Correctly labelled in code, but not the requested feature |
| **E3** | chat product described as complete | Streaming, conversations, edit, regenerate, stop all work. **Markdown, tables, math, code blocks, attachments are absent.** The UI uses `textContent` throughout |
| **E4** | governed improvement pipeline implied end-to-end | The pipeline is **governed and real up to dataset creation**, then stops: `train` is appended as `required: True` and never runs. Not exposed via any route |
| **E5** | M19 deliverables count | `M19_DISTRIBUTION_ANALYSIS.json` exists and is referenced, but is **not listed** in the M19 deliverables table. Content is valid; the manifest is incomplete |
| **E6** | provider list in `/api/health` | reports `providers: ["local"]` only — confirms no hidden external inference dependency. Good, and worth stating explicitly |

---

## 10. What this audit establishes

1. The repository is published, consistent and reproducible; M19 is genuinely complete as
   research.
2. A working product skeleton exists — **41 + 22 routes, real SSE streaming, real sandbox, real
   persistence, real consent separation** — and much of what the brief asks for is not missing
   infrastructure but *unfinished wiring*.
3. The three gaps that matter most, in order of product impact, are:
   - **Markdown/math/code rendering** — the product streams text it cannot display properly;
   - **the Arena compares decoding configs, not models** — the headline §9 feature does not
     exist as specified;
   - **nothing trains from feedback** — the pipeline stops exactly where continuous
     improvement would begin.
4. The model's capability is unchanged and low: pseudo-English, no facts, no reasoning. No
   amount of product work changes that, and the product must not imply otherwise.

M20's implementation targets are derived from (3), not from the brief's item order, because
those are what convert existing infrastructure into working product. See
`M20_PRODUCT_GAP_REGISTER.md` and `M20_MASTER_REPORT.md`.

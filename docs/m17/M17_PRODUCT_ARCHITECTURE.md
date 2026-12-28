# M17 — Product Architecture

Status: implemented. This describes what exists and what it is built on, in the
order a maintainer needs it: request path, components, storage, failure behaviour.

---

## 1. What was reused, and why

M17 was required to use the repository's existing stack. The application was
therefore extended in place rather than rewritten:

| Layer | Existing component | M17 use |
|---|---|---|
| HTTP | `skyla/api/app.py` (FastAPI) | M17 router mounted into the same app |
| Auth | `skyla/auth.py` (sessions, TOTP, scopes, API tokens) | reused unchanged; every M17 endpoint calls `_resolve_user` |
| Throttling | `skyla/throttle.py` | applies to `/api/auth/login` on the M17 surface too |
| Audit | `skyla/db.py::audit` | reused for the pre-existing endpoints |
| DB guard | `skyla/dbguard.py` | runs before any write, unchanged |
| Egress policy | `skyla/egress_client.py` | unchanged; M17 adds no egress |
| Knowledge | `skyla/knowledge/store.py` | personal **memory** stays on this path (tenant-isolated since A-05) |
| Model | `skyla/native/*` (C kernel, tokenizer, training) | the only generation path |

Two *new* SQLite stores were added instead of extending the core schema:

- `data/m17.sqlite` — conversations, messages, consent, feedback, memory items,
  training contributions, arena battles (`skyla/m17/store.py`).
- Nothing else. The core `skyla.db` migration chain was left untouched, because a
  product feature should not risk the reviewed operational schema.

There is a deliberate duplication of *memory* concepts worth naming: the older
`/api/knowledge/memory` endpoints use `skyla.knowledge.store.KnowledgeStore`, while
the M17 memory panel uses `memory_items` in `m17.sqlite`. They are separate because
the M17 memory has different requirements (enable/disable, export, purge, relevance
gating, no automatic writes). Merging them would mean migrating live tenant rows for
no user-visible gain. This is recorded as G-ARCH-1 rather than left implicit.

---

## 2. Request path for a chat message

```
browser (apps/web/static/chat/app.js)
   │  POST /api/m17/chats/{id}/messages   (fetch + ReadableStream)
   ▼
FastAPI  ──►  _resolve_user  →  401 if no valid Bearer token
   │
   ├─ store.get_conversation(cid, owner)   → 404 if not this user's
   ├─ engine.load()                        → 503 model_unavailable (NO fallback)
   ├─ store.add_message(user)
   ├─ _build_prompt()  ── recent 6 turns
   │                   └─ relevant memory ONLY if consent.memory
   └─ StreamingResponse(engine.stream(...))
            │
            ├─ event: start   {conversation_id, model hash, memory_used}
            ├─ event: token   {delta}            ← per real decode step
            ├─ event: done    {message_id, text, telemetry, honesty}
            └─ event: error   {message}          ← never silently swallowed
```

### Why Server-Sent Events over WebSockets

SSE needs no protocol upgrade, works through the existing HTTP path and the
project's egress/proxy assumptions, and is one-directional — which is all a token
stream is. Cancellation uses `AbortController` on the client; the server detects the
disconnected iterator and releases the engine lock when the generator is closed.

---

## 3. Inference runtime (`skyla/m17/engine.py`)

| Concern | Behaviour |
|---|---|
| Checkpoint trust | `verify_checkpoint()` recomputes SHA-256 of the `.f64` blob and compares to the header; also checks `size == 8 × n_params`. Missing hash → refuse. |
| Architecture mismatch | After load, `vocab_size/d_model/n_layer/ctx` are compared to the kernel; a mismatch raises instead of reinterpreting weights. |
| Tokenizer mismatch | `tokenizer.vocab_size != model.V` → refuse. |
| Streaming | `stream()` yields `(delta, record)` per token. The HTTP layer never synthesises text. |
| Cancellation | `CancellationToken` checked before every token; stop reason recorded as `cancelled`. |
| Concurrency | One `threading.Lock` around generation; the kernel owns scratch buffers and is not reentrant. Concurrent HTTP requests queue. |
| Context overflow | Left-truncated, and `dropped_context_tokens` is reported to the UI, which shows a visible warning on the message. |
| Sampling | temperature / top-k / repeat penalty; greedy is fully deterministic and tested as such. |
| Telemetry | prompt tokens, generated tokens, dropped tokens, duration, tokens/s, stop reason, U+FFFD count, distinct-2, longest 4-gram repeat. |

**No fallback exists anywhere in this module.** There is no HTTP client import, no
provider registry, and no "if generation is poor, retrieve instead" branch.
`ModelUnavailable` propagates to a 503 and the UI renders a failure.

---

## 4. Persistence (`skyla/m17/store.py`)

```
conversations ──1:N── messages
      │                  └── deleted=1 on edit/delete (append-only audit trail)
      ├──1:1── consent  (store / memory / training, independent booleans)
      ├──1:N── training_contributions (opted_in_at, withdrawn_at, dataset_snapshot)
      └──1:N── arena_battles (independent of chat; prompt+two decodes+vote)

memory_items        (owner-scoped, enable/disable, never auto-created)
feedback            (message-scoped, up/down + optional comment)
```

File permissions: directory `0700`, database `0600`, WAL/SHM `0600`
(`::test_database_file_is_not_world_readable`).

Editing a message does not overwrite it: the original is marked `deleted=1` and a
new row records `edited_from`. Regenerate and edit-and-resubmit both truncate the
branch that followed, so a regenerated answer is never stacked on top of the answer
it replaced.

---

## 5. Interface (`apps/web/static/chat/`)

Three files, no build step, no framework:

| File | Size | Contents |
|---|---|---|
| `index.html` | structural shell | sidebar, message log, composer, modal, toast |
| `style.css` | design system | CSS variables, dark theme, breakpoint at 820px, reduced-motion support |
| `app.js` | behaviour | SSE parsing, chat CRUD, memory, consent, arena |

M17 UI requirements and where they live:

| Requirement | Implementation |
|---|---|
| New chat | "＋" → `POST /api/m17/chat` |
| History | sidebar list, ordered by `updated_at` |
| Rename | pencil → `PATCH` |
| Delete | bin → `DELETE` with confirm |
| Search | input → `?q=` (title **and** message body) |
| Timestamps | per item: date + HH:MM |
| **Real streaming** | `ReadableStream` parse of `event: token`; text appended only on arrival |
| Stop | `AbortController`, server records `cancelled` |
| Regenerate | truncates branch, re-decodes |
| Edit + resubmit | modal, appends replacement, truncates branch |
| Copy | `navigator.clipboard`, failure surfaced |
| Thumbs up/down + comment | `POST /api/m17/messages/{id}/feedback` |
| States | empty, streaming, error, model-unavailable, stopped |
| Model version | header pill with parameter count; SHA-256 and limits in Settings |
| Responsive | single column < 820px, sidebar becomes an overlay |

### Honest error states

The capability banner is shown **permanently**, not only on failure:

> Limited research alpha — SKYLA is a small model trained from scratch on a tiny
> English corpus. It produces locally plausible word sequences, not reliable facts,
> arithmetic, or reasoning. Verify anything you rely on.

When the checkpoint is missing, the banner turns red, the header pill reads "model
unavailable", and sending returns a visible refusal. Nothing is substituted.

---

## 6. Evaluation, pipeline, arena

- `skyla/m17/evaluation.py` — six axes, no blended score.
- `skyla/m17/pipeline.py` — ten stages, gate between each, human approval required.
- `skyla/m17/arena.py` — Bradley-Terry with CI, thresholds, manipulation report.
- `skyla/m17/learning_verify.py` — five learning levels with ordered gates.
- `skyla/m17/corpus_manifest.py` — per-document training-data manifest.
- `skyla/m17/reference_impl.py` — independent forward/backward verification.

Each is documented in its own report; none is a stub.

---

## 7. Resource profile

Measured on the baseline in `M17_BASELINE_MANIFEST.json` (2 vCPU, 3939 MB, no GPU,
no numpy/torch):

| Operation | Cost |
|---|---|
| One forward pass, 128 tokens, 224K params | ~0.09 s |
| One training step, batch 8 × 128 | ~2.1 s (≈490 tokens/s under load) |
| Model load + SHA-256 verify | < 1 s |
| Generation, 80 tokens | several seconds to tens of seconds depending on load |

Consequence: generation is visibly slow, and the UI shows a token counter and a stop
button rather than hiding latency behind a spinner. This is a property of CPU-only
inference at this scale and is not presented as a solved problem.

---

## 8. Known architectural gaps

| ID | Item | Severity |
|---|---|---|
| G-ARCH-1 | Two memory stores (`knowledge.store` + `memory_items`) with different semantics | P2 |
| G-ARCH-2 | Single-process engine lock: concurrency is 1, so a second user waits | P1 |
| G-ARCH-3 | No streaming resume after a dropped connection; a refresh loses the partial reply | P2 |
| G-ARCH-4 | No rate limiting specific to generation (only login is throttled) | P1 |

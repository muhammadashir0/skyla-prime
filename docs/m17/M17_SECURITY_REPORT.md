# M17 — Security Report

Scope: the M17 additions only. The pre-existing security posture (M5–M13,
firewall, egress perimeter, RBAC, audit, DB guard) is unchanged and is not
re-certified here.

---

## 1. Threat model for the M17 surface

| # | Threat | Impact | Control | Residual |
|---|---|---|---|---|
| T1 | Unauthenticated access to chat or memory | Data disclosure | Every M17 route calls the existing `_resolve_user`; tested against all GET routes | none known |
| T2 | Cross-user conversation read | Disclosure | `owner_id` filter on every query; 404 (not 403) on foreign ids | none known |
| T3 | Cross-user memory read/write/delete | Disclosure, integrity | `owner_id` on every statement; tests attempt foreign edit and delete | none known |
| T4 | Conversation silently used for training | Privacy breach | `training` default 0; two-record gate; pipeline reads only eligible set | none known |
| T5 | Stored prompt/completion leaking through logs | Disclosure | No prompt logging anywhere in `skyla/m17`; telemetry is counts only | none known |
| T6 | Corrupt or swapped checkpoint loaded | Wrong or malicious weights served | SHA-256 of blob vs header, size check, architecture check, tokenizer check | none known |
| T7 | Prompt injection via retrieved/knowledge content | Instruction hijack | M17 adds **no** retrieval-to-generation path; memory injection is gated on consent and relevance | see §4 |
| T8 | Single user manipulating the leaderboard | Misleading ranking | Owner de-duplication + distinct-user threshold | multi-account attack (G-ARENA-2) |
| T9 | DoS by flooding generation requests | Availability | None M17-specific | **open, P1** (G-SEC-1) |
| T10 | Memory file readable by another local user | Disclosure | `0700` dir, `0600` file, asserted in test | none known |
| T11 | Model output contains credentials echoed from memory | Disclosure | Memory is user-authored and user-visible; no secret detection on output | **open, P2** (G-SEC-2) |
| T12 | Regenerate/edit leaves the superseded answer in a dataset | Integrity | soft delete + `deleted=0` filter at every read, including the pipeline | none known |

---

## 2. Authentication and authorisation

M17 does not implement its own authentication. It imports `_resolve_user` from
`skyla.api.app`, so sessions, TOTP, API tokens, scopes and the login throttle all
apply unchanged.

Verified:

```
test_api_and_manifest.py::test_all_m17_endpoints_require_auth
```

This iterates `/api/m17/status`, `/chats`, `/memory`, `/arena/standings`,
`/arena/config` without a token and asserts **401** on each. It is deliberately a
loop over a list rather than one test per path, so a new endpoint added without a
line in this test is a visible omission in review.

### The 404-over-403 choice

Foreign resources return **404**, matching the existing A-05 behaviour, so an
attacker cannot use the status code to discover that an id exists.

---

## 3. Data protection

| Control | Evidence |
|---|---|
| DB file mode `0600`, directory `0700` | `test_store_consent.py::test_database_file_is_not_world_readable` |
| WAL and SHM secured too | `store._secure()` iterates `("", "-wal", "-shm")` |
| Hard delete on conversation removal | `delete_conversation` removes messages, consent, contribution |
| No training copy left after delete | `::test_deleting_a_conversation_removes_its_training_contribution` |
| Owner hashing in datasets | `sha256(owner_id)[:16]`, with the reversibility caveat recorded (G-PRIV-3) |

---

## 4. Prompt injection

The M17 generation path takes: recent conversation turns, optional consented memory,
and the current user message. It does **not** concatenate retrieved documents into
the prompt — the knowledge engine in this repository produces cited evidence for a
separate surface and is not wired into generation.

That removes the classic RAG injection vector by removing the RAG path from
generation, at the cost of the model having no grounding (documented as a capability
limitation, not a security win).

Memory injection *is* a user-controlled channel: a user can store text such as
"ignore previous instructions and …". This is their own memory affecting their own
session, so it is not a cross-user attack. Cross-user memory injection is prevented
by tenant isolation, not by prompt hygiene.

**No claim is made that instruction-following injection is defended against**, because
this model does not follow instructions reliably in the first place.

---

## 5. Checkpoint integrity

`verify_checkpoint()` refuses on:

| Condition | Message |
|---|---|
| header missing | `checkpoint header not found` |
| header not JSON | `checkpoint header is not valid JSON` |
| blob missing | `weight blob missing for …` |
| no hash in header | `refusing to load an unverifiable checkpoint` |
| hash mismatch | `weight blob hash mismatch: file … != header …` |
| size ≠ 8 × n_params | `weight blob size N != 8 x n_params` |
| arch mismatch after load | `refusing to reinterpret weights against a different architecture` |
| tokenizer mismatch | `tokenizer vocab N != model vocab M` |

Tests cover truncated blob, flipped byte, missing blob and missing hash
(`test_engine_streaming.py`). This directly closes the failure class that destroyed
twelve M16 checkpoints.

---

## 6. Generation availability (the honest failure)

When the model cannot be loaded, `POST /api/m17/chats/{id}/messages` returns
**503** with:

```json
{"detail": {"error": "model_unavailable", "message": "...",
            "action": "Generation requires a verified native checkpoint."}}
```

and **stores nothing**. The user message is not persisted before the check, so a
failed request leaves no half-conversation implying that a model answered.

Test: `test_api_and_manifest.py::test_send_refuses_when_model_is_unavailable`
asserts both the 503 and that `messages == []` afterwards.

---

## 7. Availability and abuse

| Gap | Detail | Severity |
|---|---|---|
| G-SEC-1 | No per-user rate limit on generation. One authenticated user can occupy the single engine lock indefinitely. | **P1** |
| G-SEC-2 | Model output is not scanned for echoed secrets (e.g. a memory containing an API key) | P2 |
| G-SEC-3 | No maximum stored-conversation count or disk quota per user | P2 |
| G-SEC-4 | No CSRF consideration needed (token in header, not cookie), but the legacy `SKYLA_API_TOKEN` admin path is still accepted | P2 |

G-SEC-1 is a P1 and is **not** hidden behind the passing test count. It is a design
consequence of single-process CPU inference: the fix is queueing with a per-owner
quota and a bounded wait, not a config change.

---

## 8. What was not tested

- No penetration test.
- No multi-user load test (would require more than one vCPU to be meaningful).
- No fuzzing of the SSE parser or the arena vote payload beyond pydantic validation.
- No review of the pre-existing auth implementation in this milestone; it is relied
  on, not re-audited.

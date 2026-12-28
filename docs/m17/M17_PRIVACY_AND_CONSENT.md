# M17 — Privacy and Consent

Status: implemented and tested. Every claim below names the code and the test that
enforces it. Where a claim cannot be fully guaranteed, it says so instead of
implying a guarantee.

> This document describes engineering behaviour, not legal compliance. No data
> protection review has been performed by a qualified person, and nothing here
> should be read as a GDPR/CCPA conformance statement. See §9.

---

## 1. The three permissions, and why they are separate

M17 requires three data permissions that must never collapse into one. The risk of
collapsing them is asymmetric and permanent: a user who clicks "send" cannot
un-send a training contribution, so **using the product must not imply consent to
anything beyond the immediate request**.

| Permission | Storage key | Default | What it allows |
|---|---|---|---|
| Conversation storage | `consent.store` | **on** | The conversation is written to disk so the user can reopen it |
| Personal memory | `consent.memory` | **off** | Facts may be promoted to long-term memory and reused |
| Training contribution | `consent.training` | **off** | Content may enter a *future* dataset, after human review |

Three implementation decisions make the separation structural rather than
documentary:

1. **The default for `training` is 0 at row creation.** `Store.create_conversation`
   inserts the consent row with `memory=0, training=0` in the same statement that
   creates the conversation. There is no window in which a conversation exists
   with an unset training flag.

2. **Two records must agree before content leaves the product boundary.**
   `Store.training_eligible()` requires both `consent.training == 1` *and* a live
   row in `training_contributions` with `withdrawn_at IS NULL`. A single flag flip
   in a future migration cannot enrol a conversation on its own.

3. **The pipeline reads only the eligible set.** `stage_collect` calls
   `store.training_corpus()`, which filters through `training_eligible()`. There is
   no code path that reads `messages` for training without that gate.

Tests: `tests/m17/test_store_consent.py::test_storing_a_conversation_is_not_training_consent`,
`::test_permissions_are_independent`, `::test_training_requires_explicit_opt_in_and_appears_in_corpus`.

---

## 2. Usable with participation off

M17 requires that a user who declines training can still use the product. This is
enforced by a test that performs the full non-training surface with the training
flag at its default:

```
tests/m17/test_store_consent.py::test_product_is_usable_with_training_off
```

It asserts that with `training == 0` the following all succeed: reading messages,
renaming a conversation, saving a memory, and recording feedback. If a future
change made any core feature depend on training consent, that test fails.

---

## 3. Withdrawal, and what it honestly cannot do

`POST /api/m17/chats/{id}/withdraw-training` sets `withdrawn_at` on the
contribution row and clears the consent flag. Two properties matter:

- **Withdrawal is immediate for future datasets.** `training_corpus()` filters
  withdrawn rows, so the next build cannot include the conversation.
- **Withdrawal names what it cannot undo.** When a conversation was already
  included in a frozen dataset, the response lists that snapshot identifier in
  `already_frozen_into` and states that removal from frozen datasets requires
  rebuilding them and *is not claimed*.

This is the honest version of withdrawal. A response that said only "deleted" would
be false the moment a dataset had been built, and the M17 contract forbids claiming
a capability the system does not have.

Test: `::test_withdrawal_reports_what_it_cannot_undo`.

### Deletion

`DELETE /api/m17/chats/{id}` performs a hard delete of messages, the consent row and
the conversation, and marks any training contribution withdrawn. A user deleting a
conversation cannot leave a training copy behind through this path
(`::test_deleting_a_conversation_removes_its_training_contribution`).

---

## 4. Personal memory

| Requirement | Implementation | Test |
|---|---|---|
| Never silently promoted | No automatic extraction anywhere; `add_memory` is only reachable from an explicit user action | `::test_storing_a_conversation_is_not_training_consent` (no write path) |
| User can inspect | `GET /api/m17/memory` and the Memory panel | `test_api_and_manifest.py::test_memory_endpoints_are_per_user` |
| User can edit | `PATCH /api/m17/memory/{id}` | `::test_disabled_memory_is_not_used` |
| User can disable without deleting | `enabled=0` excludes it from retrieval but keeps the record | `::test_disabled_memory_is_not_used` |
| User can delete one | `DELETE /api/m17/memory/{id}` | `::test_cannot_edit_or_delete_another_users_memory` |
| User can purge all | `DELETE /api/m17/memory` | `::test_memory_export_and_purge` |
| User can export | `GET /api/m17/memory/export` (JSON download in the UI) | `::test_memory_export_and_purge` |
| Per-user isolation | Every query carries `WHERE owner_id = ?` | `::test_memory_is_per_user` |
| Used only when relevant | `relevant_memory()` requires content-word overlap with the prompt; no overlap returns `[]` | `::test_memory_is_only_used_when_relevant`, `::test_memory_with_no_shared_terms_returns_nothing` |

**"Only when relevant" is a real constraint, not a nicety.** At a 128-token context
window, injecting every stored fact would both crowd out the actual request and
leak unrelated personal information into every prompt. The relevance gate is
bag-of-words overlap over tokens longer than three characters — deliberately simple
and auditable, and deliberately *not* claimed to be semantic relevance.

---

## 5. What is never stored

- **No prompt or completion is logged** by `skyla.m17.engine`. Telemetry records
  counts and durations only (tokens, tokens/second, stop reason, dropped-context
  count, U+FFFD count). The one place content is persisted is `messages`, under
  the user's own conversation row.
- **No content leaves the machine.** There is no outbound call on the generation
  path; the model is local (`skyla/m17/engine.py` has no HTTP client import). The
  project-wide egress policy from M5/B-01 still applies to every other subsystem.
- **No secrets in the database.** The M17 store holds conversation text, which may
  contain a user's own secrets; the file is `0600` in a `0700` directory
  (`::test_database_file_is_not_world_readable`).

---

## 6. Personal data in training contributions

`stage_privacy` in `skyla/m17/pipeline.py` redacts:

| Pattern | Replacement |
|---|---|
| `password: …`, `api_key=…`, `token: …` | `[redacted-credential]` |
| e-mail addresses | `[redacted-email]` |
| digit runs of 9+ (account numbers, IDs) | `[redacted-number]` |
| phone-shaped sequences | `[redacted-phone]` |

Two failure modes are treated as *refusals*, not successes:

- If identifiers survive redaction (`residual_risk > 0`), the stage fails.
- If more than half of records needed redaction, the stage fails with "the corpus
  is mostly personal data and should not be trained on". A high redaction rate is
  a warning sign about the data, not a demonstration that redaction worked.

Tests: `test_arena_pipeline.py::test_privacy_stage_redacts_identifiers`,
`::test_privacy_stage_refuses_mostly_personal_corpus`.

---

## 7. Anonymisation: what is and is not claimed

Owner identifiers are hashed (`sha256(owner_id)[:16]`) before entering a dataset,
so a dataset does not carry a directly identifying account id.

**This is not claimed to be anonymisation in the legal sense.** Hashing a
low-entropy identifier is reversible by enumeration; conversation text frequently
identifies its author by content alone. The dataset therefore stays inside the
product boundary and does not leave the machine. No claim of "anonymous, therefore
freely shareable" is made anywhere in this milestone.

---

## 8. Consent surface in the interface

The Settings panel exposes each permission as an independent switch with a plain
explanation, plus a separate "Withdraw from future training datasets" action that
reports its result truthfully. The three switches are grouped but not linked —
flipping one does not move another.

Because a checkbox cannot be read as informed consent on its own, the UI states
what each permission does *and* what it does not do ("Saving a conversation never
opts it into training").

---

## 9. Unresolved items carried into the gap register

| ID | Item | Severity |
|---|---|---|
| G-PRIV-1 | No qualified legal/privacy review; no DPIA | P1 |
| G-PRIV-2 | Redaction is regex-based and will miss identifiers in prose (names, addresses written out) | P2 |
| G-PRIV-3 | Owner-id hashing is enumeration-reversible | P2 |
| G-PRIV-4 | No automatic retention/expiry policy for stored conversations | P2 |
| G-PRIV-5 | Frozen dataset snapshots cannot be surgically edited after withdrawal; rebuild is manual | P2 |

These are recorded in `M17_GAP_REGISTER.md` with the same identifiers. None is
hidden behind a passing test count.

# M17 — Arena and Preference Data Schema

Companion to `M17_ARENA_ARCHITECTURE.md`. This file is the schema reference: every
table M17 adds, every column, and the preference dataset format the learning
pipeline consumes.

---

## 1. Storage locations

| Database | Tables | Owner module |
|---|---|---|
| `data/m17.sqlite` | `conversations`, `messages`, `consent`, `feedback`, `memory_items`, `training_contributions`, `arena_battles` | `skyla/m17/store.py` |
| filesystem | `benchmarks/m17/pipeline/dataset-<fp>.json` | `skyla/m17/pipeline.py` |
| filesystem | `benchmarks/m17/pipeline/deployment-<id>.json` | `skyla/m17/pipeline.py` |

Permissions: directory `0700`, files `0600`.

---

## 2. `conversations`

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | uuid4 hex |
| `owner_id` | TEXT NOT NULL | authenticated user id; every query filters on it |
| `title` | TEXT | auto-set from the first user message, truncated to 60 chars |
| `created_at` / `updated_at` | REAL | epoch seconds |
| `origin` | TEXT | `user` |
| `archived` | INTEGER | excluded from listings when 1 |

## 3. `messages`

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | |
| `conversation_id` | TEXT FK → conversations, `ON DELETE CASCADE` | |
| `role` | TEXT | `user` or `assistant` |
| `content` | TEXT | |
| `created_at` | REAL | ordering key |
| `model_version` | TEXT | first 16 chars of the checkpoint weights hash |
| `telemetry` | TEXT (JSON) | generation record; never contains a prompt |
| `edited_from` | TEXT | id of the message this one replaced |
| `deleted` | INTEGER | soft delete; edits keep the original row |

**Invariant:** `deleted=1` rows are never returned by `list_messages` and never
enter a dataset. The row is retained so the record shows what the user saw before
editing.

## 4. `consent`

| Column | Type | Default | Notes |
|---|---|---|---|
| `conversation_id` | TEXT PK FK | | |
| `store` | INTEGER | **1** | save history |
| `memory` | INTEGER | **0** | allow personal memory |
| `training` | INTEGER | **0** | allow training contribution |
| `training_granted_at` | REAL | NULL | set on the 0→1 transition, cleared on withdrawal |
| `updated_at` | REAL | | |

The grant timestamp exists so a withdrawal can be evaluated against dataset
snapshot dates rather than being purely forward-looking in the dark.

## 5. `training_contributions`

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | |
| `owner_id` | TEXT | |
| `conversation_id` | TEXT | not FK-cascaded: the contribution must survive to record withdrawal |
| `opted_in_at` | REAL | |
| `withdrawn_at` | REAL | NULL while live |
| `dataset_snapshot` | TEXT | snapshot id stamped when a dataset build includes it |

`training_eligible()` = `consent.training == 1` **AND** a row here with
`withdrawn_at IS NULL`.

## 6. `memory_items`

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | |
| `owner_id` | TEXT NOT NULL | isolation boundary |
| `text` | TEXT | the remembered statement |
| `source_conversation` | TEXT | NULL for manually entered memories |
| `created_at` / `updated_at` | REAL | |
| `enabled` | INTEGER | 0 = retained but not used for retrieval |

## 7. `feedback`

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | |
| `message_id` | TEXT | not FK-cascaded, so feedback outlives a message soft-delete |
| `owner_id` | TEXT | |
| `rating` | TEXT | `up` or `down`; any other value raises |
| `comment` | TEXT | optional free text |
| `created_at` | REAL | |

Feedback is a **preference signal**, not a correctness label. Nothing in the code
treats a thumb as ground truth.

## 8. `arena_battles`

See `M17_ARENA_ARCHITECTURE.md` §3 for the full definition. Key points repeated
because they are the ones a schema reader gets wrong:

- `variant_a` / `variant_b` hold **configuration JSON**, not model names.
- `voted_at IS NULL` means the battle contributes to no statistic.
- `shown_order` records left/right so position bias can be analysed later. It is not
  analysed in M17.

---

## 9. Preference dataset format

Produced only by the offline pipeline, never by the server:

```json
{
  "schema": "m17-preference-dataset-v1",
  "created_at": "<iso8601>",
  "snapshot": "m17-snapshot-<epoch>",
  "corpus_fingerprint": "<sha256 of the source corpus>",
  "records": [
    {
      "conversation_id": "<id>",
      "owner_hash": "<sha256(owner_id)[:16]>",
      "turns": [{"role": "user", "content": "..."},
                {"role": "assistant", "content": "..."}],
      "dataset_snapshot": "m17-snapshot-<epoch>"
    }
  ]
}
```

Rules enforced before a record appears here:

1. explicit training consent at collection time,
2. structural validity (length, ASCII ratio, not a duplicate),
3. privacy redaction with zero residual identifiers,
4. not degenerate (no looping or empty turns).

`dataset-<sha256[:16]>.json` is content-addressed, so the same input cannot produce
two files and a changed input cannot overwrite an old one.

---

## 10. Fields that are deliberately absent

| Absent | Why |
|---|---|
| Prompt or completion text in any log table | Prompt logging is the most common accidental leak; telemetry stores counts only |
| Model name on a battle side | No cross-model comparison exists to label |
| A numeric "quality score" per message | No reliable estimator exists; a fabricated score would be worse than none |
| IP address / device fingerprint | Would be needed for real manipulation defence, but collecting it silently is a privacy cost this milestone does not take without a review (see G-ARENA-2) |
| Automatic memory extraction output | M17 forbids silently promoting conversation content to memory |

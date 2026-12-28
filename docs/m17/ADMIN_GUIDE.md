# SKYLA Assistant — Administrator and Maintenance Guide

For whoever operates the installation. Assumes shell access to the host and
familiarity with the existing SKYLA operations console.

---

## 1. Components added by M17

| Path | Purpose |
|---|---|
| `skyla/m17/api.py` | FastAPI router, mounted at `/api/m17/*` |
| `skyla/m17/engine.py` | inference runtime (verified load, streaming, cancellation) |
| `skyla/m17/store.py` | conversations, consent, memory, feedback, battles |
| `skyla/m17/arena.py` | preference collection + Bradley-Terry |
| `skyla/m17/pipeline.py` | offline learning pipeline |
| `skyla/m17/evaluation.py` | six-axis evaluation |
| `skyla/m17/learning_verify.py` | five learning levels with gates |
| `skyla/m17/corpus_manifest.py` | training-data manifest |
| `skyla/m17/reference_impl.py` | independent kernel verification |
| `skyla/m17/baseline.py` | environment baseline manifest |
| `apps/web/static/chat/` | the assistant UI, served at `/chat/` |

No new service, no new port. The router is included into the existing app.

---

## 2. Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `SKYLA_M17_CHECKPOINT` | `benchmarks/m17/runs/lvl4-english/final.json` | checkpoint header; the engine reads the sibling `.f64` |
| `SKYLA_M17_TOKENIZER` | `skyla/native/manifests/nvtok-v1.json` | must have `vocab_size` matching the checkpoint |
| `SKYLA_M17_DB` | `data/m17.sqlite` | conversation/memory/arena database |
| `SKYLA_EGRESS_MODE` | — | unchanged from M5/B-01; `policy` on a dev host, `enforce` in a perimeter |
| `SKYLA_INIT_DB` | `1` | unchanged; `0` disables core DB init |

Changing `SKYLA_M17_CHECKPOINT` requires a restart: the engine caches the loaded
model per process.

---

## 3. Health checks

```
GET /api/m17/status        # requires a bearer token
```

Healthy response:

```json
{
  "state": "ready",
  "model": {"loaded": true, "weights_sha256": "…", "parameters": 224320,
            "ctx": 128, "verification": "sha256-verified"},
  "capability_class": "limited-research-alpha"
}
```

`state: "unavailable"` with `model.error` is the expected shape when the checkpoint
is missing, corrupt, or architecture-mismatched. The message names the reason; it is
never a generic failure.

Quick manual check:

```bash
curl -s -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/m17/status | jq .state
```

---

## 4. Checkpoint management

### Verifying a checkpoint before deployment

```bash
python - <<'PY'
from pathlib import Path
from skyla.m17.engine import verify_checkpoint
print(verify_checkpoint(Path("benchmarks/m17/runs/lvl4-english/final.json")))
PY
```

This recomputes SHA-256 over the `.f64` blob and compares it to the header, and
checks `size == 8 × n_params`. **Do not deploy a checkpoint that fails this.** It is
the failure mode that destroyed twelve M16 checkpoints: a valid-looking header next
to a blob that was overwritten.

### Deploying a new checkpoint

1. Verify it (above).
2. Run the evaluation: `python -m skyla.m17.evaluation --out /tmp/eval.json`.
3. Compare to the current champion on the same axes. A lower language bpb alone is
   **not** sufficient — M16 found lower entropy with worse text.
4. Set `SKYLA_M17_CHECKPOINT` and restart.
5. Re-run `/api/m17/status` and one manual generation.

### Rolling back

Point `SKYLA_M17_CHECKPOINT` back at the previous header path and restart. No
retraining, no data migration. Keep the old directory until the new one has served
production traffic for a full evaluation cycle.

---

## 5. Database operations

`data/m17.sqlite` holds conversation text, so it is as sensitive as the core
database.

### Before any maintenance

```bash
sqlite3 data/m17.sqlite ".backup '/secure/path/m17-$(date +%F).sqlite'"
```

Use `.backup`, not `cp`: the database runs in WAL mode and a plain copy can capture a
torn state.

### Routine queries

```sql
-- conversation volume
SELECT COUNT(*) FROM conversations;

-- consent posture: how many conversations are opted into training
SELECT SUM(training) AS training_on, COUNT(*) AS total FROM consent;

-- live training contributions (must equal the count above)
SELECT COUNT(*) FROM training_contributions WHERE withdrawn_at IS NULL;

-- withdrawal activity
SELECT COUNT(*) FROM training_contributions WHERE withdrawn_at IS NOT NULL;

-- arena progress toward a leaderboard
SELECT variant_a, variant_b, COUNT(*) n FROM arena_battles
 WHERE voted_at IS NOT NULL AND outcome IN ('a','b')
 GROUP BY variant_a, variant_b ORDER BY n DESC;
```

**The two counts in the consent query must agree.** If `consent.training = 1` for
more conversations than there are live contributions, something wrote consent
without the contribution row — investigate before building any dataset.

### Integrity

```bash
sqlite3 data/m17.sqlite "PRAGMA integrity_check;"
```

Permissions must remain `0600` on the database and `-wal`/`-shm`, in a `0700`
directory. The application sets these on every open; a manual `chmod` is unnecessary
unless the directory was copied.

---

## 6. Handling a deletion or withdrawal request

A user deleting a conversation through the UI is handled automatically: messages,
consent row and contribution are removed or withdrawn.

If asked to do it manually, prefer the API. If that is impossible:

```sql
BEGIN;
UPDATE training_contributions SET withdrawn_at = strftime('%s','now')
 WHERE conversation_id = ? AND withdrawn_at IS NULL;
DELETE FROM messages WHERE conversation_id = ?;
DELETE FROM consent  WHERE conversation_id = ?;
DELETE FROM conversations WHERE id = ?;
COMMIT;
```

Then verify:

```sql
SELECT COUNT(*) FROM messages WHERE conversation_id = ?;   -- must be 0
```

If the conversation appears in a frozen dataset snapshot, follow the honesty
requirement: say which snapshot and state that rebuilding the dataset is required to
remove it. Do not report the deletion as complete when a dataset copy remains.

---

## 7. Building a training dataset

```bash
python - <<'PY'
from skyla.m17.pipeline import run
from skyla.m17.store import get_store
print(run(get_store(), out="benchmarks/m17/pipeline/manifest.json")["status"])
PY
```

The pipeline stops at the first failing gate and reports which one. The normal
result on a fresh install is:

```
blocked: no consented data
```

That is correct behaviour, not a fault. Do not "fix" it by setting consent flags in
SQL — a training corpus must derive from user opt-in, and a hand-edited flag
manufactures consent that was never given.

### Training a challenger

`stage_train` deliberately does not start automatically. When you have decided to
spend the compute:

```python
from skyla.native.train_kernel import train, RunSpec, save_weights
# ... construct the kernel, load token ids from the dataset, run with a bounded
# step count, and save to benchmarks/m17/runs/<new-id>/final.json
```

Bound the run. Recording `steps` up front is what makes the resource claim in the
report falsifiable.

---

## 8. Logs and what to look at

```bash
journalctl -u skyla -f | grep -E "m17|model_unavailable"
```

Watch for:

| Pattern | Meaning |
|---|---|
| `model_unavailable` | checkpoint missing/corrupt/mismatched — check §3 |
| repeated `503` | users hitting an unloaded model |
| long `duration_s` in telemetry | CPU contention; expect generation to slow under load |
| `dropped_context_tokens > 0` frequently | conversations are outgrowing the 128-token window |

---

## 9. Resource expectations

Measured on the baseline in `docs/m17/M17_BASELINE_MANIFEST.json` (2 vCPU, 3.9 GB,
no GPU):

| Operation | Cost |
|---|---|
| load + verify | < 1 s |
| 128-token forward | ≈ 0.09 s |
| 80-token generation | seconds to tens of seconds |
| training step (8 × 128) | ≈ 2.1 s under load |

One inference request occupies the engine lock. Two simultaneous users do not
corrupt anything, but the second waits. If more concurrency is needed, the correct
fix is a worker pool with one engine per process, not a bigger timeout.

---

## 10. Routine maintenance checklist

| Interval | Task |
|---|---|
| Daily | `/api/m17/status` returns `ready`; no unexplained 503s |
| Weekly | `.backup` the M17 database; `PRAGMA integrity_check` |
| Weekly | consent vs contribution count (§5) |
| Weekly | review `training_contributions` withdrawals and act on frozen snapshots |
| Monthly | re-run `python -m skyla.m17.evaluation` and compare to the recorded baseline |
| Monthly | `python -m skyla.m17.baseline --verify docs/m17/M17_BASELINE_MANIFEST.json` to detect host drift |
| Per release | verify the checkpoint hash before switching `SKYLA_M17_CHECKPOINT` |
| Per release | confirm `/chat/` loads and one message streams |

---

## 11. Known operational gaps

| ID | Item | Severity |
|---|---|---|
| G-ARCH-2 | Single engine lock: concurrency 1 | P1 |
| G-SEC-1 | No per-user generation rate limit | P1 |
| G-ARCH-3 | A dropped connection loses the partial reply | P2 |
| G-PRIV-4 | No automatic retention/expiry for stored conversations | P2 |
| G-SEC-3 | No per-user storage quota | P2 |

Full list with owners and status: `M17_GAP_REGISTER.md`.

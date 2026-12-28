# M14 benchmark artifacts

| File | Contents |
|---|---|
| `eval.json` | The single pre-registered evaluation: model loss/bits-per-byte on val and test, all baselines, all 18 generation samples with diagnostics, timing |
| `train_log.json` | Per-step training records. Recovered from the run's stdout because the trainer wrote an empty history into the checkpoint; see `recovery_note` inside |

Every number in `docs/m14/M14_FINAL_REPORT.md` comes from these two files.

The test split was tokenised once, inside `tools/m14_evaluate.py`, which refuses
to run again without `--overwrite`. That refusal is the mechanism that keeps the
test set from becoming a tuning signal.

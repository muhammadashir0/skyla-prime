# Experiments

Every experiment run in Milestones 3 and 4, with its data and a script that
reproduces it. Results are tracked; the large frozen corpus snapshot is not
(it is regenerated and verified by hash).

| File | What it is |
|---|---|
| `registry.json` | **index of every experiment**, including negative and rejected results |
| `freeze_corpus.py` | freezes the approved corpus to an immutable snapshot |
| `corpus_snapshot.json` | snapshot metadata: version, hashes, per-document provenance |
| `canonical_eval.py` | the authoritative v0.1 evaluation → `canonical_eval.json` |
| `baseline_comparison.py` | v0.1 vs n-gram baselines → `baseline_comparison.json` |
| `stability_sweep.py` | the learning-rate stability envelope → `stability_sweep.json` |
| `multiseed.py` | paired multi-seed comparison → `multiseed.json` |
| `run_screening.py` | Milestone 3's six-arm screen → `screening.json` |

Traces (`residual_trace.json`, `residual_fixpoint.json`) were produced by
`skyla.prime.trace_training.trace_training` directly; the exact call parameters
are recorded inside each file.

## Reproducing

```bash
python experiments/freeze_corpus.py        # once; verifies against its hash
python experiments/canonical_eval.py       # ~11 min
python experiments/baseline_comparison.py  # ~1 min
```

Each result file records the corpus version and text hash, so a future run can
be shown to describe the same data. A result without its corpus version is not
a result.

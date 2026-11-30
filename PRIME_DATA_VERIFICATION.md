# Verification guide

Every claim in the Milestone 5 report can be checked from a clean checkout with
one command. This document lists the commands and what each proves.

Environment: Python 3.11, stdlib only, **2 CPUs / 3.9 GB RAM / no GPU**. No
network access is required for any check below.

---

## 1. Test suite

```bash
python -m pytest tests/data/ -q      # 382 passed, 1 skipped, ~47 s
python -m pytest tests/ -q           # 1421 passed, 86 skipped, ~136 s
```

Milestone 4 closed at 1039 passed / 85 skipped. Milestone 5 added 247 tests to
`tests/data/` (247 → the count below). Milestone 6 added 132 more, for a data
total of 382 and a suite total of 1421.

**Current baseline is 1421 / 86.** Earlier revisions of this document recorded
1286 / 85, which was the figure at the Milestone 5 commit; 1289 / 86 is the
working-tree count at `5cf81ca`. The table below reconciles them: the totals are
1375 tests in both trees, and the skip difference is three weight-gated tests.

### Clean-tree verification

The check that matters, because it is the one that finds repository defects:

```bash
mkdir /tmp/flat && git archive HEAD | tar -x -C /tmp/flat && cd /tmp/flat
python -m pytest tests/ -q     # 1286 passed, 89 skipped (at 5cf81ca;
                               # 1318/89 after the Milestone 6 additions)
python -m skyla.data.cli build --store
# version   skyla-corpus-dfa32f8b7cb6
# quality   0.9611 (SCORED)
# admitted  True
```

No `.git`, no untracked files, no previously stored dataset versions. The
version id is identical, which is the reproducibility claim in one line.

### The three-test discrepancy, resolved

Milestone 6 was required to explain a recorded difference of 1286/85 against
1286/89. Measured directly at `5cf81ca`:

| Tree | Result |
|---|---|
| working tree | 1289 passed / 86 skipped |
| clean `git archive` | 1286 passed / 89 skipped |

Both totals are 1375 tests. Exactly three tests differ, all gated on gitignored
`checkpoints/` weights:

| Test | Working tree | Clean tree |
|---|---|---|
| `test_integration.py:277` | runs | skips |
| `test_guardian.py:103` | runs | skips |
| `test_guardian.py:110` | runs | skips |
| `test_guardian.py:122` | runs | skips |
| `test_guardian.py:98` | skips | runs |

Net +3 skips in the clean tree. **All 86/89 skips are environment-dependent**: ~80
network-namespace tests in `tests/deploy/test_hostfw_remediation.py`, the weight
gate above, and six others. None is a defect.

Four tests skip in a clean tree and run in a full checkout: they need checkpoint
weights, which are deliberately not version-controlled. The governance **state** is
always checked — `datasets/model_registry.json` is committed, and
`test_governance_record_covers_all_four_checkpoints` passes either way. Three
defects (report §4, 11–13) were found by exactly this exercise.

### What each test module proves

| File | Proves |
|---|---|
| `test_ids_licenses.py` | ids are process-independent; every licence branch decides correctly; an unregistered licence is refused, never defaulted |
| `test_secrets.py` | detection beyond `key=`; BLOCK fails a build, REVIEW is quarantined; **no finding can carry a value** |
| `test_sources.py` | provenance is mandatory; prohibited categories are rejected; group identity ignores collection round |
| `test_dedupe.py` | exact and near duplicates cluster; parameters are the documented ones; transitively merged |
| `test_splits.py` | duplicates and source groups cannot straddle partitions; the audit reports weakness instead of hiding it |
| `test_quality.py` | no token-count dimension; unmeasurable dimensions return `NOT_ASSESSED`; gating dimensions can zero the score |
| `test_registry.py` | the version is its content; write-once; tampering is detected **even with recomputed checksums** |
| `test_holdout.py` | protection survives id changes via content hashes; retirement is recorded |
| `test_access.py` | every "must reject" in the milestone, including that *omitting* the approval set is a failure |
| `test_guardian.py` | contaminated cannot deploy or be promoted; hashes are unchanged by quarantine; inspection remains possible |
| `test_batching.py` | windows never cross documents; order is stable across processes |
| `test_evaluation_record.py` | a result without provenance is `uncertified`; comparisons of uncertified results are refused |
| `test_acquisition.py` | all seven categories covered, nothing collected, no claim exceeds its licence |
| `test_integration.py` | the whole chain over the real frozen corpus, plus `train()` enforcement |

---

## 2. Reproduce the dataset

```bash
python -m skyla.data.cli build --store \
    --report reports/data_governance/dataset_build.json
```

Expected output:

```
version   skyla-corpus-dfa32f8b7cb6
documents 132  bytes 1208619
quality   0.9611 (SCORED)
admitted  True
```

Run it twice. The version id must be identical. If the version already exists on
disk, `store` refuses — that is the immutability guarantee, and it is why the
command is safe to run repeatedly.

```bash
python -m skyla.data.cli verify datasets/skyla-corpus/skyla-corpus-dfa32f8b7cb6
```

Recomputes every checksum and the full fingerprint. Exits 1 with a reason if the
version has been touched.

```bash
python -m skyla.data.cli report datasets/skyla-corpus/skyla-corpus-dfa32f8b7cb6
```

Prints the quality report: 11 dimensions, the composite, the duplication figures
and the secret-scan summary.

---

## 3. Verify the quarantine

```bash
python -m skyla.data.cli models
```

Expected: four checkpoints, `deployable: false` for all four, with `v0.1` at
`CONTAMINATED` and its sha256 prefix `1ab02ffbf1b1dbfb`.

The hash matters. `1ab02ffb…` is the value pinned by every recorded v0.1
evaluation. If it had changed, every past measurement would be unverifiable —
which is why quarantine writes a sidecar and never touches the artifact.

```bash
python - <<'PY'
from skyla.evaluation.runner import load_skyla
from skyla.data.guardian import ModelAccessError

for purpose in ("deployment", "research"):
    try:
        load_skyla("skyla/prime/artifacts/checkpoint/params.json", purpose=purpose)
        print(purpose, "ALLOWED  <-- should not happen")
    except ModelAccessError as e:
        print(purpose, "DENIED:", str(e)[:70])

cfg, params, meta, fp = load_skyla(
    "skyla/prime/artifacts/checkpoint/params.json", purpose="inspection")
print("inspection ALLOWED, fingerprint", fp[:16])
PY
```

Expected: deployment DENIED, research DENIED, inspection ALLOWED.

---

## 4. Verify the holdout gate

```bash
python -m skyla.data.cli holdout list
```

Expected: one set, `skyla-corpus-test-partition`, 21 documents.

```bash
python - <<'PY'
from skyla.data import access, holdout, registry
dv = registry.load("datasets/skyla-corpus/skyla-corpus-dfa32f8b7cb6")
hs = holdout.HoldoutRegistry("datasets/holdout.json")
for part in ("train", "test", None):
    adm = access.admit_for_training(dv, holdouts=hs,
                                    approved_fingerprints={dv.fingerprint},
                                    partition=part)
    print(f"partition={part!r:8} admitted={adm.admitted}")
    for c in adm.failures():
        print("   DENY", c.name, ":", c.detail[:80])
PY
```

Expected:

```
partition='train'    admitted=True
partition='test'     admitted=False
   DENY not_a_benchmark : ...
   DENY holdout : ...
partition=None       admitted=False
   DENY holdout : ...
```

This is the requirement in operation: training reads `train` and is allowed;
training on the protected partition is refused; training on the whole dataset
(which contains the protected partition) is refused.

---

## 5. Reproduce the rehearsed training run

```bash
python - <<'PY'
from skyla.data import rehearsal
r = rehearsal.run(steps=40, verbose=True)
PY
```

Refuses if `reports/data_governance/rehearsal-checkpoint/` already exists — the same
write-once rule that applies to dataset versions. Remove the directory to re-run.

Expected in `reports/data_governance/rehearsal.json`:

| Field | Expected |
|---|---|
| `batching.windows` | 33,718 |
| `batching.coverage` | 0.9984 |
| `batching.document_aware` | true |
| `training.steps` | 40 |
| `training.updates` | 40 |
| `training.expected_updates` | 40 |
| `training.manifested` | true |
| `checkpoint_provenance.dataset_version` | `skyla-corpus-dfa32f8b7cb6` |
| `evaluation.status` | `certified` |
| `evaluation.disjoint_from_training` | true |

`updates == expected_updates` is the check that would have caught Milestone 4's
59-of-60 defect. It is asserted at the end of `train()` and raises a
`RuntimeError` on mismatch.

---

## 6. Verify the negative paths yourself

The interesting properties are the refusals. Each of these is a one-liner.

```bash
# a training run without a manifest is refused
python -c "
from skyla.prime.model import PrimeConfig
from skyla.prime.train import TrainConfig, train
cfg = PrimeConfig(vocab_size=64, n_layer=1, n_head=2, n_embd=8, block_size=8)
train(cfg, [0,1,2,3], [0,1], TrainConfig(steps=1))"
# ValueError: train() requires a TrainingManifest

# a tampered dataset version is detected
python - <<'PY'
import json, pathlib
p = pathlib.Path("datasets/skyla-corpus/skyla-corpus-dfa32f8b7cb6/documents.jsonl")
lines = p.read_text().splitlines(); rec = json.loads(lines[0])
rec["text"] += " injected"; lines[0] = json.dumps(rec, sort_keys=True)
p.write_text("\n".join(lines) + "\n")
from skyla.data import registry
try:
    registry.load(p.parent)
except registry.RegistryError as e:
    print("REFUSED:", str(e)[:90])
PY
# then restore with: git checkout -- datasets/  (or rebuild from the snapshot)
```

---

## 7. What cannot be verified here

| Claim | Why not | Where it is stated |
|---|---|---|
| the credential has been rotated | no route to the host, no owner confirmation | `CREDENTIAL_REMEDIATION_STATUS.md` §1 |
| licence determinations are legally correct | they are human judgements recorded with a confidence value | `PRIME_DATA_ARCHITECTURE.md` §7 |
| the model is competitive | it is not, and no such claim is made | `PRIME_MODEL_FEASIBILITY.md` |
| technical accuracy of corpus text | not assessed, by design | `PRIME_DATASET_CARDS.md` |

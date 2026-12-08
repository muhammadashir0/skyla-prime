# Model quarantine

Five provenance states, two mechanically enforced, and the four checkpoints this
repository actually has. The registry describes reality; it does not invent
entries.

---

## 1. States

| State | Deployable | Research-usable | Evidence required to assign |
|---|---|---|---|
| `APPROVED_DEPLOYMENT` | **yes** | yes | clean corpus fingerprint, **disjoint** evaluation, reviewer |
| `APPROVED_RESEARCH` | no | yes | clean corpus fingerprint |
| `EXPERIMENTAL` | no | yes | none |
| `WITHDRAWN` | no | **no** | a withdrawal reason |
| `CONTAMINATED` | no | **no** | a contamination reason |

`DEPLOYABLE = {APPROVED_DEPLOYMENT}`. `BLOCKED = {CONTAMINATED, WITHDRAWN}`.

Two rules make the states meaningful:

**Deployment is denied by default.** A checkpoint with no registry entry is not
"probably fine" — it is unregistered, and an unregistered file cannot be loaded
for deployment (`test_unregistered_checkpoint_is_refused_for_deployment`).

**Contaminated is terminal.** `transition()` refuses to promote a `CONTAMINATED`
checkpoint to any approved state, regardless of what evidence is supplied. The
weights saw the data; there is no un-seeing it. A replacement is a different
artifact with a different hash
(`test_contaminated_can_never_be_promoted`).

Downgrades are always permitted and always recorded. The moment an approval must
be withdrawn is the moment a bureaucratic gate gets routed around
(`test_approval_can_be_withdrawn_immediately`).

---

## 2. Admission is by hash, not by path

`ModelRegistry.admit(path, purpose=...)` hashes the file and looks up the
digest. Consequences, all tested:

| Action | Effect |
|---|---|
| copy an approved checkpoint to a new path | still approved (same bytes) |
| rename an unregistered checkpoint | still refused |
| edit one byte of an approved checkpoint | approval void, refused |
| ask to `inspection` a contaminated checkpoint | **allowed** — an auditor must be able to hash and read it |

The `inspection` purpose exists because refusing it would make the evidence
unauditable. It is the only way `v0.1` can be loaded.

---

## 3. The four checkpoints

Registry id `modelreg-509bbe1b535c`, produced by
`python -m skyla.data.cli models`.

| Checkpoint | State | sha256 (first 16) | Steps |
|---|---|---|---|
| `v0.1` | `CONTAMINATED` | `1ab02ffbf1b1dbfb` | 500 |
| `v0.2-sanitized-500steps-s1337` | `APPROVED_RESEARCH` | `008ef4cb3ce13612` | 500 |
| `WITHDRAWN-leaked-split-500steps-s1337` | `WITHDRAWN` | `83ebc08601b80120` | 500 |
| `WITHDRAWN-leaked-split-80steps-s1337` | `WITHDRAWN` | `e005803d24bbfdc9` | 80 |

### v0.1 — CONTAMINATED

Recorded reason: trained on corpus v0.1, which contained one instance of a
staging admin credential value at 29.83% of the text; the memorisation probe
measured 7.38× uniform probability on the credential's first token. The
credential is **not rotated** (`evidence.credential_rotated: false`).

Its bytes are unchanged. `1ab02ffbf1b1dbfb…` is the same value recorded in every
v0.1 evaluation, so the past numbers stay verifiable. Quarantine is a sidecar
decision; it does not touch the artifact. This is asserted two ways: the registry
looks the file up *by* that hash, and
`test_quarantine_does_not_modify_the_checkpoint` re-hashes it after an admission
attempt.

### v0.2-sanitized — APPROVED_RESEARCH

Evidence: clean corpus fingerprint `65079d9e…`, corpus version
`v2-65079d9e8791`, 0 known-secret hits, disjoint train/val split, reviewed.

**Not deployable.** No evaluation against a protected holdout has been run for
it, and at 3.8–4.1 bits per byte it is not a model worth deploying. The state
says "clean enough to experiment with", which is exactly what is known.

### The two WITHDRAWN checkpoints

Both trained with a 92/8 split instead of canonical's 90/95/100, leaking 2% of
the val region and all of the test region into training. They are kept on disk
as a record of the error, not as a result. Naming them `WITHDRAWN-` is not
enough — the registry encodes the state so a loader cannot mistake them for
usable.

---

## 4. Wiring into the evaluation path

`skyla/evaluation/runner.py:load_skyla` now consults the registry before reading
any weight:

```python
load_skyla(path)                     # default purpose="evaluation"
load_skyla(path, purpose="inspection")  # deliberate audit read
load_skyla(path, admit=False)        # tests with synthetic checkpoints only
```

Consequences for existing call sites:

| Call site | Change | Why |
|---|---|---|
| `experiments/baseline_comparison.py` | none needed | loads the v0.2-sanitized checkpoint, which is research-usable |
| `skyla/evaluation/demo.py` | `purpose="inspection"` | the demo uses `v0.1` as a fixture |
| `tests/evaluation/test_runner.py` | `admit=False` | synthetic checkpoints in `tmp_path` are not registered and must not be |

`test_evaluation_loader_refuses_the_contaminated_checkpoint` asserts that
scoring `v0.1` for a report is refused. The numbers are still in the evaluation
records; recomputing them is no longer a routine operation.

---

## 5. What the states do not claim

- `APPROVED_RESEARCH` does not mean the model is good. It means its data was
  clean and the split was disjoint.
- No checkpoint is `APPROVED_DEPLOYMENT`. Nothing in this repository meets the
  bar: the disjoint-evaluation evidence does not exist for any of them.
- The registry is not a substitute for the withdrawal of a published artifact.
  Nothing here was ever published.

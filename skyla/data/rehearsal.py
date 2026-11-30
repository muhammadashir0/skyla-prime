"""A governed training rehearsal: the whole chain, end to end, tiny.

This module does not train a useful model, and does not claim to. It runs every
stage a real run would run, at a size the environment can afford, and writes the
artefacts that prove each stage happened:

    frozen corpus -> dataset version -> holdout-protected evaluation partition
    -> training admission -> manifest -> document-aware batching -> train()
    -> checkpoint with embedded provenance -> evaluation admission -> result

The point is that the numbers produced are *traceable*: every value in the
record points at a committed producer, a dataset fingerprint and a split id.

Why a separate module rather than an experiment script: an experiment script
under `experiments/` is deny-listed from the corpus and can be edited freely,
which makes it a poor citation. This runs the same code paths the CLI does.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import (access, batching, evaluation_record, holdout, manifest, pipeline,
               registry)
from .ids import sha256_json


def run(*, root: str | Path = ".", out: str | Path = "reports/data_governance",
        steps: int = 40, block_size: int = 32, batch_size: int = 4,
        seed: int = 1337, verbose: bool = False) -> dict:
    base = Path(root)
    outdir = Path(out)
    outdir.mkdir(parents=True, exist_ok=True)
    record: dict = {"schema": "skyla-rehearsal/1"}

    # -- 1. build the governed dataset --------------------------------------
    built = pipeline.build_dataset(root=base, seed=seed)
    dv = built["dataset_version"]
    # Storage is write-once. If this exact version is already on disk it is
    # verified rather than rewritten -- a rebuild that produces the same
    # fingerprint is the same dataset, and rewriting it would defeat the
    # immutability guarantee the registry exists to provide.
    candidate = base / "datasets" / dv.dataset / dv.version
    if candidate.exists():
        existing = registry.load(candidate)
        if existing.fingerprint != dv.fingerprint:
            raise RuntimeError(
                f"{candidate} exists with fingerprint "
                f"{existing.fingerprint[:16]} but this build produced "
                f"{dv.fingerprint[:16]}; refusing to proceed over a "
                f"different dataset")
        version_path = candidate
    else:
        version_path = registry.store(dv, root=base / "datasets")
    record["dataset"] = {"version": dv.version, "fingerprint": dv.fingerprint,
                         "n_documents": dv.n_documents, "n_bytes": dv.n_bytes,
                         "split_id": dv.split.split_id,
                         "strategy": dv.split.strategy,
                         "path": str(version_path)}

    # -- 2. holdout: the test partition is protected -------------------------
    test_ids = set(dv.split.partition_ids("test"))
    reg = holdout.HoldoutRegistry(base / "datasets" / "holdout.json")
    name = "skyla-corpus-test-partition"
    if not any(s.name == name and not s.retired for s in reg.live()):
        reg.register(holdout.ProtectedSet(
            name=name, purpose="held-out evaluation; never trainable",
            documents=sorted(
                [holdout.ProtectedDoc(doc_id=r.doc_id,
                                      text_sha256=holdout.sha256_text(r.text),
                                      path=r.path, source_id=r.source_id)
                 for r in dv.records if r.doc_id in test_ids],
                key=lambda d: d.doc_id),
            dataset_version=dv.version, registered_on="2026-11-21",
            registered_by="skyla.data.rehearsal"))
    reg = holdout.HoldoutRegistry(base / "datasets" / "holdout.json")
    record["holdout"] = reg.summary()

    # -- 3. admission -------------------------------------------------------
    adm = access.admit_for_training(dv, holdouts=reg,
                                    approved_fingerprints={dv.fingerprint},
                                    partition="train")
    record["training_admission"] = adm.as_dict()
    adm.raise_if_denied()

    test_adm = access.admit_for_training(dv, holdouts=reg,
                                         approved_fingerprints={dv.fingerprint},
                                         partition="test")
    record["training_on_test_partition"] = {
        "admitted": test_adm.admitted,
        "why": [c.detail for c in test_adm.failures()]}

    # -- 4. manifest + document-aware batching ------------------------------
    train_docs = [r for r in dv.records
                  if r.doc_id in set(dv.split.partition_ids("train"))]
    # A byte-level tokenizer is used for the rehearsal: it needs no training, so
    # the rehearsal measures the *data* path and not a tokenizer fit.
    token_ids = [(r.doc_id, list(r.text.encode("utf-8"))) for r in train_docs]
    batcher = batching.DocumentAwareBatcher(token_ids, block_size=block_size,
                                            seed=seed)
    record["batching"] = {
        "documents": len(train_docs),
        "windows": batcher.n_windows,
        "coverage": batcher.coverage(token_ids),
        "skipped_short_documents": len(batcher.skipped_short),
        "fingerprint": batcher.fingerprint(),
        "document_aware": True,
    }

    from skyla.prime.model import PrimeConfig
    from skyla.prime.train import TrainConfig, train

    cfg = PrimeConfig(vocab_size=256, n_layer=1, n_head=2, n_embd=16,
                      block_size=block_size)
    tc = TrainConfig(steps=steps, batch_size=batch_size, lr=0.01, seed=seed,
                     warmup=max(1, steps // 10), eval_every=max(1, steps // 4))
    m = manifest.build(
        dv, adm, tokenizer_fingerprint="byte-level/v1",
        model_fingerprint="", scoring_fingerprint="nats-per-byte/v1",
        training_config={"steps": tc.steps, "batch_size": tc.batch_size,
                         "lr": tc.lr, "seed": tc.seed,
                         "block_size": block_size},
        expected_updates=batcher.update_count(tc.batch_size, tc.steps),
        holdout_fingerprint=reg.fingerprint(), root=base)

    # Materialise windows in the batcher's order so training reads the same
    # documents in the same order the fingerprint describes.
    train_ids = [0]
    val_ids = [0]
    for batch in batcher.batches(tc.batch_size, steps=tc.steps):
        for w in batch:
            train_ids.extend(w.ids)
    test_docs = [r for r in dv.records if r.doc_id in test_ids]
    for r in test_docs:
        val_ids.extend(list(r.text.encode("utf-8")))
    if len(val_ids) <= 1:
        raise RuntimeError("no evaluation text; the rehearsal needs a test "
                           "partition to score against")

    ckpt_dir = outdir / "rehearsal-checkpoint"
    if ckpt_dir.exists():
        raise RuntimeError(f"{ckpt_dir} already exists; refusing to overwrite "
                           f"a recorded checkpoint")
    result = train(cfg, train_ids, val_ids, tc, out_dir=ckpt_dir, manifest=m,
                   verbose=verbose)
    record["training"] = {
        "manifest_id": m.manifest_id, "manifest_fingerprint": m.fingerprint(),
        "steps": result["steps"], "updates": result["updates"],
        "expected_updates": m.expected_updates,
        "tokens_seen": result["tokens_seen"],
        "elapsed_s": result["elapsed_s"],
        "train_tokens": len(train_ids) - 1,
        "val_tokens": len(val_ids) - 1,
        "model_fingerprint": result["fingerprint"],
        "config": result["config"],
        "train_config": result["train_config"],
        "first_val_bpb": next((h["val_bpb"] for h in result["history"]
                               if "val_bpb" in h), None),
        "last_val_bpb": result["history"][-1].get("val_bpb"),
        "manifested": result["manifested"],
    }
    meta = json.loads((ckpt_dir / "params.json").read_text())["meta"]
    record["checkpoint_provenance"] = {
        "manifest_id": meta.get("manifest_id"),
        "dataset_version": meta.get("dataset_version"),
        "split_id": meta.get("split_id"),
        "holdout_fingerprint": meta.get("holdout_fingerprint"),
        "updates": meta.get("updates"),
        "manifest_file": str((ckpt_dir / "training_manifest.json").relative_to(base))
        if (ckpt_dir / "training_manifest.json").exists() else None,
    }

    # -- 5. evaluation admission and a certified-or-not result --------------
    eval_adm = access.admit_for_evaluation(
        dv, train_source_groups=dv.split.partition_sources("train"),
        train_dataset_fingerprints=[])
    record["evaluation_admission"] = eval_adm.as_dict()
    if eval_adm.admitted:
        res = evaluation_record.record_from_admission(
            eval_adm, metric="val_bpb", value=record["training"]["last_val_bpb"],
            eval_config={"block_size": block_size, "windows": tc.eval_windows,
                         "batch_size": tc.batch_size},
            split_id=dv.split.split_id,
            source_group_manifest_sha256=sha256_json(
                dv.split.partition_manifest()),
            tokenizer_fingerprint="byte-level/v1",
            model_fingerprint=result["fingerprint"],
            scoring_fingerprint="nats-per-byte/v1",
            commit=m.code.get("commit") or "unknown",
            commit_dirty=m.code.get("dirty"),
            n_documents=len(test_docs),
            n_tokens=len(val_ids) - 1,
            caveats=["Rehearsal-scale run: one layer, 16 embedding dims, "
                     "40 steps, byte-level tokenizer. The loss is a check that "
                     "the data path works, not a model quality claim."])
        res.save(outdir / "rehearsal_result.json")
        record["evaluation"] = res.as_dict()

    (outdir / "rehearsal.json").write_text(
        json.dumps(record, indent=2, sort_keys=True))
    return record

"""Milestone 7 rehearsal: acquired knowledge → governed training partition.

Runs the same governance chain Milestone 6 built, but against corpora that
contain material acquired from outside the repository:

    verify archived artefact hashes
      → rebuild every domain corpus from the pins
      → rebuild the combined corpus
      → select a training partition (holdout + review + partition gates)
      → verify the protected benchmark cannot be read
      → document-aware batching with span verification
      → bounded smoke run

The smoke run is deliberately the smallest thing that exercises the path. Its
loss is recorded and explicitly not interpreted: requirement 8 of this milestone
and requirement 9 of the previous one both forbid reading a lower loss as
evidence that the corpus is better, and a 30-step run from a fresh initialisation
cannot support any comparison at all.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import (access, batching, catalog, holdout, knowledge, manifest as manifest_mod,
               registry, review, selection)
from .ids import sha256_json


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str))


def run(*, root: str | Path = ".", out: str | Path = "reports/data_governance",
        steps: int = 30, block_size: int = 16, batch_size: int = 4,
        seed: int = 1337, verbose: bool = False, train: bool = True) -> dict:
    base = Path(root)
    outdir = Path(out)
    outdir.mkdir(parents=True, exist_ok=True)
    record: dict = {"schema": "skyla-m7-rehearsal/1"}

    # -- 1. acquisition from the pinned artefacts --------------------------
    results = knowledge.acquire_all(base / "vendor" / "sources")
    record["acquisition"] = {
        "n_sources": len(results),
        "sources": [r.as_dict() for r in results],
        "total_documents": sum(r.n_documents for r in results),
        "total_bytes": sum(r.n_bytes for r in results),
    }

    # -- 2. domain corpora -------------------------------------------------
    corpora = knowledge.domain_corpora(results)
    duplicate_check = knowledge.cross_domain_duplicates(corpora)
    record["cross_domain_duplicates"] = duplicate_check
    if not duplicate_check["ok"]:
        raise knowledge.KnowledgeError(
            "a document was assigned to more than one domain: "
            f"{duplicate_check['collisions'][:3]}")
    record["domain_corpora"] = {
        name: {
            "documents": c.n_documents, "bytes": c.n_bytes,
            "languages": c.languages(), "excluded": dict(sorted(c.excluded.items())),
        } for name, c in sorted(corpora.items())
    }

    # -- 3. frozen versions + combined -------------------------------------
    stored = knowledge.build_domain_versions(corpora, root=base / "datasets")
    record["domain_versions"] = stored
    combined = knowledge.combine_all(stored, root=base / "datasets")
    record["combined"] = combined
    combined_version = registry.load(
        base / "datasets" / "skyla-knowledge-v7" / combined["version"])
    record["combined_near_duplicates"] = knowledge.combined_duplicates(combined_version)

    # Frozen check over every version this milestone created.
    versions = []
    for info in stored.values():
        if "version" in info:
            versions.append(registry.load(
                base / "datasets" / f"skyla-{_domain(info['version'])}-v7" / info["version"]))
    record["frozen_check"] = knowledge.corpus_sets.verify_frozen(
        versions + [combined_version], root=base / "datasets")

    # -- 4. governance gates ----------------------------------------------
    holdouts = holdout.HoldoutRegistry(base / "datasets" / "holdout.json")
    reviews = review.ReviewRegistry(base / "datasets" / "review_registry.json")

    selections: dict[str, dict] = {}
    for name, info in sorted(stored.items()):
        if "version" not in info:
            continue
        dv = registry.load(base / "datasets" / f"skyla-{_domain(info['version'])}-v7"
                           / info["version"])
        sel = selection.select(dv, partition="train", holdouts=holdouts, reviews=reviews)
        # The benchmark guarantee is not "the test partition selects nothing" --
        # a test partition is a held-out slice of this dataset, not the protected
        # benchmark. The guarantee is that no *registered protected* document is
        # selectable from any partition, by id or by content. That is what is
        # measured here.
        protected_ids = holdouts.all_doc_ids()
        protected_hashes = holdouts.all_text_hashes()
        leaked_ids = [doc for doc in sel.doc_ids if doc in protected_ids]
        leaked_hashes = [r.doc_id for r in dv.records
                         if r.doc_id in sel.doc_ids
                         and sha256_json(r.text) and
                         _text_sha(r.text) in protected_hashes]
        test_sel = selection.select(dv, partition="test", holdouts=holdouts,
                                    reviews=reviews)
        selections[name] = {
            "version": dv.version,
            "selected": sel.n_selected,
            "candidates": sel.n_candidates,
            "excluded": {k: len(v) for k, v in sel.excluded.items()},
            "selection_id": sel.selection_id(),
            "protected_ids_in_dataset": len({r.doc_id for r in dv.records}
                                            & protected_ids),
            "protected_leaked_into_train": len(leaked_ids) + len(leaked_hashes),
            "test_partition_selected": test_sel.n_selected,
            "test_partition_excluded_quarantine":
                len(test_sel.excluded.get("unreviewed_quarantine", [])),
        }
        if verbose:
            print(f"  {name}: {sel.n_selected}/{sel.n_candidates} selected")
    record["selections"] = selections

    trainable = [s for s in selections.values() if s["selected"] > 0]
    record["training_partition"] = {
        "n_domains_with_material": len(trainable),
        "total_documents": sum(s["selected"] for s in trainable),
        "protected_documents_leaked": sum(s["protected_leaked_into_train"]
                                          for s in selections.values()),
        "benchmark_separation_verified":
            sum(s["protected_leaked_into_train"] for s in selections.values()) == 0
            and sum(s["protected_ids_in_dataset"] for s in selections.values()) == 0,
        "holdout_fingerprint": holdouts.fingerprint(),
        "note": ("`benchmark_separation_verified` means no document registered in "
                 "the protected set appears anywhere in the acquired corpora. "
                 "A dataset's own `test` partition is a held-out slice, not the "
                 "protected benchmark, and is reported separately."),
    }

    # -- 5. batching over the combined training selection ------------------
    combined_sel = selection.select(combined_version, partition="train",
                                    holdouts=holdouts, reviews=reviews)
    chosen = set(combined_sel.doc_ids)
    docs = [(r.doc_id, list(r.text.encode("utf-8")))
            for r in combined_version.records if r.doc_id in chosen]
    if not docs:
        raise knowledge.KnowledgeError("combined training selection is empty")
    batcher = batching.DocumentAwareBatcher(docs, block_size=block_size, seed=seed)
    stream, spans = batcher.window_batches(batch_size, steps=steps)
    crossing = batcher.verify_spans(stream, spans, docs)
    record["batching"] = {
        "documents": len(docs),
        "windows": batcher.n_windows,
        "coverage": batcher.coverage(docs),
        "fingerprint": batcher.fingerprint(),
        "spans_verified": not crossing,
        "spans_crossing_documents": crossing,
        "batch_id": batcher.batch_id(),
    }
    if crossing:
        raise knowledge.KnowledgeError(f"batching crossed documents: {crossing[:2]}")

    # -- 6. bounded smoke training ----------------------------------------
    if not train:
        record["smoke_training"] = {"skipped": "train=False"}
        _write(outdir / "m7_rehearsal.json", record)
        return record

    from skyla.prime.model import PrimeConfig
    from skyla.prime.train import TrainConfig, train as train_fn

    test_ids = set(combined_version.split.partition_ids("test"))
    val: list[int] = [0]
    for r in combined_version.records:
        if r.doc_id in test_ids:
            val.extend(list(r.text.encode("utf-8")))
    if len(val) <= 1:
        raise knowledge.KnowledgeError("no protected evaluation text available")

    cfg = PrimeConfig(vocab_size=256, n_layer=1, n_head=2, n_embd=16,
                      block_size=block_size)
    tc = TrainConfig(steps=steps, batch_size=batch_size, lr=0.01, seed=seed,
                     warmup=max(1, steps // 10), eval_every=max(1, steps // 3))
    adm = access.admit_for_training(
        combined_version, holdouts=holdouts,
        approved_fingerprints={combined_version.fingerprint}, partition="train")
    record["training_admission"] = adm.as_dict()
    adm.raise_if_denied()

    m = manifest_mod.build(
        combined_version, adm, tokenizer_fingerprint="byte-level/v1",
        scoring_fingerprint="nats-per-byte/v1",
        training_config={"steps": tc.steps, "batch_size": tc.batch_size,
                         "lr": tc.lr, "seed": tc.seed, "block_size": block_size},
        expected_updates=batcher.update_count(tc.batch_size, tc.steps),
        holdout_fingerprint=holdouts.fingerprint(), root=base)

    ckpt = outdir / "m7-smoke-checkpoint"
    if ckpt.exists():
        raise knowledge.KnowledgeError(
            f"{ckpt} exists; refusing to overwrite a recorded run")
    result = train_fn(cfg, stream, val, tc, out_dir=ckpt, manifest=m, verbose=verbose)
    record["smoke_training"] = {
        "manifest_id": m.manifest_id,
        "steps": result["steps"], "updates": result["updates"],
        "expected_updates": m.expected_updates,
        "tokens_seen": result["tokens_seen"],
        "elapsed_s": result["elapsed_s"],
        "model_fingerprint": result["fingerprint"],
        "first_val_bpb": next((h["val_bpb"] for h in result["history"]
                               if "val_bpb" in h), None),
        "last_val_bpb": result["history"][-1].get("val_bpb"),
        "corpus_version": combined_version.version,
        "corpus_fingerprint": combined_version.fingerprint,
        "not_a_comparison": (
            "Fresh initialisation, no baseline on the same schedule, one seed. "
            "This loss is not evidence that the acquired corpus is better than "
            "anything, and corpus size is not a quality measure."),
    }

    # -- 7. evaluation admission ------------------------------------------
    eval_adm = access.admit_for_evaluation(
        combined_version,
        train_source_groups=combined_version.split.partition_sources("train"),
        train_dataset_fingerprints=[])
    record["evaluation_admission"] = eval_adm.as_dict()

    # -- 8. source catalogues ---------------------------------------------
    record["catalog_audit"] = catalog.audit()
    _write(outdir / "m7_rehearsal.json", record)
    return record


def _text_sha(text: str) -> str:
    from .ids import sha256_text
    return sha256_text(text)


def _domain(version: str) -> str:
    return version[len("skyla-"):].rsplit("-v7-", 1)[0]

"""Milestone 6 rehearsal: ingestion → domain corpora → selection → bounded training.

Requirement 9 asks for a governed training partition, preserved validation and
protected test partitions, a bounded ingestion and batching rehearsal, and only a
small smoke test of training. This module performs exactly that and nothing more.

The chain, with the artefact each stage leaves:

    ingest a synthetic source file        reports/data_governance/m6_ingest.json
    build domain corpora from the v1 set  reports/data_governance/m6_corpora.json
    select the trainable subset           reports/data_governance/m6_selection.json
    batch document-aware                  (fingerprint recorded above)
    train a bounded smoke run             reports/data_governance/m6_smoke.json
    evaluate through the gate             reports/data_governance/m6_result.json

Two claims this rehearsal does **not** make
-------------------------------------------
* A lower training loss is not evidence that the new corpus is better. The smoke
  run starts from a fresh initialisation every time, so its loss reflects the
  data's own entropy at that step, not a comparison. Requirement 9 says not to
  interpret it that way, and `m6_smoke.json` carries that statement as a field.
* The domain corpora are small subsets of a 132-document corpus. Their existence
  proves the partitioning machinery works; it does not prove coverage of seven
  knowledge areas. Coverage is measured in documents and reported with the gaps
  named.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import (access, batching, catalog, corpus_sets, domains, evaluation_record,
               holdout, ingest, manifest, pipeline, registry, review, selection)
from .ids import sha256_json


def _write(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return path


def run(*, root: str | Path = ".", out: str | Path = "reports/data_governance",
        steps: int = 30, block_size: int = 16, batch_size: int = 4,
        seed: int = 1337, verbose: bool = False) -> dict:
    base = Path(root)
    outdir = Path(out)
    outdir.mkdir(parents=True, exist_ok=True)
    record: dict = {"schema": "skyla-m6-rehearsal/1"}

    # -- 1. the governed source dataset (immutable, from Milestone 5) --------
    built = pipeline.build_dataset(root=base, seed=seed)
    dv = built["dataset_version"]
    stored = base / "datasets" / dv.dataset / dv.version
    if not stored.exists():
        registry.store(dv, root=base / "datasets")
    record["source_dataset"] = {
        "version": dv.version, "fingerprint": dv.fingerprint,
        "n_documents": dv.n_documents, "split_id": dv.split.split_id,
    }

    # -- 2. ingestion rehearsal over an authorised synthetic source ---------
    synth_dir = outdir / "_m6_synthetic_source"
    synth_dir.mkdir(parents=True, exist_ok=True)
    _write_seed_corpus(synth_dir)
    run_local = ingest.read_local(synth_dir, source_label="skyla-docs")
    proposal = ingest.assess(run_local)
    record["ingest"] = {
        "run_id": run_local.run_id(),
        "mode": run_local.mode,
        "proposal": proposal.as_dict(),
        "dedupe": ingest.dedupe_against(
            run_local, {d.text_sha256 for d in run_local.documents}),
    }
    if not proposal.promotable:
        record["ingest"]["refused"] = True
        _write(outdir / "m6_rehearsal.json", record)
        raise RuntimeError(
            f"ingestion rehearsal was refused: {proposal.problems}")

    # -- 3. quality metadata of the proposal ---------------------------------
    pruned = holdout.HoldoutRegistry(base / "datasets" / "holdout.json")
    reviews = review.ReviewRegistry(base / "datasets" / "review_registry.json")

    # -- 4. domain corpora ---------------------------------------------------
    records = list(dv.records)
    src_registry = _source_registry()
    corpora: dict[str, dict] = {}
    for area in ("programming", "language", "instruction_following"):
        try:
            out = corpus_sets.build_domain_corpus(
                _retitled(records, area), area=area,
                dataset=f"skyla-{area}", src_registry=src_registry, seed=seed)
        except corpus_sets.CorpusSetError as exc:
            corpora[area] = {"skipped": str(exc)}
            continue
        cdv = out["version"]
        path = base / "datasets" / cdv.dataset / cdv.version
        if not path.exists():
            registry.store(cdv, root=base / "datasets")
        corpora[area] = {
            "version": cdv.version, "fingerprint": cdv.fingerprint,
            "n_documents": cdv.n_documents, "n_bytes": cdv.n_bytes,
            "split_id": cdv.split.split_id,
            "counts": cdv.split.counts(),
            "excluded_from_source": out["n_excluded"],
            "quality_composite": cdv.quality["composite"].get("score"),
        }
    record["domain_corpora"] = corpora

    # -- 4b. the combined dataset and its mix manifest ----------------------
    # Built inside the rehearsal rather than by an ad-hoc script, so that one
    # command reproduces every version this milestone claims to have stored.
    # A combined dataset assembled outside the reproducible path would be a
    # result that exists on one machine and nowhere else.
    stored_versions = [registry.load(base / "datasets" / v["version"].rsplit("-", 1)[0]
                                     / v["version"])
                       for v in corpora.values() if v.get("version")]
    if len(stored_versions) >= 2:
        combined = corpus_sets.combine(
            stored_versions, dataset="skyla-combined-m6",
            weights={"programming": 0.6, "language": 0.15,
                     "instruction_following": 0.25},
            src_registry=src_registry, seed=seed)
        cpath = base / "datasets" / combined.dataset / combined.version
        if not cpath.exists():
            registry.store(combined, root=base / "datasets")
        record["combined"] = {
            "version": combined.version,
            "fingerprint": combined.fingerprint,
            "n_documents": combined.n_documents,
            "n_bytes": combined.n_bytes,
            "constituents": combined.quality["mix"]["constituents"],
            "frozen_check": corpus_sets.verify_frozen(
                stored_versions + [combined], root=base / "datasets"),
        }
        if verbose:
            print(f"  combined: {combined.version} ({combined.n_documents} docs)")

    # -- 5. selection: quarantine and holdout enforced ----------------------
    sel = selection.select(dv, partition="train", holdouts=pruned, reviews=reviews)
    record["selection"] = sel.as_dict()
    if verbose:
        print(f"  selection: {sel.n_selected} of {sel.n_candidates} train documents")
        for k, v in sel.excluded.items():
            if k != "not_in_partition":
                print(f"    excluded {k}: {len(v)}")

    # A partition that includes a protected document must never be readable.
    guarded = selection.select(dv, partition="test", holdouts=pruned, reviews=reviews)
    record["protected_partition_check"] = {
        "partition": "test",
        "n_selected": guarded.n_selected,
        "excluded_protected": len(guarded.excluded.get("protected_benchmark", [])),
        "properly_guarded": guarded.n_selected == 0,
    }

    # -- 6. batching ---------------------------------------------------------
    chosen = set(sel.doc_ids)
    docs_for_batch = [(r.doc_id, list(r.text.encode("utf-8")))
                      for r in dv.records if r.doc_id in chosen]
    if not docs_for_batch:
        raise RuntimeError("selection is empty; nothing to batch")
    batcher = batching.DocumentAwareBatcher(docs_for_batch, block_size=block_size,
                                            seed=seed)
    train_ids, spans = batcher.window_batches(batch_size, steps=steps)
    crossing = batcher.verify_spans(train_ids, spans, docs_for_batch)
    record["batching"] = {
        "documents": len(docs_for_batch),
        "windows": batcher.n_windows,
        "coverage": batcher.coverage(docs_for_batch),
        "fingerprint": batcher.fingerprint(),
        "document_aware": True,
        "spans_crossing_documents": crossing,
        "spans_verified": not crossing,
        "separator_byte_between_windows": 0,
    }

    # -- 7. bounded smoke training -----------------------------------------
    from skyla.prime.model import PrimeConfig
    from skyla.prime.train import TrainConfig, train

    test_ids = set(dv.split.partition_ids("test"))
    val_ids = [0]
    for r in dv.records:
        if r.doc_id in test_ids:
            val_ids.extend(list(r.text.encode("utf-8")))
    if len(val_ids) <= 1:
        raise RuntimeError("no protected evaluation text available")

    cfg = PrimeConfig(vocab_size=256, n_layer=1, n_head=2, n_embd=16,
                      block_size=block_size)
    tc = TrainConfig(steps=steps, batch_size=batch_size, lr=0.01, seed=seed,
                     warmup=max(1, steps // 10), eval_every=max(1, steps // 3))
    adm = access.admit_for_training(dv, holdouts=pruned,
                                    approved_fingerprints={dv.fingerprint},
                                    partition="train")
    record["training_admission"] = adm.as_dict()
    adm.raise_if_denied()

    m = manifest.build(
        dv, adm, tokenizer_fingerprint="byte-level/v1",
        scoring_fingerprint="nats-per-byte/v1",
        training_config={"steps": tc.steps, "batch_size": tc.batch_size,
                         "lr": tc.lr, "seed": tc.seed, "block_size": block_size},
        expected_updates=batcher.update_count(tc.batch_size, tc.steps),
        holdout_fingerprint=pruned.fingerprint(), root=base)

    ckpt = outdir / "m6-smoke-checkpoint"
    if ckpt.exists():
        raise RuntimeError(f"{ckpt} exists; refusing to overwrite a recorded run")
    result = train(cfg, train_ids, val_ids, tc, out_dir=ckpt, manifest=m,
                   verbose=verbose)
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
        "selection_id": sel.selection_id(),
        "selection_fingerprint": sel.fingerprint(),
        "not_a_comparison": (
            "The loss is from a fresh initialisation on this data at this step "
            "count. It is not evidence that this corpus is better than another: "
            "no baseline was trained on the same schedule, and one run with one "
            "seed cannot establish a difference."),
    }

    # -- 8. evaluation through the gate -------------------------------------
    eval_adm = access.admit_for_evaluation(
        dv, train_source_groups=dv.split.partition_sources("train"),
        train_dataset_fingerprints=[])
    record["evaluation_admission"] = eval_adm.as_dict()
    if eval_adm.admitted:
        res = evaluation_record.record_from_admission(
            eval_adm, metric="val_bpb",
            value=record["smoke_training"]["last_val_bpb"],
            eval_config={"block_size": block_size, "batch_size": batch_size,
                         "windows": tc.eval_windows},
            split_id=dv.split.split_id,
            source_group_manifest_sha256=sha256_json(dv.split.partition_manifest()),
            tokenizer_fingerprint="byte-level/v1",
            model_fingerprint=result["fingerprint"],
            scoring_fingerprint="nats-per-byte/v1",
            commit=m.code.get("commit") or "unknown",
            commit_dirty=m.code.get("dirty"),
            n_documents=len(test_ids), n_tokens=len(val_ids) - 1,
            caveats=[record["smoke_training"]["not_a_comparison"]])
        res.save(outdir / "m6_result.json")
        record["evaluation"] = res.as_dict()

    # -- 8b. every stored version still hashes as recorded ------------------
    all_versions = list(stored_versions) + ([combined] if "combined" in record else [])
    record["frozen_check"] = corpus_sets.verify_frozen(all_versions, root=base / "datasets")

    # -- 9. catalog audit ---------------------------------------------------
    record["catalog_audit"] = catalog.audit()
    _write(outdir / "m6_rehearsal.json", record)
    return record


def _source_registry():
    from .sources import internal_sources
    return internal_sources()


def _retitled(records, area: str):
    """Give each domain corpus its own record ids.

    Two dataset versions whose documents share ids would collide when combined,
    because `registry.build` refuses duplicate doc ids. Prefixing by area keeps
    the content hashes identical (so provenance is unchanged) while making the
    versions independent.
    """
    out = []
    for r in records:
        out.append(registry.Record(
            doc_id=f"{area}#{r.doc_id}", source_id=r.source_id, path=r.path,
            text=r.text, licence_id=r.licence_id, byte_length=r.byte_length))
    return out


def _write_seed_corpus(target: Path) -> None:
    """Write a small, deterministic synthetic source.

    Deliberately contains: a document that is clean, a document with a REVIEW
    finding (so the quarantine path is exercised), and nothing with a BLOCK
    finding. The files are generated here rather than committed so that the
    repository carries no artefact that looks like acquired data.
    """
    (target / "reasoning.md").write_text(
        "# Worked example\n\n"
        "Given that a train travels 120 km in 1.5 hours, its mean speed is\n"
        "80 km/h. Step 1: compute the quotient. Step 2: check the units.\n"
        "Therefore the answer is 80 km/h.\n", encoding="utf-8")
    (target / "explanation.md").write_text(
        "# Why caching helps\n\n"
        "A cache reduces the number of expensive operations because repeated\n"
        "requests are served from memory. Therefore latency falls. Step 1 is to\n"
        "identify the repeated access pattern.\n", encoding="utf-8")
    (target / "config_example.md").write_text(
        "# Configuration example\n\n"
        "password = " + "notarealpassword9" + "\n", encoding="utf-8")

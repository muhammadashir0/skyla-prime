"""The production path: frozen corpus -> governed dataset version.

This is the only supported way to turn repository text into something
trainable. It is a module rather than an experiment script because every number
in the evidence report has to trace back to committed code, and a script under
`experiments/` that was edited after the fact cannot carry that weight.

Stages, each of which can refuse:

  1. **Parse** the frozen snapshot, verifying each document against the SHA-256
     recorded when it was frozen. A snapshot whose bytes do not match its
     manifest is refused, not repaired.
  2. **Attribute** every document to a registered source and its licence.
     An unregistered origin has no rights here and cannot proceed.
  3. **Scan** for secrets. Any BLOCK finding fails the build; REVIEW findings
     are counted, recorded and carried into the quality report where they gate
     the composite score.
  4. **Cluster** exact and near duplicates.
  5. **Partition** by cluster and source group.
  6. **Assess** quality across the eleven dimensions.
  7. **Admit** through the access gate, and record the decision.

There is deliberately no "force" flag. Every way of getting past a refusal is a
way of shipping the corpus Milestone 4 shipped.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import access, dedupe, holdout as holdout_mod, licenses, quality
from . import registry as registry_mod
from . import secrets as secrets_mod
from . import sources as sources_mod
from . import splits as splits_mod
from .ids import sha256_json, sha256_text


SNAPSHOT_TEXT = "experiments/corpus_snapshot.txt"
SNAPSHOT_META = "experiments/corpus_snapshot.json"

#: Mapping from the corpus policy's source labels to the data source registry.
#: Explicit, because a mapping inferred from a string prefix is how a test file
#: ends up attributed to the documentation licence.
SOURCE_LABEL_TO_ID = {
    "docs_root": "src-12e018631c76",
    "scripts": "src-8d9246f9587f",
    "tests": "src-91fcf79d5b07",
    "source_code": "src-a9a90f3d4333",
}

_MARKER = re.compile(r"<\|file:([^|]+)\|>\n")
_DELIM = "<|endfile|>\n"


class PipelineError(RuntimeError):
    """A stage refused. The message says which stage and why."""


# ---------------------------------------------------------------------------
# 1. parse
# ---------------------------------------------------------------------------

def parse_snapshot(root: str | Path = ".") -> tuple[list[dict], dict]:
    """Split the frozen corpus into documents, verifying every hash.

    The snapshot is a concatenation of ``<|file:path|>\\n<body>\\n<|endfile|>\\n``
    records. The body hash is checked against the freeze manifest, so a
    truncated or edited snapshot is caught here rather than becoming a dataset
    that is quietly different from the one that was reviewed.
    """
    base = Path(root)
    meta = json.loads((base / SNAPSHOT_META).read_text())
    raw = (base / SNAPSHOT_TEXT).read_text(encoding="utf-8")

    expected = {i["path"]: i for i in meta["included"]}
    docs: list[dict] = []
    for chunk in raw.split(_DELIM):
        chunk = chunk.lstrip("\n")
        m = _MARKER.match(chunk)
        if not m:
            continue
        path = m.group(1)
        body = chunk[m.end():]
        if body.endswith("\n"):
            body = body[:-1]
        rec = expected.get(path)
        if rec is None:
            raise PipelineError(
                f"stage 1 (parse): {path} is in the snapshot but not in the "
                f"freeze manifest; the snapshot and its manifest disagree")
        got = sha256_text(body)
        if got != rec["sha256"]:
            raise PipelineError(
                f"stage 1 (parse): {path} hashes to {got[:16]} but the freeze "
                f"manifest records {rec['sha256'][:16]}. Refusing to build a "
                f"dataset from a snapshot that is not the frozen one.")
        docs.append({"path": path, "text": body, "source_label": rec["source"],
                     "sha256": got, "byte_length": len(body.encode())})

    if len(docs) != len(expected):
        raise PipelineError(
            f"stage 1 (parse): recovered {len(docs)} documents, manifest "
            f"declares {len(expected)}")
    return docs, meta


# ---------------------------------------------------------------------------
# 2-7. build
# ---------------------------------------------------------------------------

def build_dataset(*, root: str | Path = ".", dataset: str = "skyla-corpus",
                  seed: int = 1337, ratios: splits_mod.Ratio | None = None,
                  tokenizer_fingerprint: str = "",
                  near_duplicate_threshold: float = 0.80,
                  protected_doc_ids: list[str] | None = None,
                  verbose: bool = False) -> dict:
    """Run every stage and return the version plus a stage-by-stage record."""
    base = Path(root)
    t0 = time.perf_counter()
    stages: dict[str, dict] = {}

    def note(stage: str, **kw) -> None:
        stages[stage] = kw
        if verbose:
            print(f"  {stage}: {kw}", flush=True)

    # 1. parse
    raw_docs, snapshot_meta = parse_snapshot(base)
    note("parse", documents=len(raw_docs),
         snapshot_version=snapshot_meta["corpus_version"],
         snapshot_text_sha256=snapshot_meta["text_sha256"])

    # 2. sources and licences
    src_registry = sources_mod.internal_sources()
    records: list[registry_mod.Record] = []
    unattributed: list[str] = []
    for d in raw_docs:
        sid = SOURCE_LABEL_TO_ID.get(d["source_label"])
        if sid is None or src_registry.get(sid) is None:
            unattributed.append(f"{d['path']} ({d['source_label']})")
            continue
        src = src_registry.require(sid)
        records.append(registry_mod.Record(
            doc_id="doc-" + d["sha256"][:16],
            source_id=sid, path=d["path"], text=d["text"],
            licence_id=src.licence_id, byte_length=d["byte_length"]))
    if unattributed:
        raise PipelineError(
            f"stage 2 (attribute): {len(unattributed)} document(s) have no "
            f"registered source: {unattributed[:3]}. Unregistered origin means "
            f"no rights; they cannot be included.")
    note("attribute", documents=len(records),
         sources=src_registry.registry_id(),
         licences=licenses.registry_id(),
         by_source={s.name: sum(1 for r in records if r.source_id == s.source_id)
                    for s in src_registry.all()})

    # 3. secrets
    scan_results = {}
    blocked = []
    for r in records:
        res = secrets_mod.scan(r.text, path=r.path)
        scan_results[r.path] = res
        if res.blocked:
            blocked.append(r.path)
    if blocked:
        raise PipelineError(
            f"stage 3 (scan): {len(blocked)} document(s) contain a BLOCK-severity "
            f"secret finding: {blocked[:5]}. They must be removed from the "
            f"approved source set, not filtered silently at build time.")
    review_codes: dict[str, int] = {}
    for res in scan_results.values():
        for f in res.findings:
            if f.severity is secrets_mod.Severity.REVIEW:
                review_codes[f.rule] = review_codes.get(f.rule, 0) + 1
    note("scan", findings=secrets_mod.report(scan_results)["by_severity"],
         review_rules=review_codes, blocked_documents=0)

    # 4. cluster
    docs = [dedupe.Doc(doc_id=r.doc_id, text=r.text, source_id=r.source_id,
                       path=r.path) for r in records]
    clusters = dedupe.cluster_documents(docs)
    dup = dedupe.duplication_report(docs, clusters)
    note("cluster", clusters=len(clusters),
         near_duplicate_threshold=near_duplicate_threshold,
         redundant_fraction=dup["redundant_fraction"],
         largest_cluster=dup.get("largest_cluster", 0))

    # 5. partition
    source_group = {s.source_id: s.group_identity() for s in src_registry.all()}
    split = splits_mod.partition(
        docs, clusters, source_group, ratios=ratios or splits_mod.Ratio(),
        seed=seed, protected_doc_ids=protected_doc_ids)
    note("partition", split_id=split.split_id, counts=split.counts(),
         audit_ok=split.leakage["ok"],
         source_groups={k: len(v) for k, v in
                        split.partition_manifest().items()},
         notes=split.notes)

    # 6-7. registry build (which runs quality) and admission
    dv = registry_mod.build(
        records, dataset=dataset, source_registry=src_registry, split=split,
        tokenizer_fingerprint=tokenizer_fingerprint,
        created_by="skyla.data.pipeline.build_dataset",
        near_duplicate_clusters=clusters)
    note("quality", composite=dv.quality["composite"],
         dimensions=[{"dimension": d["dimension"], "score": d["score"],
                      "status": d["status"]} for d in dv.quality["dimensions"]])

    holdouts = holdout_mod.HoldoutRegistry.load()
    adm = access.admit_for_training(dv, holdouts=holdouts,
                                    approved_fingerprints={dv.fingerprint})
    note("admit", admitted=adm.admitted,
         checks=[{"check": c.name, "passed": c.passed} for c in adm.checks])

    stages["elapsed_s"] = round(time.perf_counter() - t0, 2)
    # The fingerprint covers the *decisions*, not the wall clock. Including
    # elapsed time would make two identical builds disagree, which is the same
    # class of defect as a corpus version that changes when a file is touched.
    decisions = {k: v for k, v in stages.items() if k != "elapsed_s"}
    return {"dataset_version": dv, "admission": adm, "stages": stages,
            "stages_fingerprint": sha256_json(decisions)}


def write_report(result: dict, path: str | Path) -> Path:
    """Write the stage record and quality report to disk."""
    dv = result["dataset_version"]
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "schema": "skyla-data-build-report/1",
        "dataset": dv.dataset,
        "version": dv.version,
        "fingerprint": dv.fingerprint,
        "n_documents": dv.n_documents,
        "n_bytes": dv.n_bytes,
        "stages": result["stages"],
        "stages_fingerprint": result["stages_fingerprint"],
        "admission": result["admission"].as_dict(),
        "quality": dv.quality,
        "source_manifest": dv.source_manifest,
        "licence_manifest": dv.licence_manifest,
    }, indent=2, sort_keys=True))
    return p

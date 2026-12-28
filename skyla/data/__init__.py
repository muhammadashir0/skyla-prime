"""SKYLA data subsystem: registries, provenance, partitioning and access control.

This package exists so that dataset governance is a *mechanism* rather than a
set of conventions maintained by memory. The Milestone 4 post-mortem found two
classes of defect that no amount of experiment-script discipline could have
prevented:

  * the training corpus and the evaluation corpus were built from the same tree,
    so 99% of the "held out" text had been trained on;
  * a checkpoint was published whose training corpus contained a credential,
    and nothing in the pipeline had an opinion about whether that mattered.

Both are structural. The fix is to make identity, licence and provenance
properties of the data itself, checked at the boundary where data enters the
pipeline, rather than claims in a report.

Design rules this package follows:

  * **Stdlib only.** The target machine has 2 CPUs, ~3 GB RAM and restricted
    package access. A governance layer that needs a GPU or a 200 MB dependency
    does not get used.
  * **Immutable versions.** A dataset version is content-addressed over its
    documents. A commit, a report or a benchmark result can never change an
    existing version, because the version is not a label anyone assigns.
  * **Fail closed.** Unknown licence, unknown provenance, unresolved split or a
    protected evaluation set in the training input is a rejection, not a
    warning.
  * **No secret values in output.** Scanners report paths and line numbers;
    values are never returned, logged or stored.

Modules:

    ids        stable hashing helpers used by every other module
    licenses   licence registry and eligibility decisions
    sources    source registry with provenance and licence binding
    secrets    secret and privacy scanning
    quality    document and dataset quality scoring
    dedupe     exact and near-duplicate detection
    splits     source-aware, leak-resistant partitioning
    registry   immutable dataset registry and manifests
    holdout    protected evaluation sets
    access     the gate training and evaluation must pass through
    guardian   model provenance states and checkpoint admission control
    manifest   training manifests, checkpoint provenance and audit records
    batching   document-aware windows and deterministic shuffling
    pipeline   the supported path from frozen corpus to governed dataset
"""
from __future__ import annotations

__all__ = [
    "ids",
    "licenses",
    "sources",
    "secrets",
    "quality",
    "dedupe",
    "splits",
    "registry",
    "holdout",
    "access",
    "guardian",
    "manifest",
    "batching",
    "pipeline",
]

SCHEMA_VERSION = "skyla-data/1"

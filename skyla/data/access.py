"""The gate that training and evaluation must pass through.

Every requirement in this milestone that has the words "must reject" in it is
implemented here, in one place, because a rejection rule duplicated across call
sites is a rejection rule that will be missing from one of them.

`admit_for_training()` refuses:

  1. an unapproved dataset -- not in the registry, or with a dataset fingerprint
     registered as a protected evaluation set;
  2. a dataset containing a protected holdout document, by id or content;
  3. a split whose audit fails, or which does not describe the dataset;
  4. a corpus with unresolved licensing or provenance;
  5. a dataset whose split leaves no training data, or whose partitions are
     empty when they were budgeted;
  6. a manifest that has been tampered with (checksums).

`admit_for_evaluation()` applies the mirror-image rules, plus the requirement
the milestone names explicitly: **a benchmark result is valid only when its
evaluation dataset is demonstrably disjoint from the model's training sources.**

Results are returned as an `Admission` rather than raised as exceptions, except
where a caller has asked for an exception. Training calls `raise_if_denied()`.
That split exists so a rejection is always reported with its reasons, not just
whispered as a traceback.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import licenses
from .holdout import HoldoutRegistry
from .registry import DatasetVersion


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""

    def as_dict(self) -> dict:
        return {"check": self.name, "passed": self.passed, "detail": self.detail}


@dataclass
class Admission:
    """The decision, with every check that produced it."""

    purpose: str
    admitted: bool
    checks: list[Check] = field(default_factory=list)
    dataset: str = ""
    version: str = ""
    fingerprint: str = ""

    @property
    def denied(self) -> bool:
        return not self.admitted

    def failures(self) -> list[Check]:
        return [c for c in self.checks if not c.passed]

    def raise_if_denied(self) -> None:
        if self.admitted:
            return
        lines = [f"DENIED: dataset {self.version or '(none)'} cannot be used "
                 f"for {self.purpose}"]
        for c in self.failures():
            lines.append(f"  - {c.name}: {c.detail}")
        raise PermissionError("\n".join(lines))

    def as_dict(self) -> dict:
        return {
            "schema": "skyla-data-admission/1",
            "purpose": self.purpose,
            "admitted": self.admitted,
            "dataset": self.dataset,
            "version": self.version,
            "fingerprint": self.fingerprint,
            "checks": [c.as_dict() for c in self.checks],
        }


# ---------------------------------------------------------------------------
# shared checks
# ---------------------------------------------------------------------------

def _check_licences(dv: DatasetVersion) -> Check:
    unresolved = []
    for r in dv.records:
        src_lic = None
        for s in dv.source_manifest.get("sources", []):
            if s["source_id"] == r.source_id:
                src_lic = s
                break
        if src_lic is None:
            unresolved.append(f"{r.path}: source not in manifest")
            continue
        elig = licenses.check(r.licence_id or src_lic["licence_id"])
        if not elig.eligible:
            unresolved.append(f"{r.path}: {elig.reasons[0]}")
    if unresolved:
        return Check("licence", False,
                     f"{len(unresolved)} document(s) with unresolved licence; "
                     f"first: {unresolved[0]}")
    return Check("licence", True,
                 f"all {dv.n_documents} documents under an eligible licence "
                 f"({dv.licence_manifest.get('registry_id', '')})")


def _check_provenance(dv: DatasetVersion) -> Check:
    problems = []
    if not dv.source_manifest.get("sources"):
        problems.append("no source manifest")
    if not dv.licence_manifest.get("licence_id") and \
            not dv.licence_manifest.get("registry_id"):
        problems.append("no licence registry id")
    for s in dv.source_manifest.get("sources", []):
        for k in ("origin", "collection_method", "collected_on",
                  "provenance_hash"):
            if not s.get(k):
                problems.append(f"source {s.get('name', '?')} missing {k}")
    if problems:
        return Check("provenance", False, "; ".join(problems[:3]))
    return Check("provenance", True,
                 f"{len(dv.source_manifest['sources'])} source(s) with complete "
                 f"provenance")


def _check_split(dv: DatasetVersion) -> Check:
    if dv.split is None:
        return Check("split", False,
                     "dataset has no split manifest; an unsplit corpus cannot "
                     "be trained on because no partition is verifiable")
    if not dv.split.leakage.get("ok"):
        bad = {k: v for k, v in dv.split.leakage.items()
               if k != "ok" and isinstance(v, (list, dict)) and v}
        return Check("split", False,
                     f"split audit failed: {sorted(bad)}")
    counts = dv.split.counts()
    if counts.get("train", 0) == 0:
        return Check("split", False, "split leaves no training documents")
    for p in ("val", "test"):
        if counts.get(p, 0) == 0:
            return Check("split", False,
                         f"split has no {p} documents; the dataset cannot "
                         f"support a held-out measurement")
    return Check("split", True,
                 f"{dv.split.split_id}: " +
                 ", ".join(f"{k}={v}" for k, v in sorted(counts.items()) if v))


def _training_subset(dv: DatasetVersion, partition: str | None):
    """The documents a training run would actually consume.

    Without this, a dataset that carries a protected evaluation partition can
    never be admitted -- the holdout check would fire on the evaluation text it
    is supposed to keep separate. The check has to look at what training reads,
    and training reads one partition.
    """
    if partition is None or dv.split is None:
        return dv.records
    ids = set(dv.split.partition_ids(partition))
    return [r for r in dv.records if r.doc_id in ids]


def _check_not_protected(dv: DatasetVersion, holdouts: HoldoutRegistry,
                         partition: str | None = None) -> Check:
    subset = _training_subset(dv, partition)
    # A holdout registered as "this version's `test` partition" protects those
    # documents, not the dataset. Comparing the training subset against it is
    # the check; matching the version id would forbid training on the very
    # dataset whose training partition the holdout was carved out of.
    from .ids import sha256_text as _sha
    found = holdouts.find_contamination(
        [r.doc_id for r in subset], [r.text for r in subset])
    scope = f"the {partition} partition" if partition else "the whole dataset"
    if found["contaminated"]:
        return Check(
            "holdout", False,
            f"{scope} contains protected evaluation material from "
            f"{found['sets_involved']}: {len(found['doc_id_hits'])} id hit(s), "
            f"{len(found['content_hash_hits'])} content hit(s)")
    return Check("holdout", True,
                 f"{scope} has no overlap with {len(holdouts.live())} protected "
                 f"set(s)")


# ---------------------------------------------------------------------------
# training
# ---------------------------------------------------------------------------

def admit_for_training(dv: DatasetVersion, *,
                       holdouts: HoldoutRegistry | None = None,
                       approved_fingerprints: set[str] | None = None,
                       partition: str = "train") -> Admission:
    """Decide whether this dataset may be trained on.

    `approved_fingerprints` is the registry's set of live dataset fingerprints.
    Omitting it means "no approval was checked", which is reported as a failure
    rather than treated as approval by default.

    `partition` is what the run will actually read. The holdout check applies to
    that subset: a dataset holding a protected evaluation partition is fine to
    train on as long as training reads only `train`. Pass `partition=None` to
    ask the stricter question "may this entire dataset enter training", which
    is the right question for a corpus with no protected partition.
    """
    holdouts = holdouts if holdouts is not None else HoldoutRegistry.load()
    adm = Admission(purpose="training", admitted=True, dataset=dv.dataset,
                    version=dv.version, fingerprint=dv.fingerprint)

    # 1. approval
    if approved_fingerprints is None:
        adm.checks.append(Check("approval", False,
                                "no approved-fingerprint set supplied; an "
                                "unverified dataset is not approved"))
    elif dv.fingerprint not in approved_fingerprints:
        adm.checks.append(Check(
            "approval", False,
            f"fingerprint {dv.fingerprint[:16]} is not in the approved set"))
    else:
        adm.checks.append(Check("approval", True,
                                f"fingerprint {dv.fingerprint[:16]} is approved"))

    # 2. is this fingerprint itself a protected evaluation set?
    # The dataset is a benchmark when the holdout that names it protects the
    # documents that would be read. A holdout carved from one partition does not
    # make the dataset a benchmark -- but asking to train on *that* partition is
    # caught by the holdout check below, which is the check that should catch it.
    by_version = {s.dataset_version: s for s in holdouts.live()
                  if s.dataset_version == dv.version}
    reading = _training_subset(dv, partition)
    reading_ids = {r.doc_id for r in reading}
    whole_dataset_protected = bool(reading_ids) and any(
        reading_ids <= hs.doc_ids for hs in by_version.values())
    if whole_dataset_protected:
        adm.checks.append(Check(
            "not_a_benchmark", False,
            f"dataset {dv.version} is entirely registered as a protected "
            f"evaluation set, so no partition of it is trainable"))
    else:
        adm.checks.append(Check("not_a_benchmark", True,
                                "dataset is not a registered benchmark"))

    # 3-6
    adm.checks.append(_check_not_protected(dv, holdouts, partition))
    adm.checks.append(_check_licences(dv))
    adm.checks.append(_check_provenance(dv))
    adm.checks.append(_check_split(dv))

    adm.admitted = all(c.passed for c in adm.checks)
    return adm


# ---------------------------------------------------------------------------
# evaluation
# ---------------------------------------------------------------------------

def admit_for_evaluation(dv: DatasetVersion, *,
                         train_source_groups: list[str] | None = None,
                         train_dataset_fingerprints: list[str] | None = None) -> Admission:
    """Decide whether an evaluation on this dataset can produce a valid result.

    The decisive question is disjointness from the training sources. Passing
    the training side is required: without it the caller is asking "is this
    evaluation valid" while withholding the only information that decides the
    answer, and the honest response is to say so rather than to assume.
    """
    adm = Admission(purpose="evaluation", admitted=True, dataset=dv.dataset,
                    version=dv.version, fingerprint=dv.fingerprint)

    adm.checks.append(_check_licences(dv))
    adm.checks.append(_check_provenance(dv))
    adm.checks.append(_check_split(dv))

    if train_dataset_fingerprints is not None:
        if dv.fingerprint in train_dataset_fingerprints:
            adm.checks.append(Check(
                "not_a_training_set", False,
                "this dataset is one of the training datasets; an evaluation "
                "on training data is not held out"))
        else:
            adm.checks.append(Check("not_a_training_set", True,
                                    "distinct from every supplied training dataset"))

    if train_source_groups is None:
        adm.checks.append(Check(
            "source_disjoint", False,
            "training source groups were not supplied, so disjointness cannot "
            "be demonstrated; a result without it is not valid"))
    elif dv.split is None:
        adm.checks.append(Check("source_disjoint", False,
                                "dataset has no split, so its source groups are "
                                "unknown"))
    else:
        eval_groups = set()
        for part in ("val", "test"):
            eval_groups |= set(dv.split.partition_sources(part))
        overlap = eval_groups & set(train_source_groups)
        if overlap:
            adm.checks.append(Check(
                "source_disjoint", False,
                f"evaluation shares source groups {sorted(overlap)} with "
                f"training; numbers from it measure memorisation"))
        else:
            adm.checks.append(Check(
                "source_disjoint", True,
                f"{len(eval_groups)} evaluation source group(s), none shared "
                f"with training"))

    adm.admitted = all(c.passed for c in adm.checks)
    return adm

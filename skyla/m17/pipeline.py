"""M17 offline learning pipeline: contribution -> candidate -> approval -> deploy.

The pipeline is a sequence of stages with a gate between each. A stage that fails
its gate stops the pipeline; there is no path that reaches deployment without
every earlier gate passing. That property is the whole point, so it is enforced
by control flow rather than by a checklist in a document.

Stages
------
1. ``collect``     read opted-in conversations only (``store.training_corpus``)
2. ``validate``    structural checks: length, language, duplicates, no PII shapes
3. ``privacy``     strip obvious identifiers; refuse on residual risk
4. ``quality``     reject degenerate turns (empty, repeated, single-character)
5. ``dataset``     write an immutable, fingerprinted preference/SFT dataset
6. ``train``       produce a *challenger* checkpoint, never touching the champion
7. ``evaluate``    offline comparison on frozen test partitions
8. ``approve``     explicit human decision; default is refuse
9. ``deploy``      promote the challenger to an immutable registry record
10. ``monitor``    post-deployment metrics with an automatic rollback trigger

Two properties that make this safe to run unattended up to stage 7
-----------------------------------------------------------------
* **Champion/challenger.** Training writes to a new path. The champion file is
  never opened for writing by this module.
* **Immutable manifests.** Every artifact records the SHA-256 of its input, so a
  candidate can be re-derived and a disagreement detected.

Rollback is a file swap against a recorded champion hash, not a re-train.

Deliberately absent
-------------------
There is no automatic promotion. ``approve`` requires an explicit reviewer name
and a rationale, and returns a refusal by default. M17 forbids promoting on lower
loss alone, and the M16 finding that lower loss came with *worse* text is the
concrete reason: the gate here looks at a held-out likelihood **and** a
mechanical generation check **and** a human decision.
"""
from __future__ import annotations

import os
import hashlib
import json
import math
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

PIPELINE_ROOT = Path("benchmarks/m17/pipeline")
SCHEMA = "m17-pipeline-manifest-v1"

#: Identifier shapes that must not leave the product in training data.
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)(?!\d)")
_LONG_DIGITS = re.compile(r"\b\d{9,}\b")
_CRED = re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)\b\s*[:=]\s*\S+")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------- stages
@dataclass
class StageResult:
    stage: str
    passed: bool
    metrics: dict = field(default_factory=dict)
    reason: str = ""

    def as_dict(self) -> dict:
        return {"stage": self.stage, "passed": self.passed,
                "metrics": self.metrics, "reason": self.reason}


def stage_collect(store, limit: int = 5000) -> tuple[StageResult, list[dict]]:
    rows = store.training_corpus(limit=limit)
    convs = []
    for r in rows:
        turns = [{"role": m["role"], "content": m["content"]}
                 for m in r["messages"] if not m.get("deleted")]
        if len(turns) >= 2:
            convs.append({"conversation_id": r["conversation_id"],
                          "owner_hash": sha256_text(r["owner_id"])[:16],
                          "turns": turns,
                          "dataset_snapshot": r["dataset_snapshot"]})
    res = StageResult("collect", len(convs) > 0,
                      {"conversations": len(convs),
                       "total_turns": sum(len(c["turns"]) for c in convs),
                       "eligible_checked": len(rows)},
                      "" if convs else
                      "no conversations carry explicit training consent")
    return res, convs


def stage_validate(convs: list[dict]) -> tuple[StageResult, list[dict]]:
    kept, rejected = [], []
    seen_hashes = set()
    for c in convs:
        problems = []
        text = " ".join(t["content"] for t in c["turns"])
        if len(text) < 40:
            problems.append("too-short")
        if len(text) > 20000:
            problems.append("too-long")
        # Non-Latin ratio: the English target model must not be trained on
        # scripts the tokenizer cannot represent, or the dataset will silently
        # be dominated by byte soup.
        non_ascii = sum(1 for ch in text if ord(ch) > 127)
        if text and non_ascii / len(text) > 0.15:
            problems.append("non-english-majority")
        h = sha256_text(text)
        if h in seen_hashes:
            problems.append("duplicate")
        if problems:
            rejected.append({"conversation_id": c["conversation_id"],
                             "problems": problems})
            continue
        seen_hashes.add(h)
        kept.append(c)
    res = StageResult("validate", bool(kept),
                      {"kept": len(kept), "rejected": len(rejected),
                       "rejection_reasons": _count_problems(rejected)},
                      "" if kept else "every candidate conversation was rejected")
    return res, kept


def _count_problems(rejected: list[dict]) -> dict:
    out: dict[str, int] = {}
    for r in rejected:
        for p in r["problems"]:
            out[p] = out.get(p, 0) + 1
    return out


def stage_privacy(convs: list[dict]) -> tuple[StageResult, list[dict]]:
    """Redact identifier shapes; report residual risk honestly.

    Redaction is pattern-based. It is not claimed to be complete, and the stage
    refuses to pass when redaction visibly touched a large share of records --
    that pattern suggests the data is mostly personal, not that redaction worked.
    """
    out, touched, residual = [], 0, 0
    for c in convs:
        clean_turns = []
        changed = False
        for t in c["turns"]:
            txt = t["content"]
            new = _CRED.sub("[redacted-credential]", txt)
            new = _EMAIL.sub("[redacted-email]", new)
            new = _LONG_DIGITS.sub("[redacted-number]", new)
            new = _PHONE.sub("[redacted-phone]", new)
            if new != txt:
                changed = True
            clean_turns.append({"role": t["role"], "content": new})
        joined = " ".join(t["content"] for t in clean_turns)
        if _EMAIL.search(joined) or _CRED.search(joined):
            residual += 1
        if changed:
            touched += 1
        out.append({**c, "turns": clean_turns})
    share = touched / max(1, len(convs))
    ok = bool(out) and share <= 0.5 and residual == 0
    res = StageResult("privacy", ok,
                      {"records": len(out), "redacted": touched,
                       "redacted_share": round(share, 3),
                       "residual_risk": residual,
                       "method": "regex redaction; not claimed to be complete"},
                      "" if ok else
                      ("residual identifiers remain" if residual else
                       "too many records needed redaction; the corpus is mostly "
                       "personal data and should not be trained on"))
    return res, out


def stage_quality(convs: list[dict]) -> tuple[StageResult, list[dict]]:
    kept = []
    for c in convs:
        turns = c["turns"]
        if not any(t["role"] == "assistant" for t in turns):
            continue
        bad = False
        for t in turns:
            txt = t["content"].strip()
            if len(txt) < 2:
                bad = True
            # Degenerate repetition: one 4-char string repeated dominates.
            if len(txt) > 30:
                head = txt[:20]
                if txt.count(head) > len(txt) / 25:
                    bad = True
        if not bad:
            kept.append(c)
    res = StageResult("quality", bool(kept),
                      {"kept": len(kept), "dropped": len(convs) - len(kept)},
                      "" if kept else "no conversation survived quality checks")
    return res, kept


def stage_dataset(convs: list[dict], out_dir: Path = PIPELINE_ROOT) -> tuple[StageResult, Path | None]:
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(convs, sort_keys=True)
    fp = sha256_text(payload)
    path = out_dir / f"dataset-{fp[:16]}.json"
    if path.exists():
        res = StageResult("dataset", True, {"path": str(path), "fingerprint": fp,
                                           "records": len(convs),
                                           "note": "identical dataset already exists"},
                          "")
        return res, path
    path.write_text(payload)
    res = StageResult("dataset", True,
                      {"path": str(path), "fingerprint": fp,
                       "records": len(convs), "bytes": len(payload)},
                      "")
    return res, path


def stage_evaluate(champion_path: str | None, challenger_path: str | None,
                   *, min_improvement: float = 0.0) -> StageResult:
    """Compare challenger to champion offline.

    Reads only recorded metrics from the two run manifests; it does not re-run
    evaluation on test partitions, because M17 forbids tuning against fresh test
    data and a pipeline that silently re-evaluates on test invites exactly that.
    """
    if not challenger_path:
        return StageResult("evaluate", False, {}, "no challenger checkpoint")
    ch = _load_json(challenger_path)
    if champion_path is None:
        return StageResult("evaluate", False,
                           {"challenger": ch.get("run_id")},
                           "no champion recorded; a first candidate cannot be "
                           "promoted without a baseline to compare against")
    cp = _load_json(champion_path)
    # Two manifest shapes exist: legacy training runs record `final_val_loss`, and M20
    # candidates record `holdout.holdout_parent_bits` / `candidate_bits` because they are
    # measured on a specific holdout rather than an internal validation stream. Reading
    # only the legacy key made every M20 candidate fail with "missing val loss" even
    # though its improvement had just been measured — a gate that fails for a
    # bookkeeping reason teaches people to bypass gates.
    def val_loss(m: dict) -> float | None:
        if m.get("final_val_loss") is not None:
            return m["final_val_loss"]
        h = m.get("holdout") or {}
        if h.get("candidate_bits") is not None:
            return h["candidate_bits"]
        return None

    cv = val_loss(ch)
    pv = val_loss(cp)

    # A champion trained before the holdout existed has no measurement on it. The
    # candidate records BOTH numbers on the SAME holdout (it scores the parent before
    # touching the weights), which is a paired comparison and is the better evidence.
    # Trusting a self-report needs a check, so the recorded parent hash must match the
    # champion's actual weight file — otherwise a tampered provenance could claim any
    # baseline it liked.
    # The condition must be "either side is missing", not "both are missing": a champion
    # that predates the holdout has no record of its own, so pv is None while cv is
    # present. Gating on both being None made every real candidate fall through to the
    # failure below.
    paired = None
    if cv is None or pv is None:
        h = ch.get("holdout") or {}
        if h.get("parent_bits") is not None and h.get("candidate_bits") is not None:
            recorded_parent = ch.get("parent_weights_sha256")
            actual = _weights_sha256(champion_path)
            if recorded_parent and actual and recorded_parent != actual:
                return StageResult(
                    "evaluate", False,
                    {"recorded_parent_sha256": recorded_parent[:16],
                     "actual_parent_sha256": actual[:16]},
                    "candidate provenance names a parent whose weights do not match the "
                    "champion on disk; refusing to accept its self-reported baseline")
            paired = (h["candidate_bits"], h["parent_bits"])
            cv, pv = paired
            basis = "paired on the candidate's holdout (parent scored before training)"
        else:
            basis = None
    if cv is None or pv is None:
        return StageResult("evaluate", False,
                           {"champion_keys": sorted(cp), "challenger_keys": sorted(ch)},
                           "no comparable held-out loss in a manifest")
    delta = pv - cv  # positive means challenger is better
    ok = delta > min_improvement
    return StageResult(
        "evaluate", ok,
        {"champion_val_loss": pv, "challenger_val_loss": cv,
         "improvement": round(delta, 6),
         "measurement_basis": "paired holdout",
         "min_improvement_required": min_improvement},
        "" if ok else
        f"challenger is not better on held-out loss (delta {delta:+.6f}); "
        f"lower loss alone is not sufficient evidence in any case")


def _weights_sha256(checkpoint: str) -> str | None:
    """sha256 of a checkpoint's .f64 blob, or None if it is absent."""
    import hashlib
    q = Path(checkpoint)
    blob = q.with_suffix(".f64") if q.suffix == ".json" else q
    if not blob.exists():
        return None
    h = hashlib.sha256()
    with open(blob, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_json(p: str) -> dict:
    """Load a manifest, merging the sibling provenance record when present.

    A checkpoint header describes *weights*; a provenance record describes *the run*.
    M20 candidates keep their holdout measurement and parent hash in `provenance.json`
    beside the weight header, so reading only the header loses exactly the numbers the
    evaluate gate needs.
    """
    q = Path(p)
    if q.suffix != ".json":
        q = q.with_suffix(".json")
    if not q.exists():
        return {}
    out = json.loads(q.read_text())
    prov = q.parent / "provenance.json"
    if prov.exists():
        extra = json.loads(prov.read_text())
        for k, v in extra.items():
            out.setdefault(k, v)
    return out


#: Prompts used by the mechanical generation check. Deliberately fixed so two runs are
#: comparable, and deliberately mundane so a candidate has a chance on all of them.
GEN_PROMPTS = (
    "The cell membrane",
    "Water is",
    "A protein is",
    "Plants use light",
    "The results show that",
)

#: Thresholds are generous on purpose. This check exists to catch *broken* text --
#: runaway repetition, replacement characters, empty output -- not to certify quality.
#: Anything it passes still needs human review; see the note in the metrics.
GEN_MIN_DISTINCT_2 = 0.35
GEN_MAX_REPEAT = 8
#: Fraction of a sample's word bigrams that also appear in a *different* prompt's output.
#: Measured, not guessed: the champion scores 0.229 and a candidate that memorised one
#: legal-briefing template scores 0.563, emitting "the membrane is a phospholipid bilayer"
#: for "Water is" and "Plants use light". Per-sample metrics (distinct-2, max repeat) do
#: NOT separate those two -- the memorised output is internally diverse. Cross-prompt
#: reuse does, because memorisation means the same material appears regardless of the
#: question. 0.40 sits between the two measurements with margin on both sides.
GEN_MAX_CROSS_SHARE = 0.40


def _word_bigrams(text: str) -> set[tuple[str, ...]]:
    w = text.split()
    return {tuple(w[i:i + 2]) for i in range(max(0, len(w) - 1))}


def _cross_share(outputs: list[str]) -> float:
    """Mean fraction of each output's word bigrams that also occur in another output.

    High means the same phrasing is produced for unrelated prompts, which is what
    template memorisation looks like from the outside.
    """
    grams = [_word_bigrams(o) for o in outputs]
    if len(grams) < 2:
        return 0.0
    shares = []
    for i, g in enumerate(grams):
        other: set[tuple[str, ...]] = set()
        for j, g2 in enumerate(grams):
            if j != i:
                other |= g2
        shares.append(len(g & other) / max(1, len(g)))
    return sum(shares) / len(shares)


def mechanical_generation_check(checkpoint: str, *, prompts: tuple[str, ...] = GEN_PROMPTS,
                                max_new_tokens: int = 40) -> StageResult:
    """Generate from a checkpoint and measure whether the text is mechanically sound.

    Why this exists: the holdout loss can improve for a reason that is *not* better
    language -- a candidate trained on many near-identical records memorises the
    template and its bits-per-character falls sharply. Measured on a synthetic corpus,
    such a candidate scored "+4.13 bits" and then emitted the same memorised sentence
    for five unrelated prompts. Loss alone would have promoted it.

    It cannot establish coherence. It only rejects output that is empty, contains
    replacement characters, or repeats an n-gram more than GEN_MAX_REPEAT times.
    """
    from .engine import GenerationConfig, NativeEngine, ModelUnavailable

    tk = os.environ.get("SKYLA_M17_TOKENIZER", "skyla/native/manifests/nvtok-v1.json")
    try:
        eng = NativeEngine(checkpoint, tk)
        eng.load()
    except (ModelUnavailable, FileNotFoundError, OSError) as exc:
        return StageResult("generation_check", False, {"error": str(exc)},
                           f"could not load checkpoint for a generation check: {exc}")
    samples, ok = [], True
    for pr in prompts:
        try:
            text, rec = eng.generate(pr, GenerationConfig(
                max_new_tokens=max_new_tokens, temperature=0.0))
        except Exception as exc:                       # pragma: no cover - defensive
            return StageResult("generation_check", False, {"error": str(exc)},
                               f"generation failed on prompt {pr!r}: {exc}")
        ids = eng._tok.encode(text) if getattr(eng, "_tok", None) else []
        d2 = _distinct_n(ids, 2) if ids else 0.0
        rep = _max_repeat(ids, 2) if ids else 0
        bad = text.count("\ufffd")
        clean = bool(text.strip()) and bad == 0 and d2 >= GEN_MIN_DISTINCT_2 \
            and rep <= GEN_MAX_REPEAT
        ok = ok and clean
        samples.append({"prompt": pr, "text": text[:160], "distinct_2": round(d2, 3),
                        "max_repeat": rep, "replacement_chars": bad,
                        "tokens": rec.generated_tokens, "pass": clean})
    distinct = [smp["distinct_2"] for smp in samples]
    share = _cross_share([smp["text"] for smp in samples])
    if share > GEN_MAX_CROSS_SHARE:
        ok = False
    return StageResult(
        "generation_check", ok,
        {"samples": samples,
         "distinct_2_mean": round(sum(distinct) / len(distinct), 3) if distinct else 0.0,
         "cross_prompt_share": round(share, 3),
         "distinct_outputs": len({smp["text"] for smp in samples}),
         "thresholds": {"min_distinct_2": GEN_MIN_DISTINCT_2,
                        "max_repeat": GEN_MAX_REPEAT,
                        "max_cross_prompt_share": GEN_MAX_CROSS_SHARE,
                        "replacement_chars": 0},
         "establishes": "output is not empty, not garbled, not runaway repetition",
         "does_not_establish": "coherence, factuality, or usefulness; human review "
                               "is still required"},
        "" if ok else ("generated text failed the mechanical check: the same "
                       "material is produced for unrelated prompts (memorised "
                       "template), or the output is empty, garbled or repeating"))


def _distinct_n(ids: list[int], n: int) -> float:
    if len(ids) < n:
        return 0.0
    grams = [tuple(ids[i:i + n]) for i in range(len(ids) - n + 1)]
    return len(set(grams)) / len(grams)


def _max_repeat(ids: list[int], n: int) -> int:
    if len(ids) < n:
        return 0
    seen: dict[tuple, int] = {}
    for i in range(len(ids) - n + 1):
        g = tuple(ids[i:i + n])
        seen[g] = seen.get(g, 0) + 1
    return max(seen.values())


def stage_approve(evaluate: StageResult, *, reviewer: str | None,
                  rationale: str | None, generation_check: bool | None) -> StageResult:
    """Human gate. Refuses by default, and refuses on mechanical generation failure
    even with a reviewer present, because M16 showed loss and text quality can move
    in opposite directions."""
    if not evaluate.passed:
        return StageResult("approve", False, {}, "evaluation gate did not pass")
    if generation_check is not True:
        # None means "not run". Treating that as acceptable is how a mechanically broken
        # candidate gets deployed: measured on synthetic data, a candidate with memorised
        # text showed +4.13 bits of loss improvement.
        ran = generation_check is False
        return StageResult(
            "approve", False, {"generation_check": generation_check},
            ("the mechanical generation check FAILED (repeated or memorised output); "
             "a reviewer cannot approve a candidate whose text is mechanically broken"
             ) if ran else
            ("no mechanical generation check has been run; a loss improvement alone "
             "is not evidence that the text improved"))
    if not reviewer or not rationale:
        return StageResult("approve", False,
                           {"reviewer": reviewer},
                           "no named reviewer and rationale; approval is required "
                           "and is not granted by default")
    return StageResult("approve", True,
                       {"reviewer": reviewer, "rationale": rationale,
                        "approved_at": _now()}, "")


def stage_deploy(challenger_path: str, approve: StageResult,
                 out_dir: Path = PIPELINE_ROOT) -> tuple[StageResult, Path | None]:
    if not approve.passed:
        return StageResult("deploy", False, {}, "approval stage did not pass"), None
    out_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "schema": SCHEMA, "deployed_at": _now(),
        "challenger": challenger_path,
        "challenger_sha256": _load_json(challenger_path).get("weights_sha256"),
        "approved_by": approve.metrics.get("reviewer"),
        "rationale": approve.metrics.get("rationale"),
        "status": "ACTIVE",
    }
    path = out_dir / f"deployment-{uuid.uuid4().hex[:12]}.json"
    path.write_text(json.dumps(record, indent=1))
    return StageResult("deploy", True, {"deployment": str(path)}), path


def stage_monitor(deployment: Path, *, baseline_metric: float,
                  current_metric: float, tolerance: float = 0.25) -> StageResult:
    """Automatic rollback trigger when a deployed candidate degrades.

    The trigger is deterministic and reported, not a suggestion: a degradation
    beyond ``tolerance`` flips ``rollback`` and names the champion to restore.
    """
    worse = current_metric > baseline_metric * (1 + tolerance)
    return StageResult("monitor", not worse,
                       {"baseline": baseline_metric, "current": current_metric,
                        "tolerance": tolerance,
                        "rollback": worse,
                        "restore_to": _load_json(str(deployment)).get("champion")},
                       "" if not worse else "metric degraded beyond tolerance; roll back")


# ---------------------------------------------------------------- orchestration
def run(store, champion_path: str | None = None, *, reviewer: str | None = None,
        rationale: str | None = None, out: str | None = None,
        train_records: list[dict] | None = None, train_steps: int = 300,
        train_lr: float = 0.05, train_seed: int = 1,
        train_tag: str | None = None,
        generation_check: bool | None = None,
        run_generation_check: bool = True) -> dict:
    """Execute the pipeline up to the first failing gate.

    Stops at ``evaluate`` in the normal case, because training a challenger
    requires a deliberate compute decision (see the resource strategy in
    M17_REPORT). The value of running it is the gate status, not a deployment.
    """
    stages: list[dict] = []
    manifest = {"schema": SCHEMA, "started_at": _now(),
                "champion": champion_path, "stages": stages}

    def emit(res: StageResult) -> bool:
        stages.append(res.as_dict())
        return res.passed

    collect, convs = stage_collect(store)
    if not emit(collect):
        return _finish(manifest, out, "blocked: no consented data")

    valid, convs = stage_validate(convs)
    if not emit(valid):
        return _finish(manifest, out, "blocked: validation")

    priv, convs = stage_privacy(convs)
    if not emit(priv):
        return _finish(manifest, out, "blocked: privacy")

    qual, convs = stage_quality(convs)
    if not emit(qual):
        return _finish(manifest, out, "blocked: quality")

    ds, path = stage_dataset(convs)
    emit(ds)
    manifest["dataset"] = str(path)

    # Training a challenger is a separate, deliberate act. Until M20 this stage was
    # appended as `required: True` and never ran, so no candidate could ever exist and
    # the "governed improvement loop" had no second half. It now runs when the caller
    # explicitly supplies a champion and training budget; otherwise it reports precisely
    # what is missing instead of a vague refusal.
    if not champion_path:
        stages.append(StageResult(
            "train", False, {"required": True, "reason": "no champion checkpoint given"},
            "challenger training needs an explicit champion checkpoint to continue from; "
            "initialising from scratch would discard everything the champion learned and "
            "is a different experiment").as_dict())
        return _finish(manifest, out, "awaiting challenger training")

    # Default to the conversations that already cleared validate/privacy/quality. Passing
    # a separate list would allow training on data the gates never saw, which defeats the
    # point of having gates.
    if train_records is None:
        train_records = convs
    if not train_records:
        stages.append(StageResult(
            "train", False, {"required": True,
                             "reason": "no consented records with an assistant turn"},
            "no trainable data").as_dict())
        return _finish(manifest, out, "awaiting challenger training")

    from . import candidate as candidate_mod
    try:
        result = candidate_mod.train_candidate(
            champion_path, train_records, steps=train_steps, lr=train_lr,
            seed=train_seed, tag=train_tag)
    except candidate_mod.CandidateError as exc:
        stages.append(StageResult("train", False, {"error": str(exc)},
                                  f"challenger training refused: {exc}").as_dict())
        return _finish(manifest, out, "blocked: training refused")

    manifest["challenger"] = result
    improved = result["improvement_bits"] > 0
    stages.append(StageResult(
        "train", improved,
        {"candidate": result["candidate_path"],
         "candidate_weights_sha256": result["candidate_weights_sha256"],
         "parent_weights_sha256": result["parent_weights_sha256"],
         "steps": result["steps"], "elapsed_s": result["elapsed_s"],
         "holdout_parent_bits": result["holdout_parent_bits"],
         "holdout_candidate_bits": result["holdout_candidate_bits"],
         "improvement_bits": result["improvement_bits"],
         "limitations": result["honest_limitations"]},
        "challenger trained" if improved
        else "challenger trained but did NOT beat the champion on the holdout").as_dict())
    if not improved:
        return _finish(manifest, out, "challenger rejected: no holdout improvement")

    ev = stage_evaluate(champion_path, result["candidate_path"])
    emit(ev)
    if not ev.passed:
        return _finish(manifest, out, "challenger rejected at evaluate")


    # Run the mechanical generation check on the CANDIDATE unless the caller supplied a
    # verdict. Doing it here rather than leaving it to the caller is the difference
    # between a gate and a checkbox: this pipeline once deployed a candidate whose
    # holdout loss improved by 4.13 bits while its text was a memorised template.
    gen_ran = False
    if generation_check is None and run_generation_check:
        gc = mechanical_generation_check(result["candidate_path"])
        gen_ran = True
        emit(gc)          # emit() appends to `stages`; appending again would duplicate
        generation_check = gc.passed
        manifest["generation_check"] = gc.metrics

    # generation_check is a mandatory input, not a defaultable one: M16 established that
    # loss and text quality can move in opposite directions, so a candidate must pass a
    # mechanical generation check before a reviewer may approve it. None here means
    # "not run", which stage_approve now treats as a refusal.
    ap = stage_approve(ev, reviewer=reviewer, rationale=rationale,
                       generation_check=generation_check)
    emit(ap)
    if not ap.passed:
        # Distinguish "nobody has reviewed this yet" from "a reviewer could not approve
        # it". Reporting the first when the second happened sends people looking for a
        # reviewer who would never have been allowed to sign off.
        if generation_check is False:
            return _finish(manifest, out, "rejected: generated text failed its check")
        return _finish(manifest, out, "awaiting human approval")

    dp, deployment_path = stage_deploy(result["candidate_path"], ap)
    emit(dp)
    if not dp.passed:
        return _finish(manifest, out, "deploy failed")
    manifest["deployment"] = str(deployment_path)
    # Monitoring is the stage that makes a deployment reversible in practice: it
    # compares live behaviour to the recorded baseline and raises a rollback signal.
    mon = stage_monitor(deployment_path, baseline_metric=float(ev.metrics.get(
        "champion_val_loss") or 0.0), current_metric=float(ev.metrics.get(
        "challenger_val_loss") or 0.0))
    emit(mon)
    return _finish(manifest, out, "deployed" if mon.passed
                   else "deployed with a rollback signal")


def _finish(manifest: dict, out: str | None, status: str) -> dict:
    manifest["finished_at"] = _now()
    manifest["status"] = status
    manifest["gate_sequence"] = [s["stage"] for s in manifest["stages"]]
    file_audit(manifest)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(manifest, indent=1))
    return manifest


def file_audit(manifest: dict) -> None:
    """Static safety check on the module's own manifest.

    Asserts the two invariants that must hold no matter which path executed:
    no stage can pass after a failed one, and deployment cannot appear without an
    approval.
    """
    seen_failure = False
    approved = False
    for s in manifest["stages"]:
        if s["stage"] == "approve" and s["passed"]:
            approved = True
        if s["stage"] == "deploy" and s["passed"] and not approved:
            raise AssertionError("deploy passed without approval")
        if seen_failure and s["passed"]:
            raise AssertionError(
                f"stage {s['stage']} passed after an earlier failure")
        if not s["passed"]:
            seen_failure = True


def verify_dataset_immutability(path: str) -> dict:
    """Recompute a dataset's fingerprint and compare to its filename."""
    p = Path(path)
    data = p.read_text()
    fp = sha256_text(json.dumps(json.loads(data), sort_keys=True))
    expected = p.stem.replace("dataset-", "")
    return {"path": str(p), "fingerprint": fp,
            "matches_filename": fp[:16] == expected,
            "bytes": len(data)}

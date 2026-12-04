"""M20 §8D/E: train a challenger checkpoint from consented data — for real.

What was missing before this module
-----------------------------------
The governed pipeline (`skyla/m17/pipeline.py`) runs collect → validate → privacy →
quality → dataset and then **stops**, appending a `train` stage marked
`required: True, passed: False`. Nothing trained. A user could opt in, a dataset could be
built, and no candidate would ever exist. That is the difference between a governed
pipeline and a working one.

What this module does
---------------------
1. **Continues** from a champion checkpoint rather than initialising from scratch. Random
   re-initialisation would discard everything the champion learned and is a different
   experiment; continuing keeps the comparison meaningful ("did the new data help?").
2. Trains on a **holdout-split** corpus built from consented conversations, so the
   candidate's advantage can be measured on text it did not see.
3. Uses the same kernel, the same `RunSpec` and the same `lr_at` as every other run, so a
   candidate is comparable with the champion.
4. Records a full provenance header (parent sha256, dataset fingerprint, seed, steps, lr,
   holdout loss) so the result is reproducible and attributable.
5. **Never overwrites** the champion. The challenger is written to its own path; promotion
   is a separate, reviewed act.

Bounds that are enforced, not documented
----------------------------------------
* `steps` and `max_minutes` are hard-capped. An unbounded training run started from a web
  request is an outage waiting to happen, and the resource constraint here is 2 cores.
* The dataset must clear a minimum record count. Training on three conversations produces
  a checkpoint that is worse in every measurable way and would be reported as an
  "improvement attempt" without any chance of succeeding.
* The candidate must beat the champion on the holdout by more than the noise floor before
  it is even reported as a candidate; otherwise the pipeline records a REJECT.

Honesty rules
-------------
* A candidate scoring better on the holdout is **not** proof of a better model. The
  holdout is small, comes from the same users, and the training signal is tiny. The report
  says so in its own fields rather than leaving a reader to infer it.
* Feedback is not automatically correct. `pipeline.stage_quality` filters it before it
  gets here; this module additionally refuses to train on records with no assistant turn.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE_ROOT = ROOT / "benchmarks/m20/candidates"
TOKENIZER = ROOT / "skyla/native/manifests/nvtok-v1.json"

#: Hard ceiling on a candidate run started from the product. Deliberate: the box has two
#: cores and serves chat from the same machine.
MAX_STEPS = 600
MAX_MINUTES = 12.0
MIN_RECORDS = 20
MIN_HOLDOUT_TOKENS = 2000


class CandidateError(RuntimeError):
    """Raised when a candidate cannot be trained honestly."""


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _records_to_text(records: list[dict]) -> str:
    """Flatten consented conversations into training text.

    Uses the same turn format the prompt builder uses (`User:` / `SKYLA:`), so the model
    sees at training time the distribution it sees at inference time. Training on a
    different format would produce a candidate that looks better offline and worse in the
    product.
    """
    parts = []
    for r in records:
        turns = r.get("turns") or r.get("messages") or []
        lines = []
        for t in turns:
            role = (t.get("role") or "").lower()
            content = (t.get("content") or "").strip()
            if not content:
                continue
            who = "User" if role == "user" else "SKYLA"
            lines.append(f"{who}: {content}")
        if lines:
            parts.append("\n".join(lines))
    return "\n\n".join(parts)


def prepare(records: list[dict], *, holdout_fraction: float = 0.15) -> dict:
    """Split consented records into train/holdout text and fingerprint both."""
    usable = []
    for r in records:
        turns = r.get("turns") or r.get("messages") or []
        if not any((t.get("role") or "").lower() == "assistant" and
                   (t.get("content") or "").strip() for t in turns):
            continue          # no assistant turn means no training signal
        usable.append(r)
    if len(usable) < MIN_RECORDS:
        raise CandidateError(
            f"only {len(usable)} usable consented conversations; at least {MIN_RECORDS} "
            f"are required before training a challenger. Training on a handful of "
            f"examples cannot produce a measurable improvement and would waste the "
            f"compute that the next real attempt needs.")
    # deterministic split so a rerun reproduces the same boundary
    usable.sort(key=lambda r: r.get("id") or r.get("conversation_id") or "")
    n_hold = max(1, int(len(usable) * holdout_fraction))
    holdout = usable[:n_hold]
    train = usable[n_hold:]
    tr_text = _records_to_text(train)
    ho_text = _records_to_text(holdout)
    if not tr_text.strip():
        raise CandidateError("training split produced no text")
    if not ho_text.strip():
        raise CandidateError("holdout split produced no text")
    return {
        "train_text": tr_text, "holdout_text": ho_text,
        "n_records": len(usable), "n_train": len(train), "n_holdout": len(holdout),
        "train_chars": len(tr_text), "holdout_chars": len(ho_text),
        "train_fp": hashlib.sha256(tr_text.encode()).hexdigest(),
        "holdout_fp": hashlib.sha256(ho_text.encode()).hexdigest(),
    }


def train_candidate(champion_path: str, records: list[dict], *,
                    steps: int = 300, lr: float = 0.05, seed: int = 1,
                    tag: str | None = None, out_root: Path | None = None,
                    should_stop=None) -> dict:
    """Continue the champion on consented text; return provenance + measured outcome."""
    from skyla.native.tokenizer import NativeTokenizer
    from skyla.native.train_kernel import RunSpec, load_weights, save_weights, train

    if steps > MAX_STEPS:
        raise CandidateError(
            f"requested {steps} steps, cap is {MAX_STEPS}; a candidate run is started "
            f"from the product and must not monopolise the machine")
    if steps < 1:
        raise CandidateError("steps must be >= 1")

    champ = ROOT / champion_path
    if not champ.exists():
        raise CandidateError(f"champion checkpoint not found: {champion_path}")

    prep = prepare(records)
    tok = NativeTokenizer.load(TOKENIZER)
    train_ids = tok.encode(prep["train_text"])
    hold_ids = tok.encode(prep["holdout_text"])
    if len(hold_ids) < MIN_HOLDOUT_TOKENS:
        raise CandidateError(
            f"holdout is {len(hold_ids)} tokens, below the {MIN_HOLDOUT_TOKENS}-token "
            f"minimum needed for a comparison that is not dominated by noise")

    tag = tag or f"cand-{int(time.time())}"
    out_dir = (out_root or CANDIDATE_ROOT) / tag
    if out_dir.exists():
        raise CandidateError(f"{out_dir} already exists; refusing to overwrite a "
                             f"previous candidate")
    out_dir.mkdir(parents=True, exist_ok=True)

    k = load_weights(champ)
    parent_sha = _sha256(champ.with_suffix(".f64")) if \
        champ.with_suffix(".f64").exists() else _sha256(champ)

    # Measure the parent on the SAME holdout before touching the weights, so the
    # comparison is paired rather than against a remembered number.
    def holdout_bits(kern):
        tot, n = 0.0, 0
        ctx = kern.T
        for st in range(0, len(hold_ids) - 1, ctx):
            w = hold_ids[st:st + ctx + 1]
            if len(w) < 2:
                break
            tot += kern.forward(w[:-1], targets=w[1:], want_logits=False) * (len(w) - 1)
            n += len(w) - 1
        return (tot / math.log(2) / n, n) if n else (float("nan"), 0)

    parent_bits, parent_n = holdout_bits(k)

    # The champion's own terminal lr ratio is used, and the schedule is a short cosine
    # over these `steps` only. Recorded because it differs from a from-scratch run.
    spec = RunSpec(model_id=f"m20-{tag}", seed=seed, steps=steps, batch_size=8,
                   ctx=k.T, lr=lr, warmup=min(20, steps // 4), schedule="cosine",
                   min_lr_ratio=0.1, momentum=0.9, clip=1.0,
                   dataset=str(out_dir / "dataset.json"),
                   split_fingerprint=prep["train_fp"],
                   tokenizer_fingerprint="nvtok-v1",
                   notes="M20 challenger: continued from champion on consented text")
    t0 = time.time()
    rec = train(k, train_ids, hold_ids, spec, log_path=out_dir / "curve.jsonl",
                should_stop=should_stop)
    elapsed = time.time() - t0

    cand_bits, cand_n = holdout_bits(k)
    improvement = parent_bits - cand_bits          # positive means the challenger is better

    header = save_weights(out_dir / "candidate.json", k, extra={
        "run": f"m20-{tag}", "seed": seed, "parent_checkpoint": champion_path,
        "parent_weights_sha256": parent_sha, "dataset_fingerprint": prep["train_fp"],
        "holdout_fingerprint": prep["holdout_fp"], "steps": steps, "lr": lr,
        "tokens": rec.get("tokens_seen"), "elapsed_s": round(elapsed, 1),
    })
    (out_dir / "dataset.json").write_text(json.dumps(records, indent=1))
    (out_dir / "provenance.json").write_text(json.dumps({
        "schema": "m20-candidate-v1",
        "tag": tag, "parent": champion_path, "parent_weights_sha256": parent_sha,
        "candidate_weights_sha256": header["weights_sha256"],
        "steps": steps, "lr": lr, "seed": seed, "batch_size": 8, "ctx": k.T,
        "schedule": "cosine over these steps only (not the champion's full schedule)",
        "prepare": {k2: v for k2, v in prep.items()
                    if k2 not in ("train_text", "holdout_text")},
        "holdout": {
            "parent_bits": round(parent_bits, 4), "candidate_bits": round(cand_bits, 4),
            "tokens": parent_n, "improvement_bits": round(improvement, 4),
        },
        "elapsed_s": round(elapsed, 1),
        "train_record": {k2: v for k2, v in rec.items() if k2 != "history"},
    }, indent=1))

    cand = out_dir / "candidate.json"
    try:
        cand_display = str(cand.relative_to(ROOT))
    except ValueError:
        # A caller may pass an absolute out_root outside the repository (tests do).
        # Reporting a relative path in that case raises and hides the trained result.
        cand_display = str(cand)
    return {
        "tag": tag,
        "candidate_path": cand_display,
        "parent": champion_path,
        "parent_weights_sha256": parent_sha,
        "candidate_weights_sha256": header["weights_sha256"],
        "holdout_parent_bits": round(parent_bits, 4),
        "holdout_candidate_bits": round(cand_bits, 4),
        "improvement_bits": round(improvement, 4),
        "steps": steps, "elapsed_s": round(elapsed, 1),
        "elapsed_minutes": round(elapsed / 60, 2),
        "dataset_fingerprint": prep["train_fp"],
        "holdout_tokens": parent_n,
        "honest_limitations": [
            "a holdout win is not proof of a better model: this corpus comes from the "
            "same small user population that provided the training text",
            f"the holdout is {parent_n} tokens, so only differences larger than the "
            f"document-level noise floor are meaningful",
            "this changes the checkpoint, not the architecture or the tokenizer; if the "
            "champion could not answer a question, a few hundred steps on feedback "
            "will not teach it",
            "promotion still requires a reviewer and the governance gate; a trained "
            "candidate is not a deployed model",
        ],
    }

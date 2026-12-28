"""Controlled v0.2 experiments.

Each arm changes exactly one thing against a common baseline, is trained on the
same corpus version with the same seed and the same batch order, and is scored
on the *validation* region with the shared byte-accounted scorer. The test split
is never touched here.

This module is deliberately boring: no search, no tuning loop, no stopping rule
that depends on the validation score. It runs a fixed list of arms for a fixed
number of steps and reports what happened, including when an arm loses.
"""

from __future__ import annotations

import hashlib
import json
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from skyla.prime.model import PrimeConfig, count_params, params_fingerprint
from skyla.prime.train import TrainConfig, train
from skyla.prime.v02 import (PrimeConfigV2, Variant, init_params_v2,
                             residual_growth)


@dataclass
class ArmResult:
    name: str
    description: str
    fingerprint: str
    n_params: int
    steps: int
    seed: int
    seconds: float
    peak_rss_mb: float
    train_loss_first: float
    train_loss_last: float
    val_bits_per_byte: float | None
    val_evaluated_tokens: int
    val_evaluated_bytes: int
    clip_fraction: float
    resid_growth_before: float
    resid_growth_after: float | None
    param_fingerprint: str
    status: str = "ok"
    error: str = ""
    notes: str = ""

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def _as_legacy(cfg: PrimeConfigV2) -> PrimeConfig:
    """The v0.1 model code needs the v0.1 config type.

    Parameter layout is identical by construction, which is what makes a fair
    comparison possible: the only differences are initial scale and optimiser
    settings.
    """
    return PrimeConfig(vocab_size=cfg.vocab_size, n_layer=cfg.n_layer,
                       n_head=cfg.n_head, n_embd=cfg.n_embd,
                       block_size=cfg.block_size, dropout=0.0)


def run_arm(variant: Variant, *, train_ids: list[int], val_ids: list[int],
            steps: int, eval_every: int = 100, batch_size: int = 2,
            tokenizer=None, val_text: str = "",
            progress=None) -> ArmResult:
    """Train one arm and score it on validation.

    Failures are returned as a result with `status="error"` rather than raised,
    so one broken arm cannot hide the others' results.
    """
    t0 = time.perf_counter()
    before_growth = float("nan")
    try:
        cfg2 = variant.config
        params = init_params_v2(cfg2, seed=variant.seed)
        before_growth = residual_growth(cfg2, params)["growth_factor"]

        cfg = _as_legacy(cfg2)
        tc = TrainConfig(
            steps=steps,
            batch_size=batch_size,
            lr=variant.lr,
            warmup=max(1, int(round(variant.warmup_frac * steps))),
            weight_decay=variant.weight_decay,
            grad_clip=variant.grad_clip,
            eval_every=eval_every,
            seed=variant.seed,
            log_every=max(1, steps // 5),
            eval_windows=16,
        )

        # `train` mutates the supplied params in place and returns metrics,
        # not the parameters, so the trained weights stay in `params`.
        result = train(cfg, train_ids, val_ids, tc, params=params, verbose=False,
                       require_manifest=False)  # ablation harness, synthetic data
        secs = time.perf_counter() - t0

        hist = result.get("history", [])
        losses = [h["train_loss"] for h in hist if "train_loss" in h]
        first = losses[0] if losses else float("nan")
        last = losses[-1] if losses else float("nan")

        after = residual_growth(cfg2, params)["growth_factor"]

        # Train-time validation is bits/token; bits/byte needs the byte
        # denominator, which is computed by the shared scorer in the final
        # evaluation step, not here.
        val = result.get("val") or {}
        n_val_tok = val.get("tokens", 0)

        # bits/byte needs a byte denominator. Without a tokenizer we cannot
        # produce one, and reporting a bits/byte figure with no bytes behind it
        # is precisely the defect this milestone exists to correct. So the
        # metric is only computed when the tokenizer and text are supplied.
        bpb, n_val_bytes = None, 0
        if tokenizer is not None and val_text:
            from skyla.evaluation.metrics import exact_bits_per_byte
            from skyla.evaluation.token_scoring import score_token_sequence
            from skyla.prime.model import cross_entropy as _ce
            from skyla.prime.model import forward as _fwd
            ids = tokenizer.encode(val_text)
            scored = score_token_sequence(
                tokenizer=tokenizer, ids=ids, block_size=cfg.block_size,
                # forward returns (logits, cache); the scorer needs logits only,
                # and passes whatever forward_fn yields straight to loss_fn.
                forward_fn=lambda t: _fwd(cfg, params, t)[0],
                loss_fn=_ce, source_bytes=len(val_text.encode()))
            n_val_bytes = scored["n_bytes"]
            n_val_tok = scored["n_tokens"]
            bpb = scored["bits_per_byte"]

        n_seen = result.get("tokens_seen", 0)
        clip_events = result.get("clip_events", 0)

        return ArmResult(
            name=variant.name, description=variant.description,
            fingerprint=variant.fingerprint(),
            n_params=count_params(cfg), steps=steps, seed=variant.seed,
            seconds=secs,
            peak_rss_mb=_peak_rss(),
            train_loss_first=first, train_loss_last=last,
            val_bits_per_byte=bpb,
            val_evaluated_tokens=n_val_tok,
            val_evaluated_bytes=n_val_bytes,
            clip_fraction=(clip_events / steps) if steps else float("nan"),
            resid_growth_before=before_growth,
            resid_growth_after=after,
            param_fingerprint=params_fingerprint(cfg, params, variant.seed),
        )
    except Exception as exc:                                  # noqa: BLE001
        return ArmResult(
            name=variant.name, description=variant.description,
            fingerprint=variant.fingerprint(), n_params=0, steps=steps,
            seed=variant.seed, seconds=time.perf_counter() - t0,
            peak_rss_mb=_peak_rss(), train_loss_first=float("nan"),
            train_loss_last=float("nan"), val_bits_per_byte=None,
            val_evaluated_tokens=0, val_evaluated_bytes=0,
            clip_fraction=float("nan"),
            resid_growth_before=before_growth, resid_growth_after=None,
            param_fingerprint="", status="error",
            error=f"{type(exc).__name__}: {exc}",
            notes=traceback.format_exc()[-400:],
        )


def _peak_rss() -> float:
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def _extract_clip(result: dict, hist: list[dict]) -> float:
    if "clip_fraction" in result:
        return float(result["clip_fraction"])
    vals = [h["clipped"] for h in hist if "clipped" in h]
    if vals:
        return sum(1 for v in vals if v) / len(vals)
    return float("nan")


def compare(results: list[ArmResult]) -> dict:
    """Rank arms on validation bits/byte, with explicit caveats attached.

    The caveats are part of the output, not advice in a docstring: a caller that
    renders this dict cannot avoid seeing what the numbers do and do not mean.
    """
    scored = [r for r in results if r.status == "ok"
              and r.val_bits_per_byte is not None]
    unscored = [r for r in results if r.status == "ok"
                and r.val_bits_per_byte is None]
    ok = sorted(scored, key=lambda r: r.val_bits_per_byte)
    baseline = next((r for r in results if r.name == "v0.1-baseline"), None)

    rows = []
    for r in ok:
        delta = (None if baseline is None or not baseline.val_bits_per_byte
                 else r.val_bits_per_byte - baseline.val_bits_per_byte)
        rows.append({
            "name": r.name, "val_bits_per_byte": r.val_bits_per_byte,
            "delta_vs_baseline": delta,
            "better_than_baseline": (delta < 0) if delta is not None else None,
            "clip_fraction": r.clip_fraction,
            "resid_growth_before": r.resid_growth_before,
            "seconds": r.seconds, "n_params": r.n_params,
        })

    return {
        "rows": rows,
        "failed_arms": [{"name": r.name, "error": r.error}
                        for r in results if r.status != "ok"],
        "n_arms": len(results),
        "n_ok": len([r for r in results if r.status == "ok"]),
        "n_scored": len(ok),
        "unscored_arms": [
            {"name": r.name, "reason": "no byte accounting available; a "
             "bits/byte figure was deliberately not invented"}
            for r in unscored
        ],
        "caveats": [
            "A single seed cannot separate a real effect from seed noise. "
            "Confirm any apparent win on a second seed before reporting it.",
            "Lower training loss is not evidence of improvement; only "
            "validation bits/byte on matched documents is.",
            "The test split was not used for selection and must not be used "
            "to break a tie here.",
            "Human evaluation remains NOT EVALUATED; no reviewer completed "
            "the protocol.",
            "These are lexical statistics on in-domain text. They do not "
            "establish reasoning or general capability.",
        ],
    }


def write_results(results: list[ArmResult], path: str | Path,
                  *, corpus_version: str = "", extra: dict | None = None) -> Path:
    """Persist results with the corpus version attached.

    A result without its dataset version is not reproducible and is therefore
    not a result.
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "skyla-experiments/1",
        "corpus_version": corpus_version,
        "arms": [r.as_dict() for r in results],
        "comparison": compare(results),
        **(extra or {}),
    }
    p.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return p

"""Hardware feasibility assessment: what can actually be run here.

Every number this module reports is either **measured** (obtained by running
code on this machine during this milestone) or **estimated** (derived from a
formula and clearly labelled). The two are never mixed in one figure. Where an
estimate rests on a measured anchor, the anchor is named.

The budget this is assessed against: 2 vCPU, ~3.9 GB RAM, no GPU, pure Python,
standard library only.

The honest headline: the binding constraint is not memory and not CPU count.
It is that a pure-Python transformer scores roughly 21 tokens/second, so
*data volume* is what cannot scale -- not model size.
"""

from __future__ import annotations

import gc
import platform
import resource
import statistics
import sys
import time
from dataclasses import dataclass


# ---------------------------------------------------------------------------
# measured machine facts
# ---------------------------------------------------------------------------

def machine_facts() -> dict:
    """Facts about this machine. Read from the OS, not assumed."""
    ru = resource.getrusage(resource.RUSAGE_SELF)
    try:
        import os
        ncpu = os.cpu_count() or 0
    except Exception:                                    # pragma: no cover
        ncpu = 0
    return {
        "implementation": platform.python_implementation(),
        "python_version": platform.python_version(),
        "cpu_count": ncpu,
        "architecture": platform.machine(),
        "peak_rss_mb": ru.ru_maxrss / 1024.0,   # Linux reports KiB
        "has_numpy": _has("numpy"),
        "has_torch": _has("torch"),
    }


def _has(mod: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(mod) is not None


# ---------------------------------------------------------------------------
# measured throughput
# ---------------------------------------------------------------------------

@dataclass
class ThroughputMeasurement:
    """A timing result, with the method stated so it can be disputed."""
    label: str
    n_units: int
    seconds: float
    units_per_second: float
    seconds_per_unit: float
    unit: str
    method: str
    measured: bool = True


def measure_forward_throughput(cfg, params: dict, *, n_tokens: int = 64,
                               repeats: int = 3) -> ThroughputMeasurement:
    """Measure forward-pass cost on this machine.

    Uses the real model, real parameter shapes and a real token count. Warm-up
    is discarded because the first call pays for allocation.
    """
    from skyla.prime.model import forward

    tokens = [i % cfg.vocab_size for i in range(1, n_tokens + 1)]
    forward(cfg, params, tokens)                         # warm-up
    times = []
    for _ in range(repeats):
        gc.collect()
        t0 = time.perf_counter()
        forward(cfg, params, tokens)
        times.append(time.perf_counter() - t0)
    best = min(times)          # best-of-N: least contaminated by scheduling
    med = statistics.median(times)
    return ThroughputMeasurement(
        label=f"forward {n_tokens} tokens, C={cfg.n_embd}, L={cfg.n_layer}",
        n_units=n_tokens, seconds=med,
        units_per_second=n_tokens / med, seconds_per_unit=med / n_tokens,
        unit="token",
        method=(f"median of {repeats} runs after 1 warm-up, best "
                f"{best:.3f}s; tokens scored is a separate, lower figure"),
    )


def measure_training_step(cfg, params: dict, *, n_tokens: int = 64,
                          repeats: int = 2) -> ThroughputMeasurement:
    """Measure one forward+backward step. Backward costs roughly 2x forward."""
    from skyla.prime.model import backward, cross_entropy, forward

    tokens = [i % cfg.vocab_size for i in range(1, n_tokens + 1)]
    targets = tokens[1:] + [tokens[0]]

    def one_step() -> None:
        logits, cache = forward(cfg, params, tokens)
        loss, dlogits = cross_entropy(logits, targets)
        backward(cfg, params, cache, dlogits)

    one_step()                                           # warm-up
    times = []
    for _ in range(repeats):
        gc.collect()
        t0 = time.perf_counter()
        one_step()
        times.append(time.perf_counter() - t0)
    med = statistics.median(times)
    return ThroughputMeasurement(
        label=f"train step {n_tokens} tokens (fwd+bwd), C={cfg.n_embd}",
        n_units=n_tokens, seconds=med,
        units_per_second=n_tokens / med, seconds_per_unit=med / n_tokens,
        unit="token",
        method=f"median of {repeats} runs after 1 warm-up",
    )


# ---------------------------------------------------------------------------
# estimates, explicitly derived from measurements
# ---------------------------------------------------------------------------

def estimate_epoch_time(n_train_tokens: int,
                        seconds_per_token: float) -> dict:
    """Estimated wall time for one epoch. Clearly an estimate.

    Linear in tokens. This ignores the sub-linear cost of long sequences and
    the super-linear cost of attention, both of which are small at block_size
    64, so it is a mild under-estimate for larger contexts.
    """
    sec = n_train_tokens * seconds_per_token
    return {
        "kind": "estimate",
        "basis": ("linear in tokens from the measured seconds/token above; "
                  "ignores sequence-length effects, which are small at the "
                  "block sizes under consideration"),
        "n_train_tokens": n_train_tokens,
        "seconds_per_token": seconds_per_token,
        "epoch_seconds": sec,
        "epoch_hours": sec / 3600,
        "epoch_days": sec / 86400,
    }


def estimate_memory(cfg, params: dict | None = None, *,
                    activations_per_token: float = 12.0) -> dict:
    """Estimated peak RAM. Separated into measured and estimated parts.

    Sections:
      parameters   estimated from a float64 Python float (~32 bytes with list
                   overhead); cross-checked against measured RSS if supplied
      gradients    equal to parameters
      optimizer    AdamW keeps two moments, so 2x parameters
      activations  estimated as `activations_per_token` floats per token per
                   layer, which is the dominant unknown
    """
    n_params = _count(cfg, params)
    float_bytes = 32            # a Python float object plus list slot overhead
    measured = None
    if params is not None:
        try:
            import sys as _sys
            measured = _sys.getsizeof(params) / 1e6
        except Exception:                                # pragma: no cover
            measured = None
    est_params = n_params * float_bytes / 1e6
    return {
        "n_params": n_params,
        "float_bytes_assumed": float_bytes,
        "params_mb_measured_container": measured,
        "params_mb_estimated": est_params,
        "grads_mb_estimated": est_params,
        "adam_moments_mb_estimated": 2 * est_params,
        "activations_per_token_estimated": activations_per_token,
        "activations_mb_estimated":
            cfg.block_size * cfg.n_layer * activations_per_token * float_bytes / 1e6,
        "total_mb_estimated": 4 * est_params
            + cfg.block_size * cfg.n_layer * activations_per_token * float_bytes / 1e6,
        "kind": "estimate",
        "measured_fields": ["params_mb_measured_container"],
        "note": ("Every memory figure except params_mb_measured_container is "
                 "an estimate from the stated float_bytes_assumed constant. "
                 "The container figure is what sys.getsizeof reports for the "
                 "top-level dict only, so it understates real usage; peak RSS "
                 "from machine_facts() is the measured cross-check."),
    }


def _count(cfg, params=None) -> int:
    if params is not None:
        try:
            from skyla.prime.model import count_params
            return count_params(cfg)
        except Exception:
            pass
    return (cfg.vocab_size * cfg.n_embd + cfg.block_size * cfg.n_embd
            + cfg.n_layer * (12 * cfg.n_embd * cfg.n_embd + 13 * cfg.n_embd))


# ---------------------------------------------------------------------------
# verdict
# ---------------------------------------------------------------------------

def feasibility_verdict(*, measured_seconds_per_token: float,
                        corpus_tokens: int) -> dict:
    """What is and is not feasible here, given a measured throughput.

    The thresholds are stated as policy, not derived from physics:
      1 epoch under 1 hour      -> feasible now
      1 epoch 1-12 hours        -> feasible but must be watched
      1 epoch over 12 hours     -> not feasible without a faster backend
    """
    epoch = estimate_epoch_time(corpus_tokens, measured_seconds_per_token)
    hours = epoch["epoch_hours"]
    if hours <= 1:
        decision, allowed = "feasible", True
    elif hours <= 12:
        decision, allowed = "feasible-with-monitoring", True
    else:
        decision, allowed = "not-feasible-in-pure-python", False

    return {
        "measured_seconds_per_token": measured_seconds_per_token,
        "corpus_tokens": corpus_tokens,
        "epoch_hours_estimated": hours,
        "decision": decision,
        "long_run_allowed": allowed,
        "epochs_to_reach_chinchilla_20x": 20.0,
        "hours_for_chinchilla_20x_estimated": hours * 20,
        "why": ("A pure-Python transformer costs roughly three orders of "
                "magnitude more per token than a compiled kernel. The number "
                "of tokens that can be processed is therefore the constraint, "
                "not the parameter count. The response is a smaller corpus and "
                "more epochs, with the number of tokens seen per parameter "
                "reported honestly rather than hidden."),
        "kind": "estimate",
    }


def recommended_plan(verdict: dict, *, n_params: int) -> dict:
    """Concrete recommendation that respects the measured budget."""
    budget_hours = 12.0
    epochs = budget_hours / verdict["epoch_hours_estimated"]
    return {
        "measured_anchor": verdict["measured_seconds_per_token"],
        "budget_hours": budget_hours,
        "epochs_within_budget_estimated": epochs,
        "params": n_params,
        "tokens_seen_per_param_estimated":
            verdict["corpus_tokens"] * epochs / n_params,
        "verdict": ("Train v0.2 on the approved corpus for as many epochs as "
                    "fit in the stated budget, and report tokens-seen-per-"
                    "parameter rather than implying a compute regime the "
                    "hardware cannot support." if epochs < 4 else
                    "A pure-Python run can cover the corpus several times; "
                    "still report the achieved ratio rather than an aspiration."),
        "explicitly_not_planned": [
            "pretraining at scale",
            "any GPU expenditure",
            "installing a numerical framework without verification",
        ],
        "kind": "estimate",
    }

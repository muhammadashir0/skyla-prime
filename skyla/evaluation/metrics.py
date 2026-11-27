"""Language-model metrics for PRIME EVAL, with the formulas stated exactly.

The subtle part of this module is normalisation. bits/byte and bits/token are
both reported everywhere in this project, and they are routinely compared
against numbers computed a different way. Every function here therefore states
its formula, and `MetricSet` refuses to be compared with another `MetricSet`
unless the tokenisation and normalisation agree.

Definitions used throughout:

    NLL        total negative log-likelihood, in nats, summed over scored targets
    N_tokens   number of scored next-token targets
    N_bytes    number of raw UTF-8 bytes spanned by the *same* text region

    cross_entropy (nats/token) = NLL / N_tokens
    perplexity                 = exp(cross_entropy)
    bits/token                 = cross_entropy / ln 2
    bits/byte                  = NLL / (N_bytes * ln 2)

The critical identity is that bits/byte is *not* bits/token divided by a
constant. It requires N_bytes measured on exactly the bytes that N_tokens were
derived from. Dividing by the whole document's byte count while summing NLL
over only part of it produces a number that looks plausible and is wrong -- the
single most common error in cross-tokenizer comparison.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, asdict

LN2 = math.log(2.0)

# A generation that decodes with replacement has at least this many U+FFFD
# characters per token's worth of output is treated as broken.
REPLACEMENT_MARKER = "\ufffd"


# ---------------------------------------------------------------------------
# core formulas
# ---------------------------------------------------------------------------

def bits_per_byte(nll_nats: float, n_bytes: int) -> float:
    """NLL in nats divided by the raw byte count that produced it."""
    if n_bytes <= 0:
        raise ValueError("n_bytes must be positive")
    return nll_nats / (n_bytes * LN2)


def bits_per_token(nll_nats: float, n_tokens: int) -> float:
    if n_tokens <= 0:
        raise ValueError("n_tokens must be positive")
    return nll_nats / (n_tokens * LN2)


def mean_cross_entropy(nll_nats: float, n_tokens: int) -> float:
    if n_tokens <= 0:
        raise ValueError("n_tokens must be positive")
    return nll_nats / n_tokens


def perplexity(nll_nats: float, n_tokens: int) -> float:
    """exp(mean cross-entropy), clamped to avoid OverflowError on absurd losses."""
    ce = mean_cross_entropy(nll_nats, n_tokens)
    if ce > 700:
        return float("inf")
    return math.exp(ce)


def compression_ratio(nll_nats: float, n_bytes: int) -> float:
    """Bits per byte expressed as a ratio to 8 bits/byte (no compression).

    Below 1.0 means the model compresses the text; above 1.0 means it is worse
    than storing the raw bytes and predicting nothing. A uniform model over a
    512-token vocabulary on English prose lands well above 1.0, which is a
    useful sanity signal.
    """
    return bits_per_byte(nll_nats, n_bytes) / 8.0


# ---------------------------------------------------------------------------
# the result container
# ---------------------------------------------------------------------------

@dataclass
class MetricSet:
    """Metrics for one model on one dataset, plus the context to interpret them."""
    model: str
    dataset: str = ""
    dataset_fingerprint: str = ""
    model_fingerprint: str = ""
    tokenizer_fingerprint: str = ""
    vocab_size: int = 0
    # The scored region, so a reader can verify the normalisation.
    nll_nats: float = 0.0
    n_tokens: int = 0
    n_bytes: int = 0
    # Efficiency and budget
    n_params: int = 0
    train_seconds: float = 0.0
    train_tokens_seen: int = 0
    inference_tokens_per_second: float = 0.0
    peak_rss_mb: float = 0.0
    model_size_bytes: int = 0
    seed: int | None = None
    notes: list[str] = field(default_factory=list)

    # ---- derived, never stored, so they cannot drift out of sync ----------
    @property
    def cross_entropy(self) -> float:
        return mean_cross_entropy(self.nll_nats, self.n_tokens)

    @property
    def perplexity(self) -> float:
        return perplexity(self.nll_nats, self.n_tokens)

    @property
    def bits_per_token(self) -> float:
        return bits_per_token(self.nll_nats, self.n_tokens)

    @property
    def bits_per_byte(self) -> float:
        return bits_per_byte(self.nll_nats, self.n_bytes)

    @property
    def compression_ratio(self) -> float:
        return compression_ratio(self.nll_nats, self.n_bytes)

    def to_dict(self) -> dict:
        d = asdict(self)
        d.update({
            "cross_entropy_nats_per_token": self.cross_entropy,
            "perplexity": self.perplexity,
            "bits_per_token": self.bits_per_token,
            "bits_per_byte": self.bits_per_byte,
            "compression_ratio": self.compression_ratio,
        })
        return d

    def comparable_to(self, other: "MetricSet") -> tuple[bool, str]:
        """Whether a direct comparison is meaningful, and why not if it isn't.

        Comparing bits/token across vocabularies, or any metric across different
        test sets, is the classic way to produce a table that looks like an
        improvement and is not.
        """
        if self.dataset_fingerprint != other.dataset_fingerprint:
            return False, ("different held-out data: "
                           f"{self.dataset_fingerprint[:12]} vs "
                           f"{other.dataset_fingerprint[:12]}")
        if self.vocab_size != other.vocab_size:
            return False, (f"different vocabularies ({self.vocab_size} vs "
                           f"{other.vocab_size}); compare bits/byte only")
        if self.tokenizer_fingerprint != other.tokenizer_fingerprint:
            return False, "different tokenizers; compare bits/byte only"
        return True, "ok"


# ---------------------------------------------------------------------------
# generalisation and training dynamics
# ---------------------------------------------------------------------------

def generalization_gap(train_nll_per_token: float,
                       heldout_nll_per_token: float) -> dict:
    """Absolute and relative gap between training and held-out loss.

    A positive gap is ordinary. A gap that *widens* while training loss falls is
    overfitting; a gap that stays flat while both fall is healthy learning.
    Reported as a dict so neither number can be quoted alone.
    """
    diff = heldout_nll_per_token - train_nll_per_token
    rel = diff / train_nll_per_token if train_nll_per_token else float("nan")
    return {
        "absolute_nats": diff,
        "relative": rel,
        "interpretation": (
            "held-out worse than train" if diff > 0
            else "held-out better than train"
        ),
    }


def learning_curve_summary(history: list[dict]) -> dict:
    """Summarise a loss curve without hiding its shape.

    Reports first/last/minimum and the fraction of steps that improved, because
    a curve that falls then rises has the same endpoints as a healthy one but is
    a different outcome.
    """
    pts = [(h["step"], h["train_loss"]) for h in history if "train_loss" in h]
    if not pts:
        return {"n_points": 0}
    losses = [p[1] for p in pts]
    improvements = sum(1 for a, b in zip(losses, losses[1:]) if b < a)
    val = [(h["step"], h["val_loss"]) for h in history if "val_loss" in h]
    return {
        "n_points": len(pts),
        "first_loss": losses[0],
        "last_loss": losses[-1],
        "min_loss": min(losses),
        "max_loss": max(losses),
        "improved_fraction": improvements / max(1, len(losses) - 1),
        "ended_below_min_plus_1pct": losses[-1] <= min(losses) * 1.01,
        "val_first": val[0][1] if val else None,
        "val_last": val[-1][1] if val else None,
    }


def training_stability(history: list[dict]) -> dict:
    """Gradient-norm and update statistics that expose instability.

    A high clip rate means the learning rate is beyond what the model can
    absorb; the update is being rescaled on most steps, so the nominal schedule
    is not the effective one.
    """
    norms = [h["grad_norm"] for h in history if "grad_norm" in h]
    if not norms:
        return {"n_steps": 0}
    clipped = sum(1 for h in history if h.get("clipped"))
    mean = sum(norms) / len(norms)
    var = sum((x - mean) ** 2 for x in norms) / len(norms)
    return {
        "n_steps": len(norms),
        "grad_norm_mean": mean,
        "grad_norm_std": math.sqrt(var),
        "grad_norm_max": max(norms),
        "grad_norm_min": min(norms),
        "clipped_steps": clipped,
        "clip_fraction": clipped / len(norms),
        "spike_ratio": max(norms) / mean if mean else float("nan"),
    }


# ---------------------------------------------------------------------------
# generation quality
# ---------------------------------------------------------------------------

def repetition_metrics(token_ids: list[int], n: int = 3) -> dict:
    """Measure repeated n-grams and duplicate adjacent sequences.

    Repetition is the most visible failure of an undertrained model, and it is
    measurable without a human. These are lexical statistics, NOT a measure of
    intelligence, and must not be reported as one.
    """
    if len(token_ids) < n:
        return {"n": n, "ngrams": 0, "distinct": 0, "distinct_ratio": float("nan"),
                "repeated_fraction": 0.0, "max_ngram_count": 0,
                "longest_repeat_run": 0}
    grams = [tuple(token_ids[i:i + n]) for i in range(len(token_ids) - n + 1)]
    counts: dict[tuple, int] = {}
    for g in grams:
        counts[g] = counts.get(g, 0) + 1
    repeated = sum(c - 1 for c in counts.values() if c > 1)

    # Longest run of the same n-gram repeated back to back. Two consecutive
    # identical n-grams already means three occurrences of the underlying
    # n-token pattern once overlaps are counted, so the run is expressed in
    # *repeats* and starts at 0 for a sequence with no adjacent duplicate.
    best = run = 0
    for a, b in zip(grams, grams[1:]):
        if a == b:
            run += 1
            best = max(best, run)
        else:
            run = 0
    return {
        "n": n,
        "ngrams": len(grams),
        "distinct": len(counts),
        "distinct_ratio": len(counts) / len(grams),
        "repeated_fraction": repeated / len(grams),
        "max_ngram_count": max(counts.values()),
        "longest_repeat_run": best,
    }


def diversity_metrics(token_ids: list[int]) -> dict:
    if not token_ids:
        return {"n_tokens": 0, "type_token_ratio": float("nan"), "entropy_bits": float("nan")}
    counts: dict[int, int] = {}
    for t in token_ids:
        counts[t] = counts.get(t, 0) + 1
    total = len(token_ids)
    ent = -sum((c / total) * math.log2(c / total) for c in counts.values())
    return {
        "n_tokens": total,
        "distinct_tokens": len(counts),
        "type_token_ratio": len(counts) / total,
        "entropy_bits": ent,
        "max_token_share": max(counts.values()) / total,
    }


def text_integrity(text: str, n_tokens: int) -> dict:
    """Detect output that is not valid text or not valid UTF-8.

    A model trained on a byte-level vocabulary can emit bytes that never form a
    valid sequence, so "it returned a string" is not evidence the output is
    well-formed.
    """
    replacement = text.count(REPLACEMENT_MARKER)
    try:
        raw = text.encode("utf-8")
        valid_utf8 = True
    except UnicodeEncodeError:
        raw = b""
        valid_utf8 = False
    control = sum(1 for ch in text if ord(ch) < 32 and ch not in "\n\t")
    return {
        "chars": len(text),
        "bytes": len(raw),
        "valid_utf8": valid_utf8,
        "replacement_chars": replacement,
        "replacement_rate": replacement / max(1, len(text)),
        "control_chars": control,
        "control_rate": control / max(1, len(text)),
        "looks_broken": replacement / max(1, len(text)) > 0.02 or not valid_utf8,
    }


def longest_common_substring(a: str, b: str) -> int:
    """Length of the longest shared substring, used for memorisation checks.

    Plain dynamic programming on a rolling row: O(len(a)*len(b)) time, O(len(b))
    space. On the sample sizes used here that is fast enough, and it needs no
    dependency.
    """
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                v = prev[j - 1] + 1
                cur[j] = v
                if v > best:
                    best = v
        prev = cur
    return best


def memorization_metrics(generated: str, training_text: str,
                         min_match: int = 40) -> dict:
    """Check whether generated text is copied from training data.

    A long verbatim overlap with the training corpus is memorisation, not
    generation. This matters more than usual here: the corpus repeats the same
    headings and code idioms hundreds of times, so some overlap is inevitable
    and must be interpreted against a baseline rather than treated as proof.
    """
    lcs = longest_common_substring(generated, training_text)
    return {
        "longest_common_substring_chars": lcs,
        "generated_chars": len(generated),
        "match_fraction_of_output": lcs / max(1, len(generated)),
        "exceeds_threshold": lcs >= min_match,
        "threshold_chars": min_match,
    }


# ---------------------------------------------------------------------------
# resource measurement
# ---------------------------------------------------------------------------

def measure(fn, *args, **kwargs) -> tuple[object, dict]:
    """Run `fn` and return (result, resource report).

    Uses `resource.getrusage` for peak RSS, which is a high-water mark for the
    whole process and therefore monotonic. That makes it useless for attributing
    memory to one call, so the returned figure is labelled as process peak, not
    as the call's own usage.
    """
    import resource

    before = resource.getrusage(resource.RUSAGE_SELF)
    t0 = time.perf_counter()
    result = fn(*args, **kwargs)
    elapsed = time.perf_counter() - t0
    after = resource.getrusage(resource.RUSAGE_SELF)
    return result, {
        "wall_seconds": elapsed,
        "cpu_seconds": (after.ru_utime - before.ru_utime)
                       + (after.ru_stime - before.ru_stime),
        "peak_rss_mb": after.ru_maxrss / 1024.0,  # ru_maxrss is KiB on Linux
        "peak_rss_is_process_wide": True,
    }


# ---------------------------------------------------------------------------
# exact byte accounting (shared by PRIME EVAL and the prime training CLI)
# ---------------------------------------------------------------------------
#
# This section exists because of a real defect. `cmd_eval` in skyla/prime/cli.py
# computed the bits/byte denominator as `len(text[split:].encode())` where
# `split` is a *token* index used as a *character* offset. On the v0.1 corpus
# that returned 990,264 bytes for a region whose scored tokens cover 198,426,
# inflating the denominator by 4.99x and understating bits/byte by the same
# factor.
#
# The rules enforced here:
#   * bytes are summed over tokens, never over characters or slices of the text
#   * each scored position contributes exactly once, so overlapping windows
#     cannot double-count the token shared between neighbours
#   * multibyte characters are handled by summing per-token byte lengths, which
#     is exact for a byte-level tokenizer and correct for a character split
#     across two tokens
#   * numerator and denominator are validated together, so a mismatch raises
#     instead of producing a plausible wrong number

class ByteAccounting:
    """Accumulate the UTF-8 bytes covered by scored token positions, once each.

    Usage:
        acc = ByteAccounting(tokenizer)
        for start, window in plan:
            ... score window ...
            acc.add_scored(start + 1, end)      # target positions
        acc.n_bytes

    `add_scored` records positions rather than summing a substring, which is
    what makes overlapping windows safe.
    """

    __slots__ = ("tokenizer", "_positions", "_n_tokens", "_nll_nats")

    def __init__(self, tokenizer):
        self.tokenizer = tokenizer
        self._positions: set[int] = set()
        self._n_tokens = 0
        self._nll_nats = 0.0

    def add_scored(self, start: int, end: int) -> None:
        """Record target positions [start, end) as scored, and count them."""
        if end < start:
            raise ValueError(f"invalid scored range [{start}, {end})")
        self._positions.update(range(start, end))
        self._n_tokens += end - start

    def add_nll(self, nll_nats: float) -> None:
        if not math.isfinite(nll_nats) or nll_nats < 0:
            raise ValueError(f"nonsensical NLL contribution: {nll_nats!r}")
        self._nll_nats += nll_nats

    def add_likelihood(self, ids: list[int], start: int, end: int,
                       nll_nats: float) -> None:
        """Convenience: record a scored range and its NLL together."""
        self.validate_positions(len(ids))
        self.add_scored(start, end)
        self.add_nll(nll_nats)

    def validate_positions(self, n_ids: int) -> None:
        """Raise if any recorded position falls outside the token sequence."""
        bad = [p for p in self._positions if p < 0 or p >= n_ids]
        if bad:
            raise ValueError(
                f"scored positions outside the token sequence of length "
                f"{n_ids}: min={min(bad)} max={max(bad)}"
            )

    def bytes_for(self, ids: list[int]) -> int:
        """Byte length of exactly the scored tokens, each counted once.

        Uses the tokenizer's byte table directly. Decoding a slice and
        re-encoding it would be equivalent for well-formed UTF-8 but costs far
        more, and summing per-token lengths is what makes a character split
        across two tokens correct: its bytes are split across two entries and
        still total the right amount.
        """
        self.validate_positions(len(ids))
        table = getattr(self.tokenizer, "_table", None)
        if table is None:
            raise TypeError("tokenizer exposes no byte table; cannot account bytes")
        return sum(len(table[ids[p]]) for p in self._positions)

    @property
    def n_tokens(self) -> int:
        return self._n_tokens

    @property
    def n_positions(self) -> int:
        return len(self._positions)

    @property
    def nll_nats(self) -> float:
        return self._nll_nats

    def finish(self, ids: list[int]) -> dict:
        """Resolve totals. Returns exactly the four numbers a metric needs.

        Validation order matters for diagnostics: overlap is checked before
        bounds, because an overlapping plan usually also runs off the end and
        the overlap is the more useful message.
        """
        if self._n_tokens == 0:
            raise ValueError("no scored tokens; refusing to compute a metric")
        if self._n_tokens != len(self._positions):
            raise ValueError(
                f"overlapping scoring: {self._n_tokens} window positions but "
                f"{len(self._positions)} distinct; the NLL sum would be "
                f"weighted differently from the byte denominator"
            )
        self.validate_positions(len(ids))
        n_bytes = self.bytes_for(ids)
        if n_bytes <= 0:
            raise ValueError("zero scored bytes; refusing to compute a metric")
        return {"nll_nats": self._nll_nats, "n_tokens": self._n_tokens,
                "n_bytes": n_bytes}


def assert_consistent(nll_nats: float, n_tokens: int, n_bytes: int, *,
                      max_bytes: int | None = None) -> None:
    """Reject numerator/denominator combinations that cannot both be right.

    Called before any bits/byte is reported. `max_bytes` is the UTF-8 length of
    the whole text region the tokens came from: the scored bytes can never
    exceed it, and that single bound is what would have caught the 4.99x error
    immediately, since it produced 990,264 scored bytes from a region of
    198,426.
    """
    if not math.isfinite(nll_nats):
        raise ValueError(f"NLL is not finite: {nll_nats!r}")
    if nll_nats < 0:
        raise ValueError(f"NLL cannot be negative: {nll_nats!r}")
    if n_tokens <= 0:
        raise ValueError(f"n_tokens must be positive, got {n_tokens}")
    if n_bytes <= 0:
        raise ValueError(f"n_bytes must be positive, got {n_bytes}")
    if max_bytes is not None and n_bytes > max_bytes:
        raise ValueError(
            f"scored {n_bytes:,} bytes but the source region is only "
            f"{max_bytes:,} bytes; the denominator is inconsistent with the "
            f"numerator. This is the signature of a token index used as a "
            f"character offset."
        )


def exact_bits_per_byte(nll_nats: float, n_tokens: int, n_bytes: int, *,
                        max_bytes: int | None = None) -> float:
    """The only sanctioned entry point for reporting bits/byte.

    Validates first, then divides. Anything that reports bits/byte through a
    different path is a bug waiting to be found by the next reader.
    """
    assert_consistent(nll_nats, n_tokens, n_bytes, max_bytes=max_bytes)
    return nll_nats / (n_bytes * LN2)

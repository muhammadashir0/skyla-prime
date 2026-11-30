"""Statistical rigor helpers for comparing measurements.

A recurring defect across this project's history is a difference reported without
its uncertainty: a single seed producing a lower loss, or two corpora compared at
one sample each. This module exists so that a comparison either carries an
interval or is refused.

Nothing here needs numpy. The bootstrap is a seeded resample over a list of
floats; the two-sided tests use exact or normal approximations with the
limitations stated in each docstring.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass


class ComparisonError(ValueError):
    """A comparison was requested that the data cannot support."""


@dataclass
class Interval:
    """A point estimate with a confidence interval."""

    estimate: float
    low: float
    high: float
    confidence: float
    method: str
    n: int

    @property
    def width(self) -> float:
        return self.high - self.low

    def as_dict(self) -> dict:
        return {"estimate": round(self.estimate, 6),
                "low": round(self.low, 6), "high": round(self.high, 6),
                "confidence": self.confidence, "method": self.method,
                "n": self.n}


def bootstrap_mean(values: list[float], *, n_resamples: int = 2000,
                   confidence: float = 0.95, seed: int = 1337) -> Interval:
    """Percentile bootstrap of the mean.

    Percentile bootstrap, not a t-interval: at n < 10 the normal approximation
    for the mean is unreliable and this dataset's partitions have 12 and 21
    documents. The percentile method has its own small-sample bias -- it cannot
    produce an interval wider than the observed range -- which is stated here
    because a narrow interval from four points reads as precision.
    """
    if not values:
        raise ComparisonError("cannot bootstrap an empty sample")
    if n_resamples < 100:
        raise ComparisonError("fewer than 100 resamples produces an interval "
                              "dominated by resampling noise")
    rng = random.Random(seed)
    n = len(values)
    means = []
    for _ in range(n_resamples):
        means.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    means.sort()
    alpha = 1.0 - confidence
    lo = means[int(math.floor(alpha / 2 * n_resamples))]
    hi = means[min(n_resamples - 1, int(math.ceil((1 - alpha / 2) * n_resamples)) - 1)]
    return Interval(estimate=sum(values) / n, low=lo, high=hi,
                    confidence=confidence,
                    method=f"percentile bootstrap, {n_resamples} resamples, "
                           f"seed {seed}",
                    n=n)


def difference_of_means(a: list[float], b: list[float], *,
                        n_resamples: int = 2000, confidence: float = 0.95,
                        seed: int = 1337) -> dict:
    """Bootstrap the difference b - a, reporting whether it excludes zero.

    "Significant" here means only that the interval excludes zero. It does not
    mean the difference is *interesting*: two corpora differing by 0.001 bits per
    byte with a tight interval is a real difference and a useless one.
    """
    if not a or not b:
        raise ComparisonError("both samples are required")
    rng = random.Random(seed)
    diffs = []
    for _ in range(n_resamples):
        ma = sum(a[rng.randrange(len(a))] for _ in range(len(a))) / len(a)
        mb = sum(b[rng.randrange(len(b))] for _ in range(len(b))) / len(b)
        diffs.append(mb - ma)
    diffs.sort()
    alpha = 1.0 - confidence
    lo = diffs[int(math.floor(alpha / 2 * n_resamples))]
    hi = diffs[min(n_resamples - 1, int(math.ceil((1 - alpha / 2) * n_resamples)) - 1)]
    observed = sum(b) / len(b) - sum(a) / len(a)
    return {
        "schema": "skyla-difference/1",
        "difference": round(observed, 6),
        "low": round(lo, 6), "high": round(hi, 6),
        "confidence": confidence,
        "excludes_zero": (lo > 0) or (hi < 0),
        "n_a": len(a), "n_b": len(b),
        "method": f"percentile bootstrap of the difference, {n_resamples} "
                  f"resamples, seed {seed}",
        "caveat": ("An interval excluding zero establishes that a difference "
                   "exists in these samples. It does not establish that the "
                   "difference is meaningful, nor that it generalises beyond "
                   "corpora of this size."),
    }


def cohens_d(a: list[float], b: list[float]) -> dict:
    """Standardised mean difference with the small-sample correction.

    Glass's delta is not used: with n=12 and n=21 the pooled estimate is the
    better-behaved one, and the Hedges correction shrinks it for small n rather
    than pretending the sample is large.
    """
    if len(a) < 2 or len(b) < 2:
        raise ComparisonError("effect size needs at least two values per sample")
    na, nb = len(a), len(b)
    ma, mb = sum(a) / na, sum(b) / nb
    va = sum((x - ma) ** 2 for x in a) / (na - 1)
    vb = sum((x - mb) ** 2 for x in b) / (nb - 1)
    pooled = math.sqrt(((na - 1) * va + (nb - 1) * vb) / (na + nb - 2))
    if pooled == 0:
        raise ComparisonError("zero pooled variance; effect size undefined")
    d = (mb - ma) / pooled
    correction = 1 - 3 / (4 * (na + nb) - 9)
    return {"d": round(d, 4), "hedges_g": round(d * correction, 4),
            "pooled_sd": round(pooled, 6), "n_a": na, "n_b": nb,
            "caveat": "a standardised difference, not a probability of "
                      "superiority"}


def summarise(values: list[float], *, label: str = "") -> dict:
    """Descriptive statistics without an interval; use bootstrap_mean for one."""
    if not values:
        return {"label": label, "n": 0}
    n = len(values)
    mean = sum(values) / n
    var = sum((x - mean) ** 2 for x in values) / (n - 1) if n > 1 else 0.0
    return {"label": label, "n": n, "mean": round(mean, 6),
            "sd": round(math.sqrt(var), 6),
            "min": round(min(values), 6), "max": round(max(values), 6),
            "range": round(max(values) - min(values), 6)}

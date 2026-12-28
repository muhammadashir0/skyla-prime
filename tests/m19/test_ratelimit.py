"""Regression tests for G-SEC-1: the inference endpoints must be bounded.

The defect was demonstrated before the fix: 25 authenticated requests to
`/api/m17/chat` returned 25x `201` and no `429`, while `/api/auth/login` correctly
throttled after 5 attempts. These tests pin the fixed behaviour and would fail against
the pre-fix code, which is the only kind of regression test worth having.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.ratelimit import RateLimiter  # noqa: E402


# ------------------------------------------------------------------ unit: the bucket
def test_burst_then_reject():
    """Capacity tokens pass, the next one is refused - basic bounding."""
    rl = RateLimiter(capacity=5.0, rate_per_s=1.0)
    allowed = [rl.check("u1", "t")[0] for _ in range(5)]
    assert allowed == [True] * 5
    ok, remaining, retry = rl.check("u1", "t")
    assert ok is False
    assert remaining < 1.0
    assert retry > 0


def test_retry_after_is_accurate():
    """Honouring Retry-After must actually work; a wrong value is a lie to the client."""
    rl = RateLimiter(capacity=1.0, rate_per_s=10.0)   # one token per 0.1 s
    assert rl.check("u", "t")[0] is True
    ok, _r, retry = rl.check("u", "t")
    assert ok is False
    time.sleep(retry + 0.02)
    assert rl.check("u", "t")[0] is True, "client honoured Retry-After and was still refused"


def test_refill_is_monotone_not_bursty():
    """A fixed window would let 2x the limit through at a boundary; a bucket does not."""
    rl = RateLimiter(capacity=2.0, rate_per_s=20.0)   # 1 token per 50 ms
    assert rl.check("u", "t")[0] and rl.check("u", "t")[0]
    assert rl.check("u", "t")[0] is False
    time.sleep(0.06)
    assert rl.check("u", "t")[0] is True
    assert rl.check("u", "t")[0] is False, "refill granted more than elapsed time allows"


def test_identities_are_isolated():
    """One abusive principal must not exhaust another's budget."""
    rl = RateLimiter(capacity=2.0, rate_per_s=0.0)
    assert rl.check("alice", "t")[0] and rl.check("alice", "t")[0]
    assert rl.check("alice", "t")[0] is False
    assert rl.check("bob", "t")[0] is True, "bob was punished for alice's traffic"


def test_buckets_are_isolated_per_name():
    """Login and inference budgets are separate; exhausting one must not close the other."""
    rl = RateLimiter(capacity=1.0, rate_per_s=0.0)
    assert rl.check("u", "login")[0] is True
    assert rl.check("u", "login")[0] is False
    assert rl.check("u", "inference")[0] is True


def test_capacity_never_exceeds_burst_after_idle():
    rl = RateLimiter(capacity=3.0, rate_per_s=100.0)
    rl.check("u", "t")
    time.sleep(0.1)                       # would refill 10 tokens if uncapped
    assert sum(rl.check("u", "t")[0] for _ in range(10)) == 3


def test_negative_control_unlimited_limiter_never_refuses():
    """Negative control: with an enormous budget the limiter must NOT refuse.

    If this fails, the 'fixed' path is rejecting legitimate traffic and the other tests
    would pass for the wrong reason.
    """
    rl = RateLimiter(capacity=1e6, rate_per_s=1e6)
    assert all(rl.check("u", "t")[0] for _ in range(500))


def test_negative_control_zero_rate_refuses_forever():
    """Negative control: rate 0 and no capacity must refuse every request.

    Guards against a limiter that silently allows everything when misconfigured.
    """
    rl = RateLimiter(capacity=0.0, rate_per_s=0.0)
    assert rl.check("u", "t")[0] is False


def test_thread_safety_does_not_overspend():
    """Concurrent callers must not each be handed the same token."""
    import threading
    rl = RateLimiter(capacity=50.0, rate_per_s=0.0)
    granted = []
    lock = threading.Lock()

    def worker():
        local = [rl.check("u", "t")[0] for _ in range(20)]
        with lock:
            granted.extend(local)

    ts = [threading.Thread(target=worker) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sum(granted) == 50, f"granted {sum(granted)} of a 50-token bucket"


# ------------------------------------------------------------ integration: the API
def test_inference_routes_carry_a_limit_dependency():
    """Static check: every mutating m17 route declares a limiter dependency.

    This is the structural half of the fix. The behavioural test below needs a live
    app; this one fails immediately if a future route is added without a limiter.
    """
    src = (ROOT / "skyla/m17/api.py").read_text()
    import re
    routes = re.findall(r"^@router\.(?:post|put|patch|delete)\((.*)\)$", src, re.M)
    assert routes, "no mutating routes found - the regex or the router changed"
    unlimited = [r for r in routes if "Depends(_limit_" not in r]
    assert not unlimited, f"routes without a rate limiter: {unlimited}"


def test_inference_and_general_buckets_have_different_budgets():
    from skyla.ratelimit import general_limiter, inference_limiter
    assert inference_limiter.rate_per_s < general_limiter.rate_per_s
    assert inference_limiter.capacity <= general_limiter.capacity

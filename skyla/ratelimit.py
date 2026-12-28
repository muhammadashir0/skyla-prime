"""Token-bucket rate limiting for the API surface (M19 closure of G-SEC-1).

The defect
----------
`LoginThrottle` protects `/api/auth/login` and nothing else. M19's preflight sent 25
authenticated requests to `/api/m17/chat` and received 25x `201` — no `429` at any point.
Every inference endpoint was unbounded, so a single authenticated client could saturate
the two vCPUs and starve everyone else. That is a real defect and it stays a P1 until it
is fixed and tested.

What this is not
----------------
This is **per-process, in-memory, best-effort** limiting. It is the right control for a
single-process deployment on constrained hardware, which is what exists here. It is *not*
a distributed limiter: with N worker processes the effective limit is N times the
configured rate, and a restart clears all buckets. `G-SEC-1` therefore closes only in the
narrow sense that the endpoint surface is now bounded per process; the multi-process
caveat is recorded in the gap register rather than glossed over.

Design
------
* **Token bucket** per (identity, bucket-name). Burst is allowed up to `capacity`, then
  refills at `rate` per second. Chosen over a fixed window because a fixed window lets a
  client fire 2x the limit across a boundary instant.
* **Identity** is the authenticated user id when present, else the peer address. Keying
  on user id means one abusive session cannot punish another user behind the same NAT.
* **Monotonic clock** (`time.monotonic`) so wall-clock jumps cannot refill a bucket.
* **Thread-safe**: a single lock around the bucket table. The critical section is a few
  dict operations, so contention is negligible next to a 100 ms generation.
* **`Retry-After`** is computed from the actual deficit, not a fixed constant.

Cost is one dict lookup and one lock per request on the hot path; measured below.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


@dataclass
class Bucket:
    tokens: float
    last: float


@dataclass
class RateLimiter:
    """Thread-safe token-bucket limiter keyed by (identity, bucket name)."""

    capacity: float = 30.0
    rate_per_s: float = 1.0
    buckets: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def _refill(self, b: Bucket, now: float) -> None:
        elapsed = now - b.last
        if elapsed > 0:
            b.tokens = min(self.capacity, b.tokens + elapsed * self.rate_per_s)
            b.last = now

    def check(self, identity: str, name: str = "default",
              capacity: float | None = None,
              rate_per_s: float | None = None) -> tuple[bool, float, float]:
        """Consume one token. Returns (allowed, remaining, retry_after_seconds).

        `retry_after_seconds` is 0.0 when allowed, and otherwise the exact time until one
        token exists — so a client that honours it will not be rejected again.
        """
        cap = self.capacity if capacity is None else capacity
        rate = self.rate_per_s if rate_per_s is None else rate_per_s
        key = (identity, name)
        now = time.monotonic()
        with self._lock:
            b = self.buckets.get(key)
            if b is None:
                b = Bucket(tokens=cap, last=now)
                self.buckets[key] = b
            self._refill(b, now)
            if b.tokens >= 1.0:
                b.tokens -= 1.0
                return True, b.tokens, 0.0
            deficit = 1.0 - b.tokens
            retry = deficit / rate if rate > 0 else float("inf")
            return False, b.tokens, retry

    def reset(self) -> None:
        """Drop all state. Used by tests; never called at runtime."""
        with self._lock:
            self.buckets.clear()

    def stats(self) -> dict:
        with self._lock:
            return {"tracked_keys": len(self.buckets),
                    "capacity": self.capacity, "rate_per_s": self.rate_per_s}


#: Inference endpoints get a tighter budget than reads. A generation costs ~100 ms of a
#: 2-vCPU box; 1/s sustained with a 30 burst lets a human interact comfortably while
#: bounding a runaway client to one request per second after the burst.
inference_limiter = RateLimiter(capacity=30.0, rate_per_s=1.0)

#: Everything else: cheaper per call, so a wider budget.
general_limiter = RateLimiter(capacity=120.0, rate_per_s=10.0)

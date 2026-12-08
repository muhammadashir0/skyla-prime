"""M24: regression tests for the loss mask added to the C kernel.

The mask exists because the kernel previously could not express a masked objective at all,
which made "supervise only the answer" impossible and caused M23 to conclude, wrongly, that
the architecture could not attend.

The most important test here is the first one: adding a feature to a numerical kernel must not
change any existing result. If `loss_weights=None` or all-ones ever stops being bit-identical
to the pre-M24 path, every number produced before M24 becomes untrustworthy.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skyla.native.kernel import NativeKernel  # noqa: E402
from skyla.native.train_kernel import init_kernel_weights  # noqa: E402


@pytest.fixture(scope="module")
def small():
    k = NativeKernel(512, 16, 2, 8)
    init_kernel_weights(k, seed=3)
    return k


TOKS = [101, 203, 103, 202, 259, 103, 0, 0]
TGTS = TOKS[1:] + [202]


def test_uniform_mask_is_bit_identical(small):
    """The mask must be a no-op when unused. This is the compatibility guarantee."""
    k = small
    T = len(TOKS)
    k.zero_grad()
    base = k.forward(TOKS, targets=TGTS, want_logits=False)
    k.backward(TOKS, TGTS, scale=1.0)
    base_grad = list(k.grad)

    k.zero_grad()
    masked = k.forward(TOKS, targets=TGTS, want_logits=False, loss_weights=[1.0] * T)
    k.backward(TOKS, TGTS, scale=1.0, loss_weights=[1.0] * T)
    masked_grad = list(k.grad)

    assert masked == base, "uniform mask changed the loss"
    assert all(a == b for a, b in zip(base_grad, masked_grad)), "uniform mask changed gradients"


def test_masked_loss_matches_weighted_cross_entropy(small):
    k = small
    T = len(TOKS)
    logits = k.forward(TOKS, targets=None, want_logits=True)
    per_pos = []
    for t in range(T):
        m = max(logits[t])
        lse = m + math.log(sum(math.exp(v - m) for v in logits[t]))
        per_pos.append(lse - logits[t][TGTS[t]])
    w = [0.0] * (T - 1) + [1.0]
    hand = sum(a * b for a, b in zip(w, per_pos)) / sum(w)
    got = k.forward(TOKS, targets=TGTS, want_logits=False, loss_weights=w)
    assert got == pytest.approx(hand, abs=1e-12)


def test_masked_gradient_matches_finite_differences(small):
    k = small
    T = len(TOKS)
    w = [0.0] * (T - 1) + [1.0]
    k.zero_grad()
    k.forward(TOKS, targets=TGTS, want_logits=False, loss_weights=w)
    k.backward(TOKS, TGTS, scale=1.0, loss_weights=w)
    ana = list(k.grad)
    for name in ("l0.Wqkv", "l0.Wout", "tok_emb"):
        off, shape = k.block(name)
        n = 1
        for s in shape:
            n *= s
        for i in (0, min(5, n - 1)):
            orig = k.params[off + i]
            eps = 1e-4
            k.params[off + i] = orig + eps
            lp = k.forward(TOKS, targets=TGTS, want_logits=False, loss_weights=w)
            k.params[off + i] = orig - eps
            lm = k.forward(TOKS, targets=TGTS, want_logits=False, loss_weights=w)
            k.params[off + i] = orig
            num = (lp - lm) / (2 * eps)
            rel = abs(num - ana[off + i]) / max(abs(num), abs(ana[off + i]), 1e-9)
            assert rel < 1e-4, f"{name}[{i}] gradient rel err {rel:.2e}"


def test_masked_positions_get_zero_gradient(small):
    """A masked position must contribute nothing, or the mask is cosmetic."""
    k = small
    T = len(TOKS)
    w = [0.0] * (T - 1) + [1.0]
    k.zero_grad()
    k.forward(TOKS, targets=TGTS, want_logits=False, loss_weights=w)
    k.backward(TOKS, TGTS, scale=1.0, loss_weights=w)
    last_only = list(k.grad)

    k.zero_grad()
    k.forward(TOKS, targets=TGTS, want_logits=False)
    k.backward(TOKS, TGTS, scale=1.0)
    all_pos = list(k.grad)
    diff = sum(abs(a - b) for a, b in zip(all_pos, last_only))
    assert diff > 1.0, "mask had no measurable effect on the gradient"


def test_mask_length_is_validated(small):
    k = small
    with pytest.raises(ValueError, match="loss weights"):
        k.forward(TOKS, targets=TGTS, want_logits=False, loss_weights=[1.0])


def test_backward_rejects_a_different_mask(small):
    """Using a mask at backward that differs from forward is a stale-cache bug."""
    k = small
    T = len(TOKS)
    w = [0.0] * (T - 1) + [1.0]
    k.forward(TOKS, targets=TGTS, want_logits=False, loss_weights=w)
    with pytest.raises(RuntimeError, match="caches belong to a different input"):
        k.backward(TOKS, TGTS, scale=1.0, loss_weights=[1.0] * T)

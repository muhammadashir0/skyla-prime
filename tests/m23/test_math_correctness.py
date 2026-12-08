"""M23 §3/§10: independent mathematical correctness tests for the native transformer.

These re-derive critical quantities from scratch rather than calling the implementation's own
helpers, because a test that reuses the code under test cannot catch a wrong formula.

They are deliberately fast (small d, short sequences). The exhaustive measurements live in
docs/m23/; these pin the *properties* so a future change is caught immediately.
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
from skyla.native.model import NativeModel  # noqa: E402
from skyla.native.train_kernel import init_kernel_weights  # noqa: E402


def _ref_from_kernel(k):
    """Mirror a C kernel's parameters into the Python reference model."""
    m = NativeModel(k.V, k.d, k.L, k.T, seed=1)

    def resh(flat, shape):
        if len(shape) == 1:
            return list(flat)
        r, c = shape
        return [list(flat[i * c:(i + 1) * c]) for i in range(r)]

    for name, par in m.params.items():
        par.data = resh(k.get(name), par.shape)
    return m


def _loss(m, toks, tgts):
    lg, _ = m.forward(toks, None)
    tot = 0.0
    for t in range(len(toks)):
        mx = max(lg[t])
        e = [math.exp(v - mx) for v in lg[t]]
        tot += -math.log(max(e[tgts[t]] / sum(e), 1e-12))
    return tot / len(toks)


def test_softmax_is_numerically_stable_on_large_logits():
    """Max-subtraction must happen before exp; otherwise large scores overflow to inf."""
    k = NativeKernel(512, 16, 1, 8)
    init_kernel_weights(k, seed=1)
    off, _ = k.block("l0.Wqkv")
    for i in range(48 * 16):
        k.params[off + i] *= 200.0        # enormous Q/K => enormous scores
    lg = k.forward([1, 2, 3, 4, 5, 6], targets=None, want_logits=True)[-1]
    assert all(math.isfinite(v) for v in lg), "logits overflowed: softmax is unstable"
    m = max(lg)
    p = [math.exp(v - m) for v in lg]
    s = sum(p)
    assert abs(s - 0.0) > 0.0 and all(math.isfinite(v) for v in p)
    assert abs(sum(v / s for v in p) - 1.0) < 1e-12


def test_attention_is_causal_by_perturbation():
    """Changing a FUTURE token must not change any earlier position's logits.

    This is the property that matters, tested by perturbation rather than by reading the
    mask condition -- a mask that reads correctly but is applied to the wrong index would
    pass a code review and fail this test.
    """
    k = NativeKernel(512, 16, 2, 8)
    init_kernel_weights(k, seed=2)
    a = [10, 20, 30, 40, 50, 60]
    b = [10, 20, 30, 40, 50, 61]          # differs only at the final position
    la = k.forward(a, targets=None, want_logits=True)
    lb = k.forward(b, targets=None, want_logits=True)
    for t in range(len(a) - 1):
        for x, y in zip(la[t], lb[t]):
            assert x == pytest.approx(y, abs=1e-12), f"position {t} saw the future"
    assert la[-1] != lb[-1], "the changed past must affect something, else the test is inert"


def test_token_order_changes_the_output():
    """The model must not be order-invariant. If it is, it cannot be a sequence model."""
    k = NativeKernel(512, 16, 1, 8)
    init_kernel_weights(k, seed=3)
    a = k.forward([5, 6, 7, 8], targets=None, want_logits=True)[-1]
    b = k.forward([8, 7, 6, 5], targets=None, want_logits=True)[-1]
    assert a != b


def test_forward_and_backward_shapes_and_finiteness():
    k = NativeKernel(512, 16, 2, 8)
    init_kernel_weights(k, seed=4)
    toks = [1, 2, 3, 4, 5]
    tgts = [2, 3, 4, 5, 6]
    k.zero_grad()
    loss = k.forward(toks, targets=tgts, want_logits=False)
    assert math.isfinite(loss) and loss > 0
    k.backward(toks, tgts, scale=1.0)
    assert all(math.isfinite(g) for g in k.grad), "non-finite gradient"
    assert any(g != 0.0 for g in k.grad), "gradient is identically zero"


def test_gradient_matches_finite_differences_interleaved():
    """Analytic gradient vs central differences on the attention path, small model."""
    m = NativeModel(512, 16, 1, 6, seed=5)
    toks = [101, 203, 103, 202, 259]
    tgts = toks[1:] + [202]
    for p in m.params.values():
        p.zero_grad()
    _, _, cache = m.forward(toks, tgts)
    m.backward(cache)

    worst = 0.0
    for name in ("l0.Wqkv", "l0.Wout", "tok_emb"):
        par = m.params[name]
        g = par.grad
        gflat = g if not isinstance(g[0], list) else [v for r in g for v in r]
        d = par.data
        dflat = d if not isinstance(d[0], list) else [v for r in d for v in r]

        def put(i, v):
            if isinstance(par.data[0], list):
                c = len(par.data[0])
                par.data[i // c][i % c] = v
            else:
                par.data[i] = v

        for i in (0, 3, 7):
            if i >= len(dflat):
                continue
            orig = dflat[i]
            eps = 1e-4
            put(i, orig + eps); lp = _loss(m, toks, tgts)
            put(i, orig - eps); lm = _loss(m, toks, tgts)
            put(i, orig)
            num = (lp - lm) / (2 * eps)
            worst = max(worst, abs(num - gflat[i]) / max(abs(num), abs(gflat[i]), 1e-9))
    assert worst < 1e-4, f"gradient mismatch {worst:.2e}"


def test_kernel_and_reference_agree_on_an_attention_dependent_sequence():
    """C must equal Python where the prediction depends on attention, not just on text."""
    k = NativeKernel(512, 16, 2, 6)
    init_kernel_weights(k, seed=6)
    m = _ref_from_kernel(k)
    seq = [101, 203, 103, 202, 259, 103]
    lg_c = k.forward(seq, targets=None, want_logits=True)
    lg_p, _ = m.forward(seq, None)
    for a, b in zip(lg_c, lg_p):
        for x, y in zip(a, b):
            assert abs(x - y) <= 1e-12 * max(1.0, abs(x), abs(y))


def test_attention_entropy_reaches_the_uniform_bound_in_untaught_layers():
    """Documents M23's finding as a property: an untrained model's head is uniform.

    If a future change makes untrained attention sharply peaked, something in the init has
    changed drastically and the M23 measurements need re-running.
    """
    m = NativeModel(512, 16, 2, 8, seed=7)
    ids = [10, 20, 30, 40, 50, 60, 70, 80]
    _, cache = m.forward(ids, None)
    for l in range(2):
        w = cache["layer_caches"][l]["attn_cache"][-1][0]
        ent = -sum(p * math.log2(p) for p in w if p > 0)
        uniform = math.log2(len(w))
        assert abs(ent - uniform) < 0.15, (
            f"layer {l} untrained entropy {ent:.3f} vs uniform {uniform:.3f}")

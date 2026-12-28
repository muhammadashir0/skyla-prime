"""Architecture properties: shape, causality, initialisation, stability."""
from __future__ import annotations

import math
import random

import pytest

from skyla.native.model import NativeModel, layer_norm, softmax

V, D, L, T = 32, 16, 2, 8


@pytest.fixture(scope="module")
def model():
    return NativeModel(vocab_size=V, d_model=D, n_layer=L, ctx=T, seed=5)


# ------------------------------------------------------------------- counts
def test_parameter_count_is_exact():
    """Hand-computed from the architecture, not taken from the code under test.

    emb(V*d + T*d) + L*(2d + 3d^2+3d + d^2+d + 2d + 4d^2+4d + d^2+d)
    + 2d + (d*V + V)
    """
    m = NativeModel(vocab_size=512, d_model=64, n_layer=3, ctx=128, seed=1)
    d, L_, V_, T_ = 64, 3, 512, 128
    per_layer = ((2 * d)                       # ln1 gain + shift
                 + (3 * d * d + 3 * d)         # qkv weights + bias
                 + (d * d + d)                 # attention output projection
                 + (2 * d)                     # ln2 gain + shift
                 + (4 * d * d + 4 * d)         # FFN W1 (4d x d) + bias
                 + (d * (4 * d) + d))          # FFN W2 (d x 4d) + bias
    expected = (V_ * d) + (T_ * d) + L_ * per_layer + 2 * d + (d * V_ + V_)
    assert m.n_params() == expected == 224320


def test_declared_parameter_count_matches_docs():
    m = NativeModel(vocab_size=512, d_model=64, n_layer=3, ctx=128, seed=1)
    assert m.n_params() == 224320


def test_forward_output_shapes(model):
    tokens = list(range(T))
    logits, cache = model.forward(tokens)
    assert len(logits) == T
    assert all(len(row) == V for row in logits)
    loss, logits, cache = model.forward(tokens, tokens)
    assert isinstance(loss, float)
    assert loss > 0


def test_context_limit_enforced(model):
    with pytest.raises(ValueError, match="exceeds context"):
        model.forward(list(range(T + 1)))


# ---------------------------------------------------------------- causality
def test_causal_masking(model):
    tokens = [i % V for i in range(T)]
    base, _ = model.forward(tokens)
    for pos in range(1, T):
        changed = tokens[:]
        changed[pos] = (changed[pos] + 7) % V
        alt, _ = model.forward(changed)
        for earlier in range(pos):
            assert base[earlier] == pytest.approx(alt[earlier], abs=1e-12), (
                f"changing position {pos} altered position {earlier}")


def test_position_zero_depends_only_on_first_token(model):
    a = [3] + [1] * (T - 1)
    b = [3] + [29] * (T - 1)
    la, _ = model.forward(a)
    lb, _ = model.forward(b)
    assert la[0] == pytest.approx(lb[0], abs=1e-12)


# --------------------------------------------------------------------- init
def test_initialisation_is_deterministic():
    a = NativeModel(vocab_size=V, d_model=D, n_layer=L, ctx=T, seed=5)
    b = NativeModel(vocab_size=V, d_model=D, n_layer=L, ctx=T, seed=5)
    for name in a.params:
        assert a.params[name].data == b.params[name].data


def test_different_seeds_differ():
    a = NativeModel(vocab_size=V, d_model=D, n_layer=L, ctx=T, seed=5)
    b = NativeModel(vocab_size=V, d_model=D, n_layer=L, ctx=T, seed=6)
    assert a.params["Whead"].data != b.params["Whead"].data


def test_residual_stream_does_not_grow_with_depth():
    """The depth-compensated init must keep the residual scale bounded.

    Pre-norm assumes the residual stream stays at roughly its initial scale. With
    unscaled N(0,0.02) output projections it grows by ~sqrt(d) per layer; the
    1/sqrt(2L) compensation is what prevents that, and this test is why the
    compensation exists rather than being folklore.
    """
    m = NativeModel(vocab_size=512, d_model=64, n_layer=3, ctx=64, seed=1)
    tokens = [i % 512 for i in range(64)]
    std = m.residual_std(tokens)
    # Embedding scales are ~0.02*sqrt(2) per component; the stream should stay
    # within a factor of a few, not grow by an order of magnitude.
    assert 0.01 < std < 0.5, f"residual std {std} out of expected range"


def test_repeat_depth_does_not_inflate_scale():
    shallow = NativeModel(vocab_size=V, d_model=D, n_layer=1, ctx=T, seed=3)
    deep = NativeModel(vocab_size=V, d_model=D, n_layer=6, ctx=T, seed=3)
    tokens = list(range(T))
    s1 = shallow.residual_std(tokens)
    s6 = deep.residual_std(tokens)
    assert s6 < s1 * 3.0, f"6-layer residual std {s6} vs 1-layer {s1}"


# ------------------------------------------------------------- numerics
def test_softmax_properties():
    z = [1.0, 2.0, 3.0]
    p = softmax(z)
    assert sum(p) == pytest.approx(1.0)
    assert all(0 < pi < 1 for pi in p)
    assert p[2] > p[1] > p[0]


def test_softmax_is_stable_for_large_logits():
    """Without max-subtraction this overflows to inf/nan."""
    p = softmax([1000.0, 1001.0, 999.0])
    assert all(math.isfinite(pi) for pi in p)
    assert sum(p) == pytest.approx(1.0)


def test_layer_norm_properties():
    x = [1.0, 2.0, 3.0, 4.0]
    g = [1.0] * 4
    b = [0.0] * 4
    y, _c = layer_norm(x, g, b)
    assert sum(y) == pytest.approx(0.0, abs=1e-12)
    # eps=1e-5 is inside the denominator, so unit variance is approximate.
    assert sum(v * v for v in y) / 4 == pytest.approx(1.0, abs=1e-4)


def test_layer_norm_handles_constant_input():
    y, _c = layer_norm([5.0] * 4, [1.0] * 4, [0.0] * 4)
    assert all(math.isfinite(v) for v in y)
    assert all(v == pytest.approx(0.0) for v in y)


def test_loss_is_finite_on_random_input(model):
    rng = random.Random(0)
    for _ in range(5):
        toks = [rng.randrange(V) for _ in range(T)]
        loss, _l, _c = model.forward(toks, toks)
        assert math.isfinite(loss)


def test_uniform_prediction_loss_is_about_log_v(model):
    """At initialisation the model should be near uniform, so loss ~ ln(V)."""
    tokens = [i % V for i in range(T)]
    loss, _l, _c = model.forward(tokens, tokens)
    assert abs(loss - math.log(V)) < 0.5, f"init loss {loss} vs ln(V)={math.log(V):.3f}"


def test_gradients_start_finite(model):
    tokens = list(range(T))
    for p in model.params.values():
        p.zero_grad()
    _loss, _l, cache = model.forward(tokens, tokens)
    model.backward(cache)
    assert math.isfinite(model.grad_norm())
    assert model.grad_norm() > 0


def test_zero_grad_clears_everything(model):
    tokens = list(range(T))
    _loss, _l, cache = model.forward(tokens, tokens)
    model.backward(cache)
    assert model.grad_norm() > 0
    for p in model.params.values():
        p.zero_grad()
    assert model.grad_norm() == 0.0


def test_param_snapshot_is_a_deep_copy(model):
    snap = model.param_snapshot()
    model.params["Whead"].data[0][0] += 1.0
    assert snap["Whead"][0][0] != model.params["Whead"].data[0][0]

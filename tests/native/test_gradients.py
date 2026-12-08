"""Gradient checking against finite differences.

This is the test that matters most for a hand-written backward pass. A model
trained on wrong gradients still shows a falling loss -- it just learns something
other than what its architecture claims -- so falling loss is not evidence of
correctness. Central differences with a well-chosen epsilon are.

Method
------
For each parameter tensor, a fixed random subset of entries is perturbed by
``+eps`` and ``-eps``, the loss is recomputed both times, and the numerical
gradient ``(L+ - L-) / 2eps`` is compared with the analytic gradient.

Tolerances are relative-and-absolute: ``|a - n| <= atol + rtol * |n|``. Near-zero
analytic gradients need the absolute term; large ones need the relative term.

The step size is not free. ReLU is piecewise linear, so a finite difference is
only valid when ``[x-eps, x+eps]`` does not straddle a kink. This model's random
initialisation puts the smallest pre-activation magnitude near 1e-5, which is
exactly the scale of a "typical" epsilon -- and a straddled kink produces a
numerical gradient that is a blend of two slopes, off by O(1) rather than O(eps).
That is a defect in the *test*, not the model: at eps=1e-6 the same entry agrees
to 1e-10.

So the step size is chosen adaptively: start at eps and halve until the interval
is clear of every ReLU kink by a factor of 10. The kink positions are read from
the forward cache, so the adjustment is measured rather than tuned. If no step
size clears the kinks the test fails rather than silently accepting a bad
comparison.

The model used here is deliberately tiny (d=8, 2 layers, V=24) so that 100+
numerical evaluations stay fast and the test runs in CI rather than being
skipped.
"""
from __future__ import annotations

import random

import pytest

from skyla.native.model import NativeModel

V, D, L, T = 24, 8, 2, 5


@pytest.fixture(scope="module")
def tiny():
    return NativeModel(vocab_size=V, d_model=D, n_layer=L, ctx=T, seed=7)


@pytest.fixture(scope="module")
def batch(tiny):
    rng = random.Random(11)
    tokens = [rng.randrange(V) for _ in range(T)]
    targets = [rng.randrange(V) for _ in range(T)]
    return tokens, targets


def _loss(model, tokens, targets):
    loss, _logits, _cache = model.forward(tokens, targets)
    return loss


def _kink_margin(model, tokens, targets):
    """Smallest distance from any ReLU pre-activation to zero."""
    _loss_, _logits, cache = model.forward(tokens, targets)
    vals = [abs(v) for lc in cache["layer_caches"]
            for row in lc["f1"] for v in row]
    return min(vals) if vals else float("inf")


def _choose_eps(model, tokens, targets, start=1e-5, floor=1e-10):
    """Halve eps until the perturbation interval cannot straddle a ReLU kink."""
    eps = start
    while eps > floor:
        if _kink_margin(model, tokens, targets) > 10.0 * eps:
            return eps
        eps /= 10.0
    raise AssertionError(
        "no step size clears the ReLU kinks; the model has a pre-activation "
        "indistinguishable from zero and the finite difference would be invalid")


def _check_param(model, name, tokens, targets, eps=None, samples=6,
                 atol=2e-6, rtol=2e-4):
    p = model.params[name]
    for q in model.params.values():
        q.zero_grad()
    _loss_and_backward(model, tokens, targets)
    analytic = p.grad

    if eps is None:
        # The reported eps must clear kinks for the *perturbed* model too, and
        # each perturbation changes the pre-activations slightly. A 10x margin
        # absorbs that.
        eps = _choose_eps(model, tokens, targets)

    rng = random.Random(sum(ord(c) for c in name))
    if len(p.shape) == 2:
        rows, cols = p.shape
        picks = rng.sample(range(rows * cols), min(samples, rows * cols))
        flat_indices = [(i // cols, i % cols) for i in picks]
    else:
        picks = rng.sample(range(p.shape[0]), min(samples, p.shape[0]))
        flat_indices = [(i,) for i in picks]

    worst = 0.0
    for idx in flat_indices:
        orig = _get(p.data, idx)
        _set(p.data, idx, orig + eps)
        lp = _loss(model, tokens, targets)
        _set(p.data, idx, orig - eps)
        lm = _loss(model, tokens, targets)
        _set(p.data, idx, orig)
        numeric = (lp - lm) / (2 * eps)
        got = _get(analytic, idx)
        err = abs(got - numeric)
        bound = atol + rtol * abs(numeric)
        worst = max(worst, err / bound if bound else err)
        assert err <= bound, (
            f"{name}{idx} eps={eps:g}: analytic {got:.9g} vs numeric "
            f"{numeric:.9g} (err {err:.3g} > {bound:.3g})")
    return worst


def _loss_and_backward(model, tokens, targets):
    loss, _logits, cache = model.forward(tokens, targets)
    model.backward(cache)


def _get(tensor, idx):
    for i in idx:
        tensor = tensor[i]
    return tensor


def _set(tensor, idx, value):
    for i in idx[:-1]:
        tensor = tensor[i]
    tensor[idx[-1]] = value


# Every parameter tensor in the model, so a new parameter cannot be added
# without a gradient check noticing it is untested.
def _all_param_names(model):
    return sorted(model.params)


def test_every_parameter_is_covered(tiny):
    """The gradient test must cover the full parameter set, not a subset."""
    names = _all_param_names(tiny)
    expected = {"tok_emb", "pos_emb", "lnf_g", "lnf_b", "Whead", "bhead"}
    for key in expected:
        assert key in names
    for i in range(L):
        for suf in ("ln1_g", "ln1_b", "Wqkv", "bqkv", "Wout", "bout",
                    "ln2_g", "ln2_b", "W1", "b1", "W2", "b2"):
            assert f"l{i}.{suf}" in names, f"missing l{i}.{suf}"
    assert len(names) == 6 + 12 * L


@pytest.mark.parametrize("name", [
    "tok_emb", "pos_emb", "lnf_g", "lnf_b", "Whead", "bhead",
])
def test_grad_head_and_embeddings(tiny, batch, name):
    tokens, targets = batch
    _check_param(tiny, name, tokens, targets)


@pytest.mark.parametrize("layer", [0, 1])
@pytest.mark.parametrize("suffix", [
    "ln1_g", "ln1_b", "Wqkv", "bqkv", "Wout", "bout",
    "ln2_g", "ln2_b", "W1", "b1", "W2", "b2",
])
def test_grad_layer_params(tiny, batch, layer, suffix):
    tokens, targets = batch
    _check_param(tiny, f"l{layer}.{suffix}", tokens, targets)


def test_norm_gradients_are_not_trivially_zero(tiny, batch):
    """A gradient of exactly zero would pass a naive comparison vacuously."""
    tokens, targets = batch
    for p in tiny.params.values():
        p.zero_grad()
    _loss_and_backward(tiny, tokens, targets)
    # Checked over the whole tensor: an embedding row is legitimately all-zero
    # when that token does not occur in the batch, so inspecting row 0 would
    # fail for a correct implementation.
    for name in ("l0.Wqkv", "l1.W2", "Whead", "tok_emb", "pos_emb", "l0.ln1_g"):
        g = tiny.params[name].grad
        flat = [v for row in g for v in row] if isinstance(g[0], list) else g
        assert any(abs(v) > 1e-9 for v in flat), f"{name} gradient all zero"


def test_single_position_matches_oracle(tiny, batch):
    """For a length-1 sequence only token 0 and position 0 are reachable.

    Embedding rows other than those two must have exactly zero gradient. This
    catches scatter bugs that a finite-difference check on sampled indices can
    miss, because it is an exact statement rather than an approximation.
    """
    tokens, targets = [5], [9]
    for p in tiny.params.values():
        p.zero_grad()
    loss, _l, cache = tiny.forward(tokens, targets)
    tiny.backward(cache)
    tok_grad = tiny.params["tok_emb"].grad
    pos_grad = tiny.params["pos_emb"].grad
    assert any(abs(v) > 1e-9 for v in tok_grad[5])
    assert all(v == 0.0 for v in tok_grad[6])
    assert any(abs(v) > 1e-9 for v in pos_grad[0])
    assert all(v == 0.0 for row in pos_grad[1:] for v in row)


def test_causal_mask_blocks_future_tokens(tiny):
    """Changing a later token must not change the loss at earlier positions.

    If attention were not causal, perturbing token 4 would shift the logits at
    position 0 and the loss would move. This is the architectural property, not
    a numerical one, so it is tested exactly.
    """
    tokens = [3, 7, 11, 2, 19]
    base_logits, _ = tiny.forward(tokens)
    perturbed = tokens[:]
    perturbed[4] = (perturbed[4] + 1) % V
    new_logits, _ = tiny.forward(perturbed)
    for t in range(4):
        assert base_logits[t] == pytest.approx(new_logits[t], abs=1e-12), (
            f"position {t} logits changed when token 4 changed: not causal")
    assert base_logits[4] != pytest.approx(new_logits[4], abs=1e-12)


def test_layer_norm_backward_matches_numeric():
    """Unit-level check of layer_norm_backward, independent of the model."""
    from skyla.native.model import layer_norm, layer_norm_backward
    rng = random.Random(3)
    x = [rng.gauss(0, 1) for _ in range(6)]
    g = [rng.gauss(0, 1) for _ in range(6)]
    b = [rng.gauss(0, 1) for _ in range(6)]
    dy = [rng.gauss(0, 1) for _ in range(6)]

    def f(xx):
        y, _c = layer_norm(xx, g, b)
        return sum(a * bb for a, bb in zip(y, dy))

    _y, cache = layer_norm(x, g, b)
    dx, dg, db = layer_norm_backward(dy, cache)
    eps = 1e-6
    for i in range(6):
        xp = x[:]; xp[i] += eps
        xm = x[:]; xm[i] -= eps
        num = (f(xp) - f(xm)) / (2 * eps)
        assert abs(dx[i] - num) <= 1e-6 + 1e-4 * abs(num), (
            f"dx[{i}] {dx[i]} vs {num}")
    assert dg == pytest.approx([a * b for a, b in zip(dy, cache[0])])
    assert db == pytest.approx(dy)

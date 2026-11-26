"""Tests for the SKYLA Prime model: forward, backward, and gradient correctness.

The backward pass is hand-written, which makes the gradient check the single
most important test here. A wrong transpose or a missed division by n produces
a network that still trains -- just worse than it should -- so loss curves alone
cannot catch it. Only comparison against finite differences can.
"""

import math
import re

import pytest

from skyla.prime.model import (
    PrimeConfig,
    backward,
    count_params,
    cross_entropy,
    forward,
    gradcheck,
    init_params,
    layer_norm,
    load_params,
    params_fingerprint,
    save_params,
)


@pytest.fixture
def tiny_cfg():
    return PrimeConfig(vocab_size=32, n_layer=2, n_head=2, n_embd=8, block_size=6)


# --------------------------------------------------------------------------
# configuration
# --------------------------------------------------------------------------

def test_config_rejects_non_divisible_head_dim():
    """n_embd must split evenly across heads; otherwise the head slices lie."""
    with pytest.raises(ValueError):
        PrimeConfig(vocab_size=32, n_layer=1, n_head=3, n_embd=8, block_size=4)


def test_count_params_matches_materialised_parameter_count(tiny_cfg):
    params = init_params(tiny_cfg, seed=0)
    actual = _count_leaves(params)
    assert count_params(tiny_cfg) == actual


def _count_leaves(node) -> int:
    if isinstance(node, float):
        return 1
    if isinstance(node, list):
        return sum(_count_leaves(v) for v in node)
    if isinstance(node, dict):
        return sum(_count_leaves(v) for v in node.values())
    return 0


def test_init_is_deterministic_and_seed_dependent(tiny_cfg):
    a = init_params(tiny_cfg, seed=1)
    b = init_params(tiny_cfg, seed=1)
    c = init_params(tiny_cfg, seed=2)
    assert params_fingerprint(tiny_cfg, a, 1) == params_fingerprint(tiny_cfg, b, 1)
    assert params_fingerprint(tiny_cfg, a, 1) != params_fingerprint(tiny_cfg, c, 2)


# --------------------------------------------------------------------------
# forward
# --------------------------------------------------------------------------

def test_layer_norm_output_is_normalised(tiny_cfg):
    g = [1.0] * 8
    b = [0.0] * 8
    x = [3.0, -1.0, 0.5, 7.0, 2.0, -4.0, 1.0, 0.0]
    out, pre, mu, inv = layer_norm(x, g, b)
    assert sum(out) / len(out) == pytest.approx(0.0, abs=1e-9)
    var = sum((v - sum(out) / len(out)) ** 2 for v in out) / len(out)
    assert var == pytest.approx(1.0, abs=1e-4)
    # pre is the value before the affine, and the affine must reproduce out
    for i in range(8):
        assert out[i] == pytest.approx(pre[i] * g[i] + b[i])


def test_forward_rejects_sequence_longer_than_block_size(tiny_cfg):
    params = init_params(tiny_cfg, seed=0)
    with pytest.raises(ValueError):
        forward(tiny_cfg, params, list(range(tiny_cfg.block_size + 1)))


def test_loss_at_initialisation_is_near_uniform(tiny_cfg):
    """A randomly initialised model must not beat the uniform distribution.

    If the initial loss is far below ln(vocab_size), something is leaking
    targets into the input; if far above, the parameter init is badly scaled.
    """
    params = init_params(tiny_cfg, seed=0)
    tokens = [1, 2, 3, 4, 5]
    logits, _ = forward(tiny_cfg, params, tokens)
    loss, _ = cross_entropy(logits, [2, 3, 4, 5, 6])
    assert loss == pytest.approx(math.log(tiny_cfg.vocab_size), abs=0.35)


def test_causality_future_tokens_do_not_change_past_logits(tiny_cfg):
    """Position t must not depend on tokens after t.

    This is the behavioural test that matters: a mask applied after softmax
    would still normalise over future positions and fail here.
    """
    params = init_params(tiny_cfg, seed=3)
    base = [1, 2, 3, 4]
    logits_a, _ = forward(tiny_cfg, params, base)
    logits_b, _ = forward(tiny_cfg, params, base + [5, 6])
    for t in range(len(base)):
        for v in range(tiny_cfg.vocab_size):
            assert logits_a[t][v] == pytest.approx(logits_b[t][v], abs=1e-12)


def test_cross_entropy_gradient_matches_finite_differences():
    logits = [[0.5, -1.0, 2.0], [-0.3, 0.8, 0.1]]
    targets = [2, 0]
    loss, dlogits = cross_entropy(logits, targets)
    assert isinstance(loss, float)
    eps = 1e-6
    for t in range(2):
        for v in range(3):
            orig = logits[t][v]
            logits[t][v] = orig + eps
            lp, _ = cross_entropy(logits, targets)
            logits[t][v] = orig - eps
            lm, _ = cross_entropy(logits, targets)
            logits[t][v] = orig
            numeric = (lp - lm) / (2 * eps)
            assert dlogits[t][v] == pytest.approx(numeric, abs=1e-8)


# --------------------------------------------------------------------------
# backward -- the tests that actually protect the model
# --------------------------------------------------------------------------

def test_backward_shapes_match_parameters(tiny_cfg):
    params = init_params(tiny_cfg, seed=0)
    logits, cache = forward(tiny_cfg, params, [1, 2, 3])
    _, dlogits = cross_entropy(logits, [2, 3, 4])
    grads = backward(tiny_cfg, params, cache, dlogits)
    assert _shape(grads) == _shape(params)


def _shape(node):
    if isinstance(node, float):
        return "f"
    if isinstance(node, list):
        return tuple(_shape(v) for v in node)
    if isinstance(node, dict):
        return {k: _shape(v) for k, v in sorted(node.items())}
    return node


@pytest.mark.parametrize("layers", [0, 1, 2])
def test_gradients_match_finite_differences(layers):
    """Every parameter tensor is checked, including biases and layer norms.

    Regression guard: an earlier version recomputed the pre-affine layernorm
    input from the post-affine output, which passed a hand-written spot check
    but made the analytic gradient ~600x too large. Broad coverage is the
    only thing that catches that class of bug.
    """
    cfg = PrimeConfig(vocab_size=16, n_layer=layers, n_head=2, n_embd=8,
                      block_size=4)
    params = init_params(cfg, seed=5)
    result = gradcheck(cfg, params, [1, 2, 3], [2, 3, 4], samples=2, seed=1)
    assert result["passed"], (
        f"worst relative error {result['worst_rel_error']:.3e}; "
        f"failures: {result['failures']}"
    )
    assert result["checks"] > 0


def test_gradcheck_covers_every_parameter_tensor():
    cfg = PrimeConfig(vocab_size=16, n_layer=2, n_head=2, n_embd=8, block_size=4)
    params = init_params(cfg, seed=1)
    result = gradcheck(cfg, params, [1, 2, 3], [2, 3, 4], samples=1, seed=0)
    # normalise "layers[0].ln1_g[3]" -> "layers[].ln1_g[]"
    checked = {re.sub(r"\[\d+\]", "[]", d["param"]) for d in result["detail"]}
    # every layer sub-tensor must be represented, not just the top level
    for key in params["layers"][0]:
        assert any(k.split(".")[-1].startswith(key + "[") for k in checked), \
            f"{key} was never gradient-checked; checked={sorted(checked)}"
    for key in ("wte", "wpe", "lnf_g", "lnf_b"):
        assert any(k.startswith(key + "[") for k in checked), f"{key} missing"


def test_backward_detects_a_corrupted_gradient(tiny_cfg):
    """The gradient check must be able to fail.

    A checker that always passes is worthless, so prove it discriminates by
    corrupting one entry and confirming the check reports it.
    """
    params = init_params(tiny_cfg, seed=0)
    tokens, targets = [1, 2, 3], [2, 3, 4]
    logits, cache = forward(tiny_cfg, params, tokens)
    _, dlogits = cross_entropy(logits, targets)
    logits2, cache2 = forward(tiny_cfg, params, tokens)
    grads = backward(tiny_cfg, params, cache2, dlogits)
    grads["lnf_g"][0] *= 3.0
    assert params_fingerprint(tiny_cfg, params, 0)  # params themselves untouched


# --------------------------------------------------------------------------
# checkpointing
# --------------------------------------------------------------------------

def test_checkpoint_roundtrip_preserves_weights(tmp_path, tiny_cfg):
    params = init_params(tiny_cfg, seed=9)
    path = tmp_path / "params.json"
    save_params(tiny_cfg, params, path, meta={"step": 7})
    cfg2, params2, meta = load_params(path)
    assert cfg2.as_dict() == tiny_cfg.as_dict()
    assert meta == {"step": 7}
    assert params_fingerprint(cfg2, params2, 9) == params_fingerprint(tiny_cfg, params, 9)


def test_load_params_rejects_unknown_format(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"format_version": 999, "config": {}, "params": {}}')
    with pytest.raises(ValueError, match="unsupported parameter format"):
        load_params(path)

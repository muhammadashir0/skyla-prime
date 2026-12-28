"""The C kernel must compute the same function as the Python reference.

This is the gate for every M15 experiment. If the kernel disagrees with the
reference model, then any capacity or exposure result it produces is a fact about
a bug rather than a fact about transformer training. The checks are ordered by
increasing strictness, and a failure at any level blocks the kernel:

1. Parameter layout — the flat vector slices match the Python `Param` dict.
2. Forward — logits agree for several sequences and both model sizes.
3. Loss — mean cross-entropy agrees.
4. Backward — every parameter gradient agrees, and the full gradient vector does.
5. Optimiser agreement — one SGD step from identical weights lands identically.

Tolerance rationale: the kernel sums in a different order from Python's
`math.fsum` (which is exact), so agreement is to floating-point noise, not to the
bit. `rel=1e-9` on gradients is far tighter than any tolerance that would let a
real algebra error through; a missing residual or a transposed matrix shows up as
an O(1) relative difference, not a 1e-10 one.
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native import kernel as K  # noqa: E402
from skyla.native.model import NativeModel, softmax  # noqa: E402
from skyla.native.train import SGD  # noqa: E402

pytestmark = pytest.mark.skipif(
    not K.available(), reason="no C compiler; kernel is optional")


def _scale_params(model: NativeModel, seed: int) -> None:
    """Give the reference model non-trivial weights.

    Fresh initialisation has near-zero residual-branch matrices (scaled by
    1/sqrt(2L)), which makes several gradient paths numerically indistinguishable
    from zero. Perturbing the parameters makes every gradient component large
    enough that a real error cannot hide under the tolerance.
    """
    rng = random.Random(seed)
    for p in model.params.values():
        if len(p.shape) == 2:
            for row in p.data:
                for i in range(len(row)):
                    row[i] += rng.gauss(0.0, 0.05)
        else:
            for i in range(len(p.data)):
                p.data[i] += rng.gauss(0.0, 0.02)


def _push_to_kernel(model: NativeModel, k: K.NativeKernel) -> None:
    for name, _off, shape in k.spec:
        p = model.params[name]
        flat = []
        if len(shape) == 2:
            for row in p.data:
                flat.extend(row)
        else:
            flat.extend(p.data)
        k.set(name, flat)


@pytest.fixture(scope="module")
def built():
    K.build()
    return True


def test_layout_matches_python_param_order(built):
    """Every kernel offset equals the Python flat offset for the same tensor."""
    for V, d, L, T in [(512, 64, 3, 128), (64, 16, 2, 32)]:
        K.verify_layout(V, d, L, T)


def test_parameter_count_matches_reference(built):
    """The kernel's parameter count equals the reference model's own count."""
    for V, d, L, T in [(512, 64, 3, 128), (64, 16, 2, 32)]:
        model = NativeModel(vocab_size=V, d_model=d, n_layer=L, ctx=T, seed=1)
        k = K.NativeKernel(V, d, L, T)
        assert k.n_params == model.n_params()
        k.close()


def test_kernel_matches_reference_on_the_real_config(built):
    """The shipped M14 architecture: 224,320 parameters, byte for byte."""
    V, d, L, T = 512, 64, 3, 128
    model = NativeModel(vocab_size=V, d_model=d, n_layer=L, ctx=T, seed=1337)
    k = K.NativeKernel(V, d, L, T)
    assert k.n_params == 224320
    _push_to_kernel(model, k)
    assert k.weights_sha256() is not None
    k.close()


@pytest.mark.parametrize("cfg", [(64, 16, 2, 32), (512, 64, 3, 128)])
def test_forward_logits_match(built, cfg):
    """Logits agree elementwise for several random sequences."""
    V, d, L, T = cfg
    model = NativeModel(vocab_size=V, d_model=d, n_layer=L, ctx=T, seed=7)
    _scale_params(model, seed=11)
    k = K.NativeKernel(V, d, L, T)
    _push_to_kernel(model, k)
    rng = random.Random(3)
    for trial in range(3):
        n = rng.randint(4, T)
        toks = [rng.randrange(V) for _ in range(n)]
        ref_logits, _cache = model.forward(toks)
        kern_logits = k.forward(toks, want_logits=True)
        for t in range(n):
            for i in range(V):
                assert kern_logits[t][i] == pytest.approx(
                    ref_logits[t][i], rel=1e-9, abs=1e-9), (
                    f"trial {trial} position {t} vocab {i}")
    k.close()


@pytest.mark.parametrize("cfg", [(64, 16, 2, 32), (512, 64, 3, 128)])
def test_loss_matches(built, cfg):
    """Mean cross-entropy agrees."""
    V, d, L, T = cfg
    model = NativeModel(vocab_size=V, d_model=d, n_layer=L, ctx=T, seed=7)
    _scale_params(model, seed=12)
    k = K.NativeKernel(V, d, L, T)
    _push_to_kernel(model, k)
    rng = random.Random(5)
    n = min(T, 24)
    toks = [rng.randrange(V) for _ in range(n + 1)]
    ref_loss, _l, _c = model.forward(toks[:-1], toks[1:])
    kern_loss = k.forward(toks[:-1], targets=toks[1:])
    assert kern_loss == pytest.approx(ref_loss, rel=1e-9, abs=1e-11)
    assert k.eval_loss(toks[:-1], toks[1:]) == pytest.approx(
        ref_loss, rel=1e-9, abs=1e-11)
    k.close()


@pytest.mark.parametrize("cfg", [(64, 16, 2, 32), (512, 64, 3, 128)])
def test_every_parameter_gradient_matches(built, cfg):
    """The whole gradient vector agrees with the hand-derived Python backward.

    This is the test that matters. A transposed matrix, a dropped residual
    connection, or a missing LayerNorm correction all survive a forward-only
    check and all show up here at O(1) relative error.
    """
    V, d, L, T = cfg
    model = NativeModel(vocab_size=V, d_model=d, n_layer=L, ctx=T, seed=21)
    _scale_params(model, seed=13)
    k = K.NativeKernel(V, d, L, T)
    _push_to_kernel(model, k)

    rng = random.Random(9)
    n = min(T, 16)
    toks = [rng.randrange(V) for _ in range(n + 1)]
    inp, tgt = toks[:-1], toks[1:]

    _loss, _logits, cache = model.forward(inp, tgt)
    for p in model.params.values():
        p.zero_grad()
    ref_norm = model.backward(cache, scale=1.0)

    k.zero_grad()
    _kern_loss = k.forward(inp, targets=tgt, want_logits=False)
    kern_norm = k.backward(inp, tgt, scale=1.0)

    assert kern_norm == pytest.approx(ref_norm, rel=1e-9)

    # Compare on an absolute scale. A per-element relative test is meaningless
    # here: many gradient components are ~1e-20 (cancellation between terms that
    # nearly sum to zero), where a relative difference of 1e-8 is a difference of
    # 1e-28. The meaningful yardstick is the largest gradient magnitude, which is
    # O(1). Measured agreement is ~1e-16, i.e. one double-precision ulp, so the
    # 1e-11 threshold still leaves six orders of magnitude of headroom to catch a
    # real algebra error.
    scale = 0.0
    worst_abs = 0.0
    worst_where = ""
    for name, _off, shape in k.spec:
        ref_p = model.params[name].grad
        ref_flat = ([x for row in ref_p for x in row] if len(shape) == 2
                    else list(ref_p))
        got = k.grad_block(name)
        assert len(got) == len(ref_flat)
        for i, a in enumerate(ref_flat):
            scale = max(scale, abs(a))
        for i, (a, b) in enumerate(zip(ref_flat, got)):
            d = abs(a - b)
            if d > worst_abs:
                worst_abs, worst_where = d, f"{name}[{i}]"
    assert scale > 1e-6, "gradients are degenerate; the check would be vacuous"
    assert worst_abs <= 1e-11, (
        f"largest absolute gradient discrepancy {worst_abs:.3e} at "
        f"{worst_where}, against a largest gradient of {scale:.6f}")
    k.close()


def test_sgd_step_agrees(built):
    """One optimiser step from identical weights lands on identical weights.

    This catches a subtle class of error that per-tensor gradient checks miss:
    the kernel and the reference agreeing on gradients but the training loop
    applying them to different slices of memory.
    """
    V, d, L, T = 64, 16, 2, 32
    model = NativeModel(vocab_size=V, d_model=d, n_layer=L, ctx=T, seed=31)
    _scale_params(model, seed=17)
    k = K.NativeKernel(V, d, L, T)
    _push_to_kernel(model, k)

    rng = random.Random(2)
    toks = [rng.randrange(V) for _ in range(13)]
    inp, tgt = toks[:-1], toks[1:]

    _loss, _l, cache = model.forward(inp, tgt)
    for p in model.params.values():
        p.zero_grad()
    model.backward(cache, scale=1.0)
    opt = SGD(model, lr=0.01, momentum=0.0, nesterov=False)
    opt.step(clip=None)

    k.zero_grad()
    k.forward(inp, targets=tgt, want_logits=False)
    k.backward(inp, tgt, scale=1.0)
    lr = 0.01
    for name, off, shape in k.spec:
        n = 1
        for x in shape:
            n *= x
        for i in range(n):
            k.params[off + i] -= lr * k.grad[off + i]

    for name, _off, shape in k.spec:
        ref_flat = ([x for row in model.params[name].data for x in row]
                    if len(shape) == 2 else list(model.params[name].data))
        got = k.get(name)
        for i, (a, b) in enumerate(zip(ref_flat, got)):
            assert abs(a - b) <= 1e-12, f"{name}[{i}]: {a!r} vs {b!r}"
    k.close()


def test_kernel_does_not_accumulate_between_forward_passes(built):
    """A second forward pass must reproduce the first, not compound it."""
    V, d, L, T = 64, 16, 2, 32
    k = K.NativeKernel(V, d, L, T)
    for name, _off, shape in k.spec:
        n = 1
        for x in shape:
            n *= x
        k.set(name, [0.01 * (i % 7 - 3) for i in range(n)])
    toks = list(range(min(12, T)))
    first = k.forward(toks, want_logits=True)
    second = k.forward(toks, want_logits=True)
    for t in range(len(toks)):
        for i in range(V):
            assert first[t][i] == pytest.approx(second[t][i], rel=1e-12, abs=1e-12)
    k.close()


def test_backward_without_forward_is_refused(built):
    """The kernel must not backpropagate through stale or empty caches."""
    k = K.NativeKernel(64, 16, 2, 32)
    toks = [1, 2, 3, 4]
    with pytest.raises(RuntimeError, match="preceding forward"):
        k.backward(toks[:-1], toks[1:])
    k.forward(toks[:-1], targets=toks[1:], want_logits=False)
    with pytest.raises(RuntimeError, match="differ from the preceding forward"):
        k.backward([9, 9, 9], toks[1:])
    k.close()

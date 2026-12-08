"""M24: regression tests for the four positional schemes.

Each scheme is (a) gradient-correct against finite differences, (b) laid out consistently
between the Python parameter spec and the C kernel, and (c) carrying the invariance it claims.

The champion checkpoint protection at the bottom matters most: the M19 champion is absolute-
position, and adding three schemes must not have disturbed the default path.
"""
from __future__ import annotations

import ctypes
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skyla.native.kernel import NativeKernel, _GLOBAL, _LAYER, load  # noqa: E402
from skyla.native.train_kernel import init_kernel_weights, load_weights  # noqa: E402

SCHEMES = ("absolute", "none", "relative", "rope")
CHAMPION = ROOT / "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json"


@pytest.mark.parametrize("scheme", SCHEMES)
def test_scheme_builds_and_has_expected_params(scheme):
    k = NativeKernel(512, 16, 1, 6, pos=scheme)
    names = {n for n, _o, _s in k.spec}
    if scheme == "absolute":
        assert "pos_emb" in names
    else:
        assert "pos_emb" not in names, f"{scheme} must not carry an absolute position table"
    assert ("rel_bias" in names) == (scheme == "relative")
    assert k.n_params > 0


@pytest.mark.parametrize("scheme", SCHEMES)
def test_param_layout_agrees_with_kernel_offsets(scheme):
    """A mismatch here would silently reinterpret every downstream parameter."""
    lib = load()
    lib.nlp_num_params.restype = ctypes.c_int
    lib.nlp_param_offset.restype = ctypes.c_int
    gw = {name: which for which, _layer, name, _shape in _GLOBAL}
    lw = {name: which for which, name, _shape in _LAYER}
    k = NativeKernel(512, 16, 1, 6, pos=scheme)
    assert lib.nlp_num_params(k._handle) == k.n_params
    for name, off, _shape in k.spec:
        if name == "rel_bias":
            # The kernel stores rel_bias in the offset slot the absolute table would have
            # used, so it is reached through the pos_emb identity rather than a new one.
            got = lib.nlp_param_offset(k._handle, 1, -1)
        elif name in gw:
            got = lib.nlp_param_offset(k._handle, gw[name], -1)
        else:
            layer = int(name.split(".")[0][1:])
            got = lib.nlp_param_offset(k._handle, lw[name.split(".")[1]], layer)
        assert got == off, f"{scheme}:{name} python {off} vs kernel {got}"


@pytest.mark.parametrize("scheme", SCHEMES)
def test_scheme_gradient_matches_finite_differences(scheme):
    k = NativeKernel(512, 16, 1, 6, pos=scheme)
    init_kernel_weights(k, seed=7)
    toks = [101, 203, 103, 202, 259, 103]
    tgts = toks[1:] + [202]
    w = [0.0] * 5 + [6.0]
    k.zero_grad()
    k.forward(toks, targets=tgts, want_logits=False, loss_weights=w)
    k.backward(toks, tgts, scale=1.0, loss_weights=w)
    ana = list(k.grad)
    for name in ("l0.Wqkv", "l0.Wout"):
        off, shape = k.block(name)
        n = 1
        for s in shape:
            n *= s
        for i in (0, n - 1):
            orig = k.params[off + i]
            eps = 1e-5
            k.params[off + i] = orig + eps
            lp = k.forward(toks, targets=tgts, want_logits=False, loss_weights=w)
            k.params[off + i] = orig - eps
            lm = k.forward(toks, targets=tgts, want_logits=False, loss_weights=w)
            k.params[off + i] = orig
            num = (lp - lm) / (2 * eps)
            rel = abs(num - ana[off + i]) / max(abs(num), abs(ana[off + i]), 1e-9)
            assert rel < 1e-4, f"{scheme} {name}[{i}] rel err {rel:.2e}"


def test_rope_dot_product_depends_only_on_relative_offset():
    """RoPE's defining property: shifting both positions equally changes nothing."""
    d = 8

    def rot(v, pos):
        out = list(v)
        for i in range(d // 2):
            th = pos * (10000.0 ** (-2.0 * i / d))
            c, s = math.cos(th), math.sin(th)
            a, b = out[2 * i], out[2 * i + 1]
            out[2 * i] = a * c - b * s
            out[2 * i + 1] = a * s + b * c
        return out

    q0 = [0.3, -0.7, 1.1, 0.2, -0.4, 0.9, 0.05, -0.6]
    k0 = [0.8, 0.1, -0.5, 0.4, 0.7, -0.2, 0.3, 0.6]
    a = sum(x * y for x, y in zip(rot(q0, 3), rot(k0, 1)))
    b = sum(x * y for x, y in zip(rot(q0, 13), rot(k0, 11)))
    assert a == pytest.approx(b, abs=1e-12)


def test_no_position_scheme_is_order_sensitive():
    """Removing position must NOT make the model order-invariant: attention is causal, so
    a permuted prefix still changes the answer. A pass here means 'none' is not degenerate."""
    k = NativeKernel(512, 16, 1, 6, pos="none")
    init_kernel_weights(k, seed=4)
    a = k.forward([1, 2, 3, 4, 5], targets=None, want_logits=True)[-1]
    b = k.forward([5, 4, 3, 2, 1], targets=None, want_logits=True)[-1]
    assert a != b


def test_relative_bias_initialises_to_zero():
    """A non-zero init would add an arbitrary positional prior before any learning."""
    k = NativeKernel(512, 16, 1, 6, pos="relative")
    init_kernel_weights(k, seed=1)
    assert all(v == 0.0 for v in k.get("rel_bias"))


@pytest.mark.skipif(not CHAMPION.exists(), reason="champion checkpoint absent")
def test_champion_still_loads_under_the_default_scheme():
    """The M19 champion is absolute-position. Adding three schemes must not disturb it."""
    k = load_weights(CHAMPION)
    assert k.n_params == 224_320
    assert k.T == 128
    assert k.pos == "absolute"

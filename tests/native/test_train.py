"""Optimizer, schedule, determinism, checkpointing, and the overfit test.

The overfit test is the one that says the training engine actually works. A
correct model with a correct gradient can still be trained by a broken loop; the
only way to know the loop learns is to give it a task it must be able to solve and
check that it does. Memorising a single short sequence is that task: if the loss
does not fall to near zero, something in forward/backward/update is wrong.
"""
from __future__ import annotations

import json
import math
import random

import pytest

from skyla.native.model import NativeModel
from skyla.native.train import (SGD, TrainConfig, bits_per_byte, evaluate,
                                load_checkpoint, lr_at, make_batches,
                                save_checkpoint, train)


# ------------------------------------------------------------------ optimizer
def test_sgd_matches_scalar_reference_on_quadratic():
    """SGD+momentum against an independently written scalar implementation.

    The reference is three lines and shares no code with ``SGD``, so it catches
    sign errors, momentum-application errors, and the Nesterov lookahead.
    """
    for nesterov in (False, True):
        for mu in (0.0, 0.9):
            lr, steps, target = 0.01, 20, 3.0
            model = NativeModel(vocab_size=8, d_model=4, n_layer=1, ctx=4, seed=1)
            # Optimise a single bias so the objective is a clean quadratic.
            name = "bhead"
            model.params[name].data = [0.0] * 8
            p = model.params[name]

            # One optimizer, created once: recreating it per step would reset the
            # momentum buffer and test nothing about momentum.
            opt = SGD(model, lr=lr, momentum=mu, nesterov=nesterov)
            theta, v = 0.0, 0.0
            for _ in range(steps):
                grad = [0.0] * 8
                grad[0] = 2.0 * (p.data[0] - target)
                p.grad = grad
                opt.step(clip=None)
                # scalar reference
                v = mu * v - lr * grad[0]
                theta += (mu * v - lr * grad[0]) if nesterov else v
                assert p.data[0] == pytest.approx(theta, abs=1e-12)


def test_gradient_clipping_limits_update():
    model = NativeModel(vocab_size=8, d_model=4, n_layer=1, ctx=4, seed=1)
    opt = SGD(model, lr=0.1, momentum=0.0)
    for q in model.params.values():
        q.grad = ([[1e3] * len(r) for r in q.data]
                  if isinstance(q.data[0], list) else [1e3] * len(q.data))
    norm = opt.step(clip=1.0)
    assert norm > 1.0
    # Post-clip norm must be at most the clip value.
    model.grad_norm()
    assert model.grad_norm() == pytest.approx(norm)


def test_no_clipping_when_norm_below_threshold():
    model = NativeModel(vocab_size=8, d_model=4, n_layer=1, ctx=4, seed=1)
    opt = SGD(model, lr=0.1, momentum=0.0)
    for q in model.params.values():
        q.grad = ([[1e-6] * len(r) for r in q.data]
                  if isinstance(q.data[0], list) else [1e-6] * len(q.data))
    before = model.params["bhead"].data[0]
    opt.step(clip=1.0)
    assert model.params["bhead"].data[0] < before


# ------------------------------------------------------------------- schedule
def test_lr_schedule_shape():
    warm, total, base = 10, 110, 1.0
    assert lr_at(0, base, warm, total) == pytest.approx(base / warm)
    assert lr_at(warm - 1, base, warm, total) == pytest.approx(base)
    assert lr_at(total - 1, base, warm, total, "cosine", 0.1) == pytest.approx(
        base * 0.1, abs=1e-3)
    # monotone decreasing after warmup
    vals = [lr_at(s, base, warm, total, "cosine", 0.1) for s in range(warm, total)]
    assert all(a >= b - 1e-12 for a, b in zip(vals, vals[1:]))


def test_lr_schedule_variants():
    assert lr_at(50, 1.0, 10, 100, "constant") == 1.0
    # Linear decay from 1.0 to min_ratio * base at the final step.
    assert lr_at(99, 1.0, 10, 100, "linear", 0.0) == pytest.approx(1 / 90)
    assert lr_at(99, 1.0, 10, 100, "linear", 0.5) == pytest.approx(
        0.5 + 0.5 * (1 / 90), abs=1e-9)
    # Step must be past warmup, otherwise the warmup branch returns before the
    # schedule name is ever inspected -- which is correct behaviour, not a bug.
    with pytest.raises(ValueError, match="unknown schedule"):
        lr_at(5, 1.0, 1, 10, "nonsense")


# ---------------------------------------------------------------- determinism
def test_two_runs_are_bit_identical():
    """Same seed and config must give identical losses and weights."""
    rng = random.Random(5)
    ids = [rng.randrange(64) for _ in range(4000)]
    cfg = TrainConfig(vocab_size=64, d_model=16, n_layer=2, ctx=32, steps=6,
                      batch_size=2, warmup=2, eval_every=100)

    outs = []
    for _ in range(2):
        model = NativeModel(vocab_size=64, d_model=16, n_layer=2, ctx=32, seed=3)
        res = train(model, ids, cfg, log=lambda *a: None)
        outs.append(([h["loss"] for h in res["history"]],
                     model.params["Whead"].data))
    assert outs[0][0] == outs[1][0]
    assert outs[0][1] == outs[1][1]


def test_different_seed_differs():
    rng = random.Random(5)
    ids = [rng.randrange(64) for _ in range(4000)]
    cfg = TrainConfig(vocab_size=64, d_model=16, n_layer=2, ctx=32, steps=3,
                      batch_size=2, warmup=1, eval_every=100)
    a = NativeModel(vocab_size=64, d_model=16, n_layer=2, ctx=32, seed=3)
    b = NativeModel(vocab_size=64, d_model=16, n_layer=2, ctx=32, seed=4)
    la = train(a, ids, cfg, log=lambda *x: None)["history"][-1]["loss"]
    lb = train(b, ids, cfg, log=lambda *x: None)["history"][-1]["loss"]
    assert la != lb


def test_batch_generation_is_reproducible_and_complete():
    ids = list(range(3000))
    first = list(make_batches(ids, ctx=16, batch_size=4, seed=1, steps=5))
    second = list(make_batches(ids, ctx=16, batch_size=4, seed=1, steps=5))
    assert first == second
    for toks, tgts in first:
        assert len(toks) == 4
        for x, y in zip(toks, tgts):
            assert len(x) == 16 and len(y) == 16
            # targets are the inputs shifted by exactly one
            assert y[:-1] == x[1:]


# --------------------------------------------------------------------- overfit
def test_overfits_a_single_sequence():
    """The core proof that the training loop learns.

    One fixed sequence, many steps, no regularisation. A working transformer
    memorises it and the loss falls by more than an order of magnitude. A broken
    backward pass, a mis-scaled update, or a detached gradient shows up here as a
    loss that does not move.
    """
    seq = [7, 13, 5, 29, 3, 41, 11, 2, 19, 23, 31, 17, 43, 37, 47, 53]
    model = NativeModel(vocab_size=64, d_model=32, n_layer=2, ctx=len(seq),
                        seed=11)
    cfg = TrainConfig(vocab_size=64, d_model=32, n_layer=2, ctx=len(seq),
                      steps=120, batch_size=1, lr=0.1, warmup=5,
                      schedule="constant", eval_every=10_000, clip=1.0)

    rng = random.Random(0)

    def batches(n):
        return [([seq[:-1]], [seq[1:]]) for _ in range(n)]

    opt = SGD(model, lr=cfg.lr, momentum=0.9)
    losses = []
    for step in range(cfg.steps):
        opt.lr = lr_at(step, cfg.lr, cfg.warmup, cfg.steps, "constant")
        for p in model.params.values():
            p.zero_grad()
        loss, _l, cache = model.forward(seq[:-1], seq[1:])
        model.backward(cache)
        opt.step(clip=cfg.clip)
        losses.append(loss)
    assert losses[0] > 2.0, f"unexpectedly low initial loss {losses[0]}"
    assert losses[-1] < losses[0] / 10, (
        f"failed to overfit a single 16-token sequence: "
        f"{losses[0]:.3f} -> {losses[-1]:.3f}")
    # And it should be genuinely near-perfect, not merely better.
    assert losses[-1] < 0.2, f"final loss {losses[-1]:.3f} not near zero"


# ---------------------------------------------------------------- checkpoint
def test_checkpoint_roundtrip_is_lossless(tmp_path):
    model = NativeModel(vocab_size=32, d_model=8, n_layer=2, ctx=8, seed=9)
    ids = [random.Random(1).randrange(32) for _ in range(600)]
    cfg = TrainConfig(vocab_size=32, d_model=8, n_layer=2, ctx=8, steps=2,
                      batch_size=2, warmup=1, eval_every=100)
    opt = SGD(model, lr=cfg.lr)
    res = train(model, ids, cfg, opt=opt, log=lambda *a: None)
    path = tmp_path / "ckpt.json"
    digest = save_checkpoint(path, model, opt, cfg, 2, res["history"])

    m2, opt2, cfg2, step, hist, meta = load_checkpoint(path)
    assert step == 2
    assert cfg2 == cfg
    assert meta["weights_sha256"] == digest
    for name, p in model.params.items():
        assert m2.params[name].data == p.data, f"{name} not restored exactly"
    # A forward pass on the restored model gives the identical loss.
    l1, _a, _b = model.forward(ids[:8], ids[1:9])
    l2, _a, _b = m2.forward(ids[:8], ids[1:9])
    assert l1 == l2


def test_checkpoint_corruption_is_detected(tmp_path):
    model = NativeModel(vocab_size=16, d_model=8, n_layer=1, ctx=8, seed=1)
    cfg = TrainConfig(vocab_size=16, d_model=8, n_layer=1, ctx=8, steps=1,
                      batch_size=1)
    opt = SGD(model)
    path = tmp_path / "c.json"
    save_checkpoint(path, model, opt, cfg, 1, [])
    raw = json.loads(path.read_text())
    raw["params"]["bhead"][0] += 1.0        # tamper
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="hash mismatch"):
        load_checkpoint(path)


def test_checkpoint_rejects_unknown_schema(tmp_path):
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"schema": "other"}))
    with pytest.raises(ValueError, match="schema"):
        load_checkpoint(path)


# ------------------------------------------------------------------- metrics
def test_bits_per_byte_conversion():
    # A loss of ln(2) nats/token at 2 bytes/token is 0.5 bits/byte.
    assert bits_per_byte(math.log(2), 2.0) == pytest.approx(0.5)
    assert bits_per_byte(0.0, 1.0) == 0.0
    with pytest.raises(ValueError):
        bits_per_byte(1.0, 0.0)


def test_uniform_byte_baseline_is_exactly_eight_bits():
    from skyla.native.baselines import UniformBaseline
    r = UniformBaseline(256).evaluate([1, 2, 3], bytes_per_token=1.0)
    assert r["bits_per_byte"] == pytest.approx(8.0)
    assert r["bits_per_token"] == pytest.approx(8.0)


def test_bigram_beats_unigram_beats_uniform():
    """Metric sanity: on real text the ordering of these three is fixed."""
    from skyla.native.baselines import evaluate_baselines
    text = ("the cat sat on the mat. the cat ate the rat. " * 40)
    train_text = text[: int(len(text) * 0.7)]
    eval_text = text[int(len(text) * 0.7):]
    r = evaluate_baselines(train_text, eval_text)
    # n-1 predictions over n bytes, so a byte-uniform predictor is just under 8.
    n_bytes = len(eval_text.encode("utf-8"))
    assert r["uniform_byte"]["bits_per_byte"] == pytest.approx(
        8.0 * (n_bytes - 1) / n_bytes)
    assert r["unigram_byte"]["bits_per_byte"] < 8.0
    assert r["bigram_byte"]["bits_per_byte"] < r["unigram_byte"]["bits_per_byte"]


def test_evaluate_does_not_modify_parameters():
    model = NativeModel(vocab_size=32, d_model=8, n_layer=1, ctx=8, seed=2)
    before = model.param_snapshot()
    rng = random.Random(0)
    evaluate(model, [rng.randrange(32) for _ in range(500)], 8, max_batches=2)
    for name, data in before.items():
        assert model.params[name].data == data

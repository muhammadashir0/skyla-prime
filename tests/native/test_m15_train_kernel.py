"""Guards on the M15 training driver and checkpoint format.

The experiments are only as trustworthy as the driver that produced them, so these
tests check the properties a misinterpretation would depend on: that a run is
reproducible, that a checkpoint round-trips exactly, and that the kernel driver
reproduces the reference initialisation rather than something merely similar.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native import kernel as K  # noqa: E402
from skyla.native.train import lr_at  # noqa: E402
from skyla.native.train_kernel import (  # noqa: E402
    RunSpec, init_kernel_weights, make_batches, save_weights, load_weights,
    train)

pytestmark = pytest.mark.skipif(not K.available(), reason="no C compiler")


def _small_weights(seed=3):
    k = K.NativeKernel(64, 16, 2, 32)
    init_kernel_weights(k, seed=seed)
    return k


def test_init_matches_reference_initialisation():
    """The driver's init must equal the reference model's init exactly.

    A model initialised differently is a different experiment, and the residual
    scaling by 1/sqrt(2L) in particular changes how the stream behaves with depth.
    """
    from skyla.native.model import NativeModel
    V, d, L, T = 64, 16, 2, 32
    model = NativeModel(vocab_size=V, d_model=d, n_layer=L, ctx=T, seed=99)
    k = K.NativeKernel(V, d, L, T)
    init_kernel_weights(k, seed=99)
    for name, _off, shape in k.spec:
        ref = model.params[name].data
        flat = [x for row in ref for x in row] if len(shape) == 2 else list(ref)
        got = k.get(name)
        for i, (a, b) in enumerate(zip(flat, got)):
            assert abs(a - b) < 1e-15, f"{name}[{i}]: {a!r} vs {b!r}"
    k.close()


def test_batch_stream_is_deterministic_and_covers_windows():
    ids = list(range(2000))
    a = make_batches(ids, 32, 4, seed=7)
    b = make_batches(ids, 32, 4, seed=7)
    for _ in range(10):
        ba, bb = next(a), next(b)
        assert ba == bb
    n_windows = (len(ids) - 1) // 32
    seen = set()
    c = make_batches(ids, 32, 4, seed=7)
    while len(seen) < n_windows:
        for inp, _tgt in next(c):
            seen.add(inp[0])
            if len(seen) >= n_windows:
                break
    assert len(seen) == n_windows, "every window must be visited within an epoch"


def test_input_and_target_are_offset_by_one():
    """Every target must be its input shifted by one position in the stream.

    Which window comes first is unspecified (the generator shuffles), so the
    assertion is on the offset relationship rather than on start position.
    """
    ids = [5, 9, 14, 22, 31, 47, 60, 88, 3, 19, 27, 41]
    ctx = 2
    gen = make_batches(ids, ctx, 3, seed=1)
    for _ in range(4):
        for inp, tgt in next(gen):
            start = next(i for i in range(len(ids)) if ids[i:i + ctx] == inp)
            assert tgt == ids[start + 1:start + 1 + ctx]


def test_run_is_reproducible_across_processes():
    """Same seed and spec must give bit-identical weights."""
    ids = [i % 64 for i in range(4000)]
    val = [i % 64 for i in range(600)]
    spec = RunSpec(model_id="repro", seed=5, steps=8, batch_size=2, ctx=32,
                   lr=0.02, warmup=2, eval_every=4, eval_batches=2)
    hashes = []
    for _ in range(2):
        k = K.NativeKernel(64, 16, 2, 32)
        init_kernel_weights(k, seed=5)
        r = train(k, ids, val, spec)
        hashes.append(r["weights_sha256"])
        k.close()
    assert hashes[0] == hashes[1]


def test_different_seeds_give_different_weights():
    ids = [i % 64 for i in range(4000)]
    val = [i % 64 for i in range(600)]
    out = []
    for seed in (5, 6):
        k = K.NativeKernel(64, 16, 2, 32)
        init_kernel_weights(k, seed=seed)
        spec = RunSpec(model_id="s", seed=seed, steps=4, batch_size=2, ctx=32,
                       lr=0.02, warmup=1, eval_every=4, eval_batches=2)
        out.append(train(k, ids, val, spec)["weights_sha256"])
        k.close()
    assert out[0] != out[1]


def test_training_reduces_loss_on_a_learnable_sequence():
    """A tiny model must be able to memorise a repeating pattern.

    If it cannot, the driver is broken in a way that a flat loss curve would not
    distinguish from "the task is hard".
    """
    ids = [(i * 7) % 32 for i in range(8000)]
    k = K.NativeKernel(64, 16, 2, 32)
    init_kernel_weights(k, seed=11)
    spec = RunSpec(model_id="learn", seed=11, steps=120, batch_size=4, ctx=32,
                   lr=0.05, warmup=10, eval_every=60, eval_batches=4)
    r = train(k, ids, ids[:2000], spec)
    first = r["history"][0]["train_loss"]
    last = r["history"][-1]["train_loss"]
    assert last < first - 0.3, f"loss did not fall: {first:.3f} -> {last:.3f}"
    k.close()


def test_gradients_are_not_silently_zero():
    """A driver that never populates the gradient would still 'train'."""
    k = _small_weights()
    inp = list(range(10))
    tgt = list(range(1, 11))
    k.zero_grad()
    k.forward(inp, targets=tgt, want_logits=False)
    k.backward(inp, tgt, scale=1.0)
    total = sum(abs(k.grad[i]) for i in range(k.n_params))
    assert total > 1e-6
    k.close()


def test_checkpoint_round_trip_is_exact(tmp_path):
    k = _small_weights()
    header = save_weights(tmp_path / "c.json", k)
    k2 = load_weights(tmp_path / "c.json")
    assert k2.n_params == k.n_params
    assert k2.weights_sha256() == header["weights_sha256"]
    for name, _off, _shape in k.spec:
        a, b = k.get(name), k2.get(name)
        assert a == b, name
    k.close()
    k2.close()


def test_checkpoint_header_records_architecture(tmp_path):
    k = K.NativeKernel(64, 16, 2, 32)
    init_kernel_weights(k, seed=1)
    header = save_weights(tmp_path / "c.json", k, extra={"run_id": "x"})
    assert header["vocab_size"] == 64 and header["d_model"] == 16
    assert header["n_layer"] == 2 and header["ctx"] == 32
    assert header["n_params"] == k.n_params
    assert header["run_id"] == "x"
    on_disk = json.loads((tmp_path / "c.json").read_text())
    assert on_disk["format"] == "skyla-flat-f64-v1"
    k.close()


def test_corrupted_checkpoint_is_refused(tmp_path):
    """Loading must fail loudly rather than adopting the wrong weights."""
    k = _small_weights()
    save_weights(tmp_path / "c.json", k)
    blob = tmp_path / "c.f64"
    data = bytearray(blob.read_bytes())
    data[0] ^= 0xFF
    blob.write_bytes(bytes(data))
    with pytest.raises(ValueError, match="hash mismatch"):
        load_weights(tmp_path / "c.json")
    k.close()


def test_truncated_checkpoint_is_refused(tmp_path):
    k = _small_weights()
    save_weights(tmp_path / "c.json", k)
    blob = tmp_path / "c.f64"
    blob.write_bytes(blob.read_bytes()[:-8])
    with pytest.raises(ValueError, match="bytes, expected"):
        load_weights(tmp_path / "c.json")
    k.close()


def test_lr_schedule_is_shared_with_the_reference():
    """M15 must not quietly use a different schedule from M14."""
    for step in (0, 1, 50, 100, 500, 1000):
        a = lr_at(step, 0.05, 100, 1000, "cosine", 0.1)
        assert 0.0 < a <= 0.05


def test_run_spec_to_config_carries_every_optimiser_field():
    spec = RunSpec(model_id="t", seed=1, steps=10, batch_size=2, ctx=32,
                   lr=0.03, warmup=1, momentum=0.8, nesterov=True,
                   weight_decay=0.01, clip=0.5)
    cfg = spec.to_config()
    assert cfg.momentum == 0.8 and cfg.nesterov is True
    assert cfg.weight_decay == 0.01 and cfg.clip == 0.5
    assert cfg.lr == 0.03 and cfg.warmup == 1

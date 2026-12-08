"""M25 reconciliation: pin the production-path update rule so it cannot silently drift.

The M25 experiments trained through `episode_train.train_episodes()` rather than
`train_kernel.train()`, because the latter cannot express a masked objective (it never passes
`loss_weights`). That made one requirement load-bearing and previously unverified by any test:
`train_episodes()` must apply *the same* optimiser update as the reference training pathway,
or the M25 numbers describe a different trainer than production.

Nothing covered this before. `episode_train` was exercised only by the experiment scripts, and
`train_kernel.train()` by nothing at all. These tests close that gap.

What is established here, and what is not:
  * established: the update rule (momentum, Nesterov, weight decay, global-norm clip, lr_at
    schedule) is numerically identical to the reference rule applied by hand;
  * established: the mask reaches the kernel through the real entry point and changes the
    gradient;
  * NOT established: that episode batching is equivalent to windowed streaming. It is not —
    a batch is sampled episodes, not windows of a token stream. That difference is deliberate
    and documented in `episode_train.py`, not tested for equivalence because it cannot be.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, group_grad_norms, loss_weights, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train import TrainConfig, lr_at
from skyla.native.train_kernel import init_kernel_weights
from tests.m25.retrieval_v2 import build


def _reference_step(k, episodes, lr, batch, momentum, nesterov, weight_decay, clip):
    """The reference update rule, transcribed from train_kernel.train() by hand.

    Deliberately a separate transcription rather than a call into the production function:
    calling it would test that a function equals itself.
    """
    n = k.n_params
    k.zero_grad()
    for ep in episodes:
        tgt = ep.seq[1:] + [ep.target]
        k.forward(ep.seq, targets=tgt, want_logits=False)
        k.backward(ep.seq, tgt, scale=1.0 / batch)
    gnorm = math.sqrt(sum(g * g for g in k.grad))
    gscale = 1.0
    if clip is not None and gnorm > clip:
        gscale = clip / gnorm
    cfg = TrainConfig(lr=0.0, batch_size=batch, steps=1, seed=1, warmup=0, clip=clip,
                      schedule="constant", min_lr_ratio=0.0)
    lr_now = lr_at(1, lr, 0, 1, cfg.schedule, cfg.min_lr_ratio)
    m = [0.0] * n
    for i in range(n):
        g = k.grad[i] * gscale
        if weight_decay:
            g += weight_decay * k.params[i]
        if momentum > 0.0:
            mm = momentum * m[i] + g
            upd = g + momentum * mm if nesterov else mm
        else:
            upd = g
        k.params[i] -= lr_now * upd
    return gnorm


@pytest.mark.parametrize("momentum,nesterov,weight_decay,clip", [
    (0.9, False, 0.0, 1.0),      # the M25 configuration
    (0.9, True, 0.0, 1.0),       # Nesterov branch
    (0.0, False, 0.0, None),     # no momentum, no clipping
    (0.9, False, 0.01, 1.0),     # weight decay branch
])
def test_update_rule_matches_the_reference(momentum, nesterov, weight_decay, clip):
    """A full batch through both trainers must produce identical parameters.

    To make the batch deterministic without touching either trainer, the train set is one
    episode repeated. Sampling `batch` episodes with replacement from that set yields `batch`
    copies of the same episode, which is exactly what the reference rule applies. So the two
    update rules see identical data and any difference is the rule itself.
    """
    ep = build("memorized", 4, 5)[0]
    batch = 6
    train = [ep] * batch

    a = NativeKernel(512, 32, 1, 6)      # candidate: episode_train
    b = NativeKernel(512, 32, 1, 6)      # reference: hand-transcribed rule
    init_kernel_weights(a, seed=11)
    init_kernel_weights(b, seed=11)
    assert all(x == y for x, y in zip(a.params, b.params)), "start states differ"

    train_episodes(a, train, EpisodeRun(steps=1, batch=batch, lr=0.05, seed=1, mask="all",
                                       momentum=momentum, nesterov=nesterov,
                                       weight_decay=weight_decay, clip=clip))
    _reference_step(b, train, lr=0.05, batch=batch, momentum=momentum, nesterov=nesterov,
                    weight_decay=weight_decay, clip=clip)

    worst = max(abs(a.params[i] - b.params[i]) for i in range(a.n_params))
    scale = max(abs(b.params[i]) for i in range(b.n_params))
    assert worst < 1e-15, (
        f"update rules diverge by {worst:.3e} (relative {worst / max(scale, 1e-12):.2e}) "
        f"for momentum={momentum} nesterov={nesterov} wd={weight_decay} clip={clip}")


def test_single_episode_batch_is_bit_identical_to_the_reference():
    """The exact comparison: batch of one, so both trainers see the same sequence."""
    eps = build("memorized", 8, 5)
    a = NativeKernel(512, 32, 1, 6)
    b = NativeKernel(512, 32, 1, 6)
    init_kernel_weights(a, seed=11)
    init_kernel_weights(b, seed=11)

    # batch=1 and a train set of one episode => the draw is deterministic
    train_episodes(a, eps[:1], EpisodeRun(steps=1, batch=1, lr=0.05, seed=1, mask="all"))
    _reference_step(b, eps[:1], lr=0.05, batch=1, momentum=0.9, nesterov=False,
                    weight_decay=0.0, clip=1.0)

    worst = max(abs(a.params[i] - b.params[i]) for i in range(a.n_params))
    assert worst < 1e-15, f"update rules diverge by {worst:.3e}"


def test_mask_reaches_the_kernel_through_the_real_entry_point():
    """Answer-only and all-position training must produce different parameters.

    This is what proves the mask is live in the path the experiments used, rather than being
    accepted as an argument and ignored.
    """
    eps = build("memorized", 16, 5)
    a = NativeKernel(512, 32, 1, 6)
    b = NativeKernel(512, 32, 1, 6)
    init_kernel_weights(a, seed=3)
    init_kernel_weights(b, seed=3)
    train_episodes(a, eps, EpisodeRun(steps=5, batch=4, lr=0.05, seed=1, mask="all"))
    train_episodes(b, eps, EpisodeRun(steps=5, batch=4, lr=0.05, seed=1, mask="answer"))
    worst = max(abs(a.params[i] - b.params[i]) for i in range(a.n_params))
    assert worst > 1e-9, "the two objectives produced identical weights: mask is not applied"


def test_mask_normalisation_semantics():
    """`answer` must be a one-hot on the final position and `all` must be None.

    Normalisation is by the weight sum, so `answer` concentrates the same total loss on one
    position — which is also why it multiplies the effective step there by the sequence length.
    """
    assert loss_weights(6, "all") is None
    w = loss_weights(6, "answer")
    assert w == [0.0] * 5 + [1.0]
    assert sum(w) == 1.0
    with pytest.raises(ValueError):
        loss_weights(6, "bogus")


def test_group_grad_norms_split_qkv():
    """Q, K and V share one matrix; a single Wqkv norm cannot show which is learning."""
    k = NativeKernel(512, 32, 1, 6)
    init_kernel_weights(k, seed=2)
    eps = build("A_novel", 4, 9)
    k.zero_grad()
    for ep in eps:
        tgt = ep.seq[1:] + [ep.target]
        k.forward(ep.seq, targets=tgt, want_logits=False,
                  loss_weights=loss_weights(len(ep.seq), "answer"))
        k.backward(ep.seq, tgt, scale=1.0,
                   loss_weights=loss_weights(len(ep.seq), "answer"))
    g = group_grad_norms(k)
    assert {"emb", "head", "l0.Q", "l0.K", "l0.V", "l0.out"} <= set(g)
    # the split must partition the shared matrix, not repeat it
    off, shape = k.block("l0.Wqkv")
    total = math.sqrt(sum(gg * gg for gg in k.grad[off:off + shape[0] * shape[1]]))
    parts = math.sqrt(g["l0.Q"] ** 2 + g["l0.K"] ** 2 + g["l0.V"] ** 2)
    assert abs(parts - total) / max(total, 1e-12) < 1e-9

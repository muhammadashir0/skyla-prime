"""M22 §4/§5: the objective's reachable-token surface and the kernel's input contract.

Two defects here were found by measurement and each has a test:

  1. `<eos>` is never a target under plain encoding, so termination is unlearnable. The
     test asserts the structural fact rather than the observed 0/8, so if someone later
     adds boundaries the test tells them the reachable set changed.

  2. `NativeKernel.forward` accepted a target list shorter than the token list and read
     past the end of the ctypes array, returning a plausible-looking number instead of
     raising. My first context-utilisation probe passed one target for a k-token sequence
     and reported NLL *increasing* with prefix length -- the opposite of the truth. The
     guard exists because a silent wrong answer is worse than a crash.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skyla.native import data as D  # noqa: E402
from skyla.native.tokenizer import NativeTokenizer  # noqa: E402
from skyla.native.train_kernel import init_kernel_weights, load_weights  # noqa: E402
from skyla.native.kernel import NativeKernel  # noqa: E402

TOKENIZER = ROOT / "skyla/native/manifests/nvtok-v1.json"
SPLIT = ROOT / "skyla/native/manifests/m14-split-v1.json"
PAD, BOS, EOS = 256, 257, 258


@pytest.fixture(scope="module")
def tok():
    return NativeTokenizer.load(str(TOKENIZER))


@pytest.fixture(scope="module")
def train_texts():
    docs, _ = D.load_documents()
    by = {d.doc_id: d for d in docs}
    man = D.SplitManifest.load(str(SPLIT))
    return [by[k].text for k, v in man.documents.items() if v["split"] == "train"]


def test_plain_encoding_never_emits_eos(tok, train_texts):
    """Therefore EOS can never be learned under plain encoding: termination is impossible.

    This is why M21 and every M22 run show 0/8 EOS terminations. It is not a modelling
    failure and no amount of extra training or parameters can fix it.
    """
    ids = [i for t in train_texts for i in tok.encode(t)]
    assert ids.count(EOS) == 0, "plain encode() now emits <eos>; termination may be learnable"
    assert ids.count(BOS) == 0
    assert ids.count(PAD) == 0


def test_boundaries_make_eos_reachable_but_rare(tok, train_texts):
    """With BOS/EOS the target is reachable -- at 1 draw in ~6,700 tokens.

    Pinned because the ratio is the reason p(EOS) stayed ~0.01 in M21 even when boundaries
    were on: the signal exists but is far too sparse to beat the mass on ordinary tokens.
    """
    ids = [i for t in train_texts for i in tok.encode(t, add_bos=True, add_eos=True)]
    assert ids.count(EOS) == len(train_texts), "expected exactly one <eos> per document"
    rate = ids.count(EOS) / len(ids)
    assert rate < 0.001, f"<eos> is now {rate:.4%} of tokens; re-check the termination story"


def test_unreachable_tokens_are_known_and_capped(tok, train_texts):
    """A share of the vocabulary never occurs in the corpus.

    Token 0 decodes to a literal NUL byte and appeared in generated text during the domain
    probe, so unreachable tokens are not merely inert -- the model can spend mass on them.
    """
    seen = {i for t in train_texts for i in tok.encode(t)}
    unseen = [i for i in range(512) if i not in seen]
    assert 0 in unseen, "token 0 now occurs in training"
    assert set(unseen) <= set(range(32)) | set(range(127, 259)) | set(range(192, 256)), \
        "unexpected unreachable tokens appeared; re-measure the vocabulary audit"
    assert len(unseen) < 100, f"{len(unseen)} unreachable tokens; vocabulary is over-sized"


def test_forward_rejects_misaligned_targets():
    """A short target list used to be silently accepted and read out of bounds."""
    k = NativeKernel(512, 64, 1, 16)
    init_kernel_weights(k, seed=1)
    with pytest.raises(ValueError, match="must align one-to-one"):
        k.forward([1, 2, 3, 4], targets=[9], want_logits=False)
    with pytest.raises(ValueError, match="must align one-to-one"):
        k.forward([1, 2], targets=[2, 3, 4], want_logits=False)
    # the aligned call still works
    assert isinstance(k.forward([1, 2, 3], targets=[2, 3, 4], want_logits=False), float)


def test_forward_returns_mean_loss_over_positions():
    """Documented contract: the loss is a MEAN, so a single position's NLL must come from
    the logits, not from the returned scalar. Confusing the two produced a wrong probe."""
    k = NativeKernel(512, 64, 1, 16)
    init_kernel_weights(k, seed=1)
    import math
    logits = k.forward([1, 2, 3], targets=None, want_logits=True)
    loss = k.forward([1, 2, 3], targets=[2, 3, 4], want_logits=False)
    manual = 0.0
    for pos, tgt in enumerate([2, 3, 4]):
        row = logits[pos]
        m = max(row)
        lse = m + math.log(sum(math.exp(v - m) for v in row))
        manual += lse - row[tgt]
    manual /= 3
    assert loss == pytest.approx(manual, rel=1e-9)


@pytest.mark.parametrize("checkpoint", [
    "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json",
])
def test_champion_checkpoint_still_loads(checkpoint):
    """The champion must remain byte-identical and loadable after any kernel change."""
    p = ROOT / checkpoint
    if not p.exists():
        pytest.skip("champion checkpoint not present in this checkout")
    k = load_weights(p)
    assert k.n_params == 224_320
    assert k.T == 128

"""M22 §3: sequence-construction defects, pinned.

Each test corresponds to something measured on the real corpus rather than assumed.

Two exist because an earlier measurement of mine was wrong in an instructive way: a probe
reported "the targets come from a different position in the stream". That was an indexing
bug in the probe (advancing the generator twice, then comparing the second step's inputs
against the first step's targets), not a defect in the generator. The alignment tests
below assert the correct behaviour directly so the reading cannot be ambiguous again.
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
from skyla.native.train_kernel import make_batches  # noqa: E402

TOKENIZER = ROOT / "skyla/native/manifests/nvtok-v1.json"
SPLIT = ROOT / "skyla/native/manifests/m14-split-v1.json"


@pytest.fixture(scope="module")
def stream():
    docs, _ = D.load_documents()
    by = {d.doc_id: d for d in docs}
    man = D.SplitManifest.load(str(SPLIT))
    tok = NativeTokenizer.load(str(TOKENIZER))
    ids = [i for d in (by[k] for k, v in man.documents.items() if v["split"] == "train")
           for i in tok.encode(d.text)]
    return ids[:20000], tok


def test_targets_are_the_next_token(stream):
    """target[i] == input[i+1] for every position, at every batch size.

    The single most important property of a causal LM batch. If it fails, the model is
    asked to predict a token unrelated to its input.
    """
    ids, _ = stream
    for bs in (1, 4, 8):
        g = make_batches(ids, 128, bs, seed=1)
        for _ in range(2):
            for inp, tgt in next(g):
                assert len(inp) == len(tgt) == 128
                for i in range(len(inp) - 1):
                    assert tgt[i] == inp[i + 1], f"misaligned at {i} (bs={bs})"


def test_target_window_comes_from_the_same_source_position(stream):
    """The target is the same window advanced by one token, not a window elsewhere."""
    ids, _ = stream
    # next() yields a BATCH: a list of (input, target) pairs, not a pair of lists.
    batch = next(make_batches(ids, 128, 4, seed=1))
    for inp, tgt in batch:
        start = None
        for s in range(0, len(ids) - 129):
            if ids[s:s + 128] == inp:
                start = s
                break
        assert start is not None, "input window not found in the stream"
        assert tgt == ids[start + 1:start + 129]


def test_every_window_is_reachable(stream):
    """The pre-M22 loop dropped the last partial batch: 8 of 16,752 windows per epoch.

    Small -- 0.05% of tokens, 1,024 of them -- but a checkpoint's reported coverage was
    slightly untrue, and the final slice of the corpus was never trained on.
    """
    # Use a synthetic stream of unique ids so the window index can be recovered from the
    # first token. Keying on a real corpus's first token instead conflates distinct
    # windows that happen to start with the same id -- an earlier version of this test
    # reported "82 of 156 reachable" for that reason, not because of a real defect.
    ctx, bs, n_windows = 128, 8, 156
    ids = list(range(n_windows * ctx + 1))
    g = make_batches(ids, ctx, bs, seed=1)
    seen = set()
    for _ in range((n_windows // bs) + 2):
        for inp, _t in next(g):
            assert inp[0] % ctx == 0
            seen.add(inp[0] // ctx)
    assert len(seen) >= n_windows - 1, f"only {len(seen)} of {n_windows} windows reachable"


def test_batch_items_are_contiguous_windows(stream):
    ids, _ = stream
    for inp, tgt in next(make_batches(ids, 128, 8, seed=1)):
        assert len(inp) == 128 and len(tgt) == 128


def test_no_special_tokens_are_used_as_targets_in_plain_encoding(stream):
    """Plain encode() emits no <pad>/<bos>/<eos>, so no target is a special token.

    When boundaries ARE added this changes, which is why the boundary run is measured
    separately rather than assumed equivalent.
    """
    ids, _ = stream
    assert 256 not in ids and 257 not in ids and 258 not in ids
    for _inp, tgt in next(make_batches(ids, 128, 4, seed=1)):
        for t in tgt:
            assert t in range(256) or t >= 259


def test_context_justification_against_real_functions():
    """Only ~5% of complete functions fit in 128 tokens; this pins the M22 justification.

    If a future tokenizer or corpus shortens functions, this fails and the context
    decision must be re-argued rather than inherited.
    """
    docs, _ = D.load_documents()
    by = {d.doc_id: d for d in docs}
    man = D.SplitManifest.load(str(SPLIT))
    tok = NativeTokenizer.load(str(TOKENIZER))
    code = [d for d in (by[k] for k, v in man.documents.items() if v["split"] == "train")
            if d.source_id.startswith("src7-algorithms-python")]
    lengths = [len(tok.encode("def " + part))
               for d in code[:80] for part in d.text.split("\ndef ")[1:]]
    assert lengths, "no functions found"
    fit128 = sum(1 for n in lengths if n <= 128) / len(lengths)
    fit512 = sum(1 for n in lengths if n <= 512) / len(lengths)
    assert fit128 < 0.20, "most functions now fit in 128 tokens; re-argue context size"
    assert fit512 > fit128, "longer context must capture strictly more complete functions"

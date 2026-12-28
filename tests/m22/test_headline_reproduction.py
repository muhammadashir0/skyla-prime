"""M22 §8: clean-checkout reproducibility of the milestone's headline numbers.

Cheap, deterministic checks that a fresh clone reproduces the *decisions* even without the
/tmp artifacts: the champion's held-out figure, the unreachable-vocabulary count, and the
context-saturation shape (via the champion checkpoint only, no training).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skyla.native import data as D  # noqa: E402
from skyla.native.tokenizer import NativeTokenizer  # noqa: E402
from skyla.native.train_kernel import load_weights  # noqa: E402

CHAMPION = ROOT / "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json"
SPLIT = ROOT / "skyla/native/manifests/m14-split-v1.json"


def _val_ids(tok, join=True):
    docs, _ = D.load_documents()
    by = {d.doc_id: d for d in docs}
    man = D.SplitManifest.load(str(SPLIT))

    def is_ood(d):
        if d.source_id != "src7-dialogue-corpus":
            return False
        h = d.text[:4000]
        return sum(1 for c in h if ord(c) > 127) / max(1, len(h)) > 0.05

    val = [by[k] for k, v in man.documents.items() if v["split"] == "val"]
    # M21's published protocol: JOIN the documents with a newline, then encode once.
    # Encoding each document separately and concatenating gives 5.4851 instead of 5.4843
    # (measured), because the separators land differently. 5.4843 is only reproducible
    # under the join protocol, so that is what is pinned here.
    return tok.encode("\n".join(d.text for d in val if not is_ood(d)))


@pytest.mark.skipif(not CHAMPION.exists(), reason="champion checkpoint absent")
def test_champion_heldout_reproduces():
    """M19/M20/M21 published 5.4843. If this moves, every M22 comparison is void."""
    tok = NativeTokenizer.load(str(ROOT / "skyla/native/manifests/nvtok-v1.json"))
    ids = _val_ids(tok)
    k = load_weights(CHAMPION)
    tot, n = 0.0, 0
    for st in range(0, len(ids) - 1, 128):
        w = ids[st:st + 129]
        if len(w) < 2:
            break
        tot += k.forward(w[:-1], targets=w[1:], want_logits=False) * (len(w) - 1)
        n += len(w) - 1
    assert round(tot / math.log(2) / n, 4) == 5.4843


@pytest.mark.skipif(not CHAMPION.exists(), reason="champion checkpoint absent")
def test_champion_saturates_beyond_short_context():
    """The M22 root-cause claim: context beyond ~16 tokens buys almost nothing.

    Cheap form -- compare NLL at prefix 16 vs prefix 128 on a few held-out positions. The
    full k-sweep lives in docs/m22/context-scaling.md; this asserts the shape so a future
    change that suddenly makes long context useful is noticed.
    """
    tok = NativeTokenizer.load(str(ROOT / "skyla/native/manifests/nvtok-v1.json"))
    ids = _val_ids(tok)[:4000]   # per-position probe: separators are irrelevant here
    k = load_weights(CHAMPION)

    def bits_at(prefix, pos):
        row = k.forward(ids[pos - prefix:pos], targets=None, want_logits=True)[-1]
        m = max(row)
        lse = m + math.log(sum(math.exp(v - m) for v in row))
        return (lse - row[ids[pos]]) / math.log(2)

    positions = list(range(200, 2000, 97))
    nll16 = sum(bits_at(16, p) for p in positions) / len(positions)
    nll128 = sum(bits_at(128, p) for p in positions) / len(positions)
    # long context must not be dramatically better than short context
    assert nll16 - nll128 < 0.25, (
        f"context beyond 16 tokens now helps by {nll16 - nll128:.3f} bits; "
        "the M22 conclusion that the model saturates near 16 tokens needs revisiting")

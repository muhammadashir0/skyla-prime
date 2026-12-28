"""M21: regression tests for defects found in the training-to-generation path.

Each test pins a specific measured fact about the corpus and tokenizer. They are cheap
(no training) and they exist because every one of these was invisible until something
else failed far downstream.

Several tests assert the *current limitation* rather than pretending it does not exist,
so that when someone fixes the architecture they fail and force a re-measurement instead
of inheriting a stale claim.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skyla.native import data as D  # noqa: E402
from skyla.native.tokenizer import NativeTokenizer  # noqa: E402

TOKENIZER = ROOT / "skyla/native/manifests/nvtok-v1.json"
SPLIT = ROOT / "skyla/native/manifests/m14-split-v1.json"
CHAMPION = ROOT / "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json"


@pytest.fixture(scope="module")
def corpus():
    docs, fp = D.load_documents()
    by = {d.doc_id: d for d in docs}
    man = D.SplitManifest.load(str(SPLIT))
    tok = NativeTokenizer.load(str(TOKENIZER))
    return {
        "fp": fp,
        "train": [by[k] for k, v in man.documents.items() if v["split"] == "train"],
        "val": [by[k] for k, v in man.documents.items() if v["split"] == "val"],
        "test": [by[k] for k, v in man.documents.items() if v["split"] == "test"],
        "tok": tok,
    }


# ------------------------------------------------------- corpus integrity
def test_corpus_fingerprint_is_the_pinned_one(corpus):
    """If this changes, every checkpoint in the repository was trained on other bytes."""
    assert corpus["fp"] == "1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189"


def test_split_sizes_are_unchanged(corpus):
    assert (len(corpus["train"]), len(corpus["val"]), len(corpus["test"])) == (319, 79, 53)


def test_splits_are_disjoint(corpus):
    ids = {n: {d.doc_id for d in corpus[n]} for n in ("train", "val", "test")}
    assert not ids["train"] & ids["val"]
    assert not ids["train"] & ids["test"]
    assert not ids["val"] & ids["test"]


# --------------------------------------------- the boundary defect (M21)
def test_training_text_contains_no_special_tokens_by_default(corpus):
    """The defect: `encode()` defaults add_bos/add_eos to False.

    Measured: zero occurrences of <bos>/<eos>/<pad> in 2,144,294 training tokens. The
    engine stops on EOS but the corpus never supplies one, so EOS cannot be learned and
    generation cannot end naturally (0/8 prompts ended on EOS at every checkpoint).

    Written so that FIXING the trainer makes it fail -- deliberately, so the fix must
    arrive with a new measurement rather than silently flipping a test.
    """
    tok = corpus["tok"]
    ids = tok.encode("\n".join(d.text for d in corpus["train"][:60]))
    assert 256 not in ids and 257 not in ids and 258 not in ids


def test_encode_can_emit_boundaries_when_asked(corpus):
    """The capability exists; training simply never used it."""
    tok = corpus["tok"]
    plain = tok.encode("hello")
    bounded = tok.encode("hello", add_bos=True, add_eos=True)
    assert bounded[0] == 257 and bounded[-1] == 258
    assert len(bounded) == len(plain) + 2


def test_special_tokens_decode_to_nothing(corpus):
    """Invisible in text, so a leaked special token looks like a short answer rather
    than an error. The engine stops on them instead of emitting them."""
    tok = corpus["tok"]
    for sid in (256, 257, 258):
        assert tok.decode([sid]) == ""


# ------------------------------------------- vocabulary coverage of the data
def test_most_of_the_vocabulary_is_reachable_as_a_target(corpus):
    """77 of 512 ids never occur in training. The head is what matters, but a target
    distribution with 435 usable classes is a fact worth pinning."""
    tok = corpus["tok"]
    used = {i for d in corpus["train"] for i in tok.encode(d.text)}
    assert 420 <= len(used) <= tok.vocab_size, f"{len(used)} of {tok.vocab_size} ids used"


# --------------------------------------------------- the current limitation
def test_parameter_count_and_shape_are_pinned():
    """224,320 parameters: d_model 64, 3 layers, context 128, vocabulary 512."""
    hdr = json.loads(CHAMPION.read_text())
    assert hdr["n_params"] == 224_320
    assert (hdr["d_model"], hdr["n_layer"], hdr["ctx"]) == (64, 3, 128)


def test_baseline_record_exists_and_is_internally_consistent():
    p = ROOT / "docs/m21/M21_BASELINE_REPRODUCTION.json"
    if not p.exists():
        pytest.skip("baseline record not present")
    rec = json.loads(p.read_text())
    assert rec["champion"]["sha_ok"] is True
    assert rec["tokenizer_ok"] is True
    assert rec["split"]["train"]["docs"] == 319

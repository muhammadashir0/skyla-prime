"""Document-aware windows and reproducible order.

Two defects are covered. First, a window that straddles two concatenated
documents trains on a boundary that does not exist in the data. Second, a
shuffle that depends on `random` is reproducible only within a CPython version,
which is not the same thing as reproducible.
"""
from __future__ import annotations

import pytest

from skyla.data import batching


def _docs():
    return [("a", list(range(0, 40))), ("b", list(range(100, 110))),
            ("c", list(range(200, 260)))]


def test_windows_never_cross_a_document_boundary():
    b = batching.DocumentAwareBatcher(_docs(), block_size=8)
    for w in b._windows:
        allowed = dict(_docs())[w.doc_id]
        assert w.ids == allowed[w.start:w.start + 9]
        assert set(w.ids) <= set(allowed)


def test_window_length_is_block_plus_one():
    b = batching.DocumentAwareBatcher(_docs(), block_size=8)
    assert all(len(w) == 9 for w in b._windows)


def test_short_documents_are_skipped_not_padded():
    b = batching.DocumentAwareBatcher(
        [("long", list(range(30))), ("tiny", [1, 2, 3])], block_size=8)
    assert b.skipped_short == ["tiny"]
    assert "tiny" not in b.documents_represented()


def test_padding_never_introduces_synthetic_tokens():
    b = batching.DocumentAwareBatcher([("t", [1, 2, 3])], block_size=8)
    assert b.n_windows == 0
    assert b.tokens_covered() == 0


def test_same_seed_same_order():
    a = batching.DocumentAwareBatcher(_docs(), block_size=8, seed=1337)
    b = batching.DocumentAwareBatcher(_docs(), block_size=8, seed=1337)
    assert a.fingerprint() == b.fingerprint()
    assert [w.start for w in a._windows] == [w.start for w in b._windows]


def test_different_seed_different_order():
    a = batching.DocumentAwareBatcher(_docs(), block_size=8, seed=1)
    b = batching.DocumentAwareBatcher(_docs(), block_size=8, seed=2)
    assert a.fingerprint() != b.fingerprint()


def test_coverage_is_reported_not_assumed():
    docs = _docs()
    b = batching.DocumentAwareBatcher(docs, block_size=8)
    cov = b.coverage(docs)
    assert 0.0 < cov < 1.0
    assert cov == pytest.approx(b.tokens_covered() /
                                sum(len(x) for _, x in docs), abs=1e-3)


def test_batches_are_bounded_by_batch_size():
    b = batching.DocumentAwareBatcher(_docs(), block_size=8)
    sizes = [len(x) for x in b.batches(2, steps=4)]
    assert sizes == [2, 2, 2, 2]


def test_step_count_is_exact():
    b = batching.DocumentAwareBatcher(_docs(), block_size=8)
    steps = 50
    assert sum(1 for _ in b.batches(3, steps=steps)) == steps


def test_second_epoch_is_not_a_replay():
    b = batching.DocumentAwareBatcher(_docs(), block_size=8, seed=1337)
    all_batches = list(b.batches(2, steps=b.n_windows * 2))
    first = [w.start for batch in all_batches[:b.n_windows // 2] for w in batch]
    second = [w.start for batch in all_batches[b.n_windows // 2:] for w in batch]
    assert first != second, "a reshuffle that reproduces the first epoch is not one"


def test_update_count_matches_the_declared_steps():
    """The defect this encodes: a cosine schedule ending at lr=0 applied a
    zero update on the final step, so 60 steps produced 59 real updates."""
    b = batching.DocumentAwareBatcher(_docs(), block_size=8)
    assert b.update_count(4, 60) == 60


def test_batcher_fingerprint_is_stable_across_processes():
    import subprocess, sys
    code = ("import sys; sys.path.insert(0,'.');"
            "from skyla.data import batching;"
            "d=[('a',list(range(40))),('b',list(range(100,110)))];"
            "print(batching.DocumentAwareBatcher(d, block_size=8, seed=7).fingerprint())")
    a = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, cwd=".").stdout.strip()
    b = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, cwd=".").stdout.strip()
    assert a == b and len(a) == 64


def test_invalid_arguments_are_refused():
    with pytest.raises(ValueError):
        batching.DocumentAwareBatcher(_docs(), block_size=0)
    b = batching.DocumentAwareBatcher(_docs(), block_size=8)
    with pytest.raises(ValueError):
        list(b.batches(0))

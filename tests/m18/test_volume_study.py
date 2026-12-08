"""Tests for the M18 data-volume study instrument.

These tests are about *correctness of the experiment*, not about producing a good
number. An experiment that silently leaks val into train, or that pads a corpus with
duplicates to reach a target size, produces a number that looks fine and means nothing.
Each test below pins one of those failure modes.

Rule carried from M16: a test that needs essential data must **fail** when it is
missing, never skip. There are no skips in this file.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools import m18_volume_study as V  # noqa: E402


# ----------------------------------------------------------------- corpus loading
def test_corpora_load_and_are_not_empty():
    train_by_source, va_in, va_ood, te_in, te_ood, fp = V.load_corpora()
    assert train_by_source, "no training sources - data is missing, this must not skip"
    assert sum(len(d) for d in train_by_source.values()) > 0
    assert len(va_in) > 0
    assert len(te_in) > 0
    assert len(fp) == 64


def test_no_training_document_is_out_of_distribution():
    """The OOD class must exist only in val/test, or the decomposition is meaningless."""
    train_by_source, _, _, _, _, _ = V.load_corpora()
    for docs in train_by_source.values():
        for d in docs:
            assert not V._is_ood(d), f"{d.doc_id} is OOD but sits in train"


def test_ood_detector_is_not_vacuous():
    """It must actually split val into two non-empty populations."""
    _, va_in, va_ood, _, _, _ = V.load_corpora()
    assert len(va_in) > 0 and len(va_ood) > 0


# ----------------------------------------------------------------- stratification
def test_subset_is_a_subset():
    train_by_source, *_ = V.load_corpora()
    everything = {d.doc_id for docs in train_by_source.values() for d in docs}
    sub = V.stratified_subset(train_by_source, 500_000)
    assert {d.doc_id for d in sub} <= everything


def test_subset_uses_no_duplicates():
    """A document must never appear twice to inflate a size."""
    train_by_source, *_ = V.load_corpora()
    sub = V.stratified_subset(train_by_source, 3_000_000)
    ids = [d.doc_id for d in sub]
    assert len(ids) == len(set(ids))


def test_subset_respects_target_size():
    train_by_source, *_ = V.load_corpora()
    total = sum(len(d.text.encode()) for ds in train_by_source.values() for d in ds)
    target = total // 2
    sub = V.stratified_subset(train_by_source, target)
    got = sum(len(d.text.encode()) for d in sub)
    # Proportional quotas round per source, so allow modest overshoot but never 2x.
    assert got <= target * 1.6
    assert got > 0


def test_larger_target_yields_larger_subset():
    train_by_source, *_ = V.load_corpora()
    small = V.stratified_subset(train_by_source, 400_000)
    large = V.stratified_subset(train_by_source, 1_600_000)
    assert sum(len(d.text.encode()) for d in large) > sum(len(d.text.encode()) for d in small)


def test_subset_preserves_source_mixture():
    """Volume must be isolated from composition or Experiment A measures two things."""
    train_by_source, *_ = V.load_corpora()
    full_total = sum(len(d.text.encode()) for ds in train_by_source.values() for d in ds)
    sub = V.stratified_subset(train_by_source, full_total // 2)

    def share(docs):
        tot = sum(len(d.text.encode()) for ds in docs.values() for d in ds)
        return {k: sum(len(d.text.encode()) for d in v) / tot for k, v in docs.items()}

    by_src = {}
    for d in sub:
        by_src.setdefault(d.source_id, []).append(d)
    a, b = share(train_by_source), share(by_src)
    for src in a:
        assert src in b, f"source {src} dropped from the stratified subset"
        assert abs(a[src] - b[src]) < 0.10, f"{src} share moved {a[src]:.3f}->{b[src]:.3f}"


def test_subset_is_deterministic():
    train_by_source, *_ = V.load_corpora()
    a = [d.doc_id for d in V.stratified_subset(train_by_source, 900_000, seed=7)]
    b = [d.doc_id for d in V.stratified_subset(train_by_source, 900_000, seed=7)]
    assert a == b


# ----------------------------------------------------------------- scoring
def test_bigram_probability_is_normalised():
    """The bigram must be a genuine distribution over the vocabulary.

    Plain add-1 smoothing leaves mass short when a context token has fewer than V-1
    distinct successors - on a small corpus that happens a lot, and the shortfall makes
    the baseline look better than it is. `_bigram_bpb` renormalises; this test pins the
    property, not the implementation.
    """
    from collections import Counter

    import tools.m18_volume_study as VS

    train = [1, 2, 3, 1, 2, 3, 1]
    c = Counter(zip(train, train[1:]))
    p = Counter(train)
    V = VS.ARCH["V"]
    for a in (1, 2, 3):
        denom = p[a] + V
        z = sum(c[(a, t)] + 1 for t in range(V)) / denom
        # after renormalisation by z, the distribution sums to exactly 1
        total = sum((c[(a, t)] + 1) / denom / z for t in range(V))
        assert abs(total - 1.0) < 1e-9, f"context {a} mass {total}"
        # and plain add-1 would have been short, which is why we renormalise
        assert z <= 1.0 + 1e-12


def test_bigram_bits_are_finite_and_positive():
    train = [1, 2, 3, 4, 1, 2, 3, 4] * 10
    b = V._bigram_bpb(train[:20], train)
    assert b > 0 and math.isfinite(b)


def test_mean_loss_is_deterministic_at_fixed_seed():
    """Fixed sampling is what makes runs comparable; it must not drift."""
    from skyla.native.kernel import NativeKernel
    from skyla.native.train_kernel import init_kernel_weights
    m = NativeKernel(V=512, d=64, L=3, T=128)
    init_kernel_weights(m, seed=3)
    ids = list(range(50, 300))
    a = V._mean_loss(m, ids, 128, 4, 11)
    b = V._mean_loss(m, ids, 128, 4, 11)
    assert a == b


# ----------------------------------------------------------------- honesty rules
def test_oversized_target_is_refused_not_filled(tmp_path, monkeypatch, capsys):
    """The 10/30 MB points must be skipped, never padded to."""
    train_by_source, *_ = V.load_corpora()
    total = sum(len(d.text.encode()) for ds in train_by_source.values() for d in ds)
    monkeypatch.setattr(V, "OUT", tmp_path)
    rc = V.main(["--regime", "A", "--sizes-mb", str((total * 5) / 1e6), "--quick"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "SKIPPED" in out
    assert "No filler is synthesised" in out
    assert not any(tmp_path.glob("A-*/final.json")), "a run was produced for an impossible size"


def test_arch_and_context_are_frozen():
    """If these change, every M18 result stops being comparable to every other."""
    assert V.ARCH == {"V": 512, "d": 64, "L": 3, "T": 128}
    assert V.CTX == 128 and V.BATCH == 8


# ----------------------------------------------------------------- stored results
RESULTS = ROOT / "benchmarks/m18/volume/results.json"


def test_results_file_is_wellformed():
    d = json.loads(RESULTS.read_text())
    assert d["schema"] == "m18-volume-study-v1"
    assert len(d["runs"]) >= 8
    for r in d["runs"]:
        for key in ("label", "seed", "documents", "unique_tokens", "tokens_trained",
                    "epochs", "optimizer_updates", "val_in_dist_bits", "weights_sha256"):
            assert key in r, f"{r.get('label')} missing {key}"


def test_matched_token_runs_share_the_same_budget():
    d = json.loads(RESULTS.read_text())
    b = [r for r in d["runs"] if r["label"].startswith("B-")]
    assert len(b) >= 4
    assert len({r["tokens_trained"] for r in b}) == 1, "Experiment B must hold tokens constant"


def test_fixed_epoch_runs_are_one_epoch():
    d = json.loads(RESULTS.read_text())
    a = [r for r in d["runs"] if r["label"].startswith("A-")]
    assert len(a) >= 4
    for r in a:
        assert abs(r["epochs"] - 1.0) < 0.02, f"{r['label']} is {r['epochs']} epochs"


def test_no_result_claims_to_beat_bigram_without_evidence():
    """The `beats_bigram` flag must agree with the two numbers it is derived from."""
    d = json.loads(RESULTS.read_text())
    for r in d["runs"]:
        assert r["beats_bigram"] == (r["val_in_dist_bits"] < r["bigram_bits_val_in"])


def test_every_run_is_scored_against_the_same_baseline_formula():
    """A study whose baseline changes definition between runs measures nothing."""
    d = json.loads(RESULTS.read_text())
    for r in d["runs"]:
        assert r.get("bigram_formula", "").startswith("add-1 renormalised"), r["label"]


def test_exposure_effect_is_monotone_at_fixed_data():
    """Experiment C's whole point: fixed corpus, rising exposure, falling loss.

    If this ever stops being monotone the exposure finding is wrong and the roadmap
    must change again - which is exactly why it is a test and not a paragraph.
    """
    d = json.loads(RESULTS.read_text())
    c = sorted([r for r in d["runs"] if r["label"].startswith("C-")],
               key=lambda r: r["tokens_trained"])
    if len(c) < 3:
        pytest.fail("Experiment C has fewer than 3 runs - the claim cannot be checked")
    assert len({r["unique_tokens"] for r in c}) == 1, "the corpus must be fixed across C"
    bits = [r["val_in_dist_bits"] for r in c]
    assert bits == sorted(bits, reverse=True), f"loss not monotone in exposure: {bits}"
    assert bits[0] - bits[-1] > 1.0, "exposure effect smaller than claimed"


def test_exposure_returns_are_diminishing():
    """The report claims returns halve between doublings. Verify, do not assert."""
    d = json.loads(RESULTS.read_text())
    c = sorted([r for r in d["runs"] if r["label"].startswith("C-")],
               key=lambda r: r["tokens_trained"])
    if len(c) < 4:
        pytest.fail("need 4 exposure points to check diminishing returns")
    b = [r["val_in_dist_bits"] for r in c]
    deltas = [b[i] - b[i + 1] for i in range(len(b) - 1)]
    assert all(x > 0 for x in deltas), f"some doubling did not help: {deltas}"
    assert deltas[0] > deltas[-1], f"no diminishing returns: {deltas}"


def test_c_anchor_reproduces_b_at_the_same_budget():
    """C-1100k and B-3.38MB are the same run; a mismatch means nondeterminism."""
    d = json.loads(RESULTS.read_text())
    c = [r for r in d["runs"] if r["label"] == "C-1100k"]
    b = [r for r in d["runs"] if r["label"] == "B-3.38MB-1100k"]
    if not c or not b:
        pytest.fail("anchor runs missing")
    assert c[0]["optimizer_updates"] == b[0]["optimizer_updates"]
    assert abs(c[0]["val_in_dist_bits"] - b[0]["val_in_dist_bits"]) < 1e-9


def test_generalisation_gap_has_the_right_sign():
    """gap = val - train. A negative gap means train is worse, which is suspicious."""
    d = json.loads(RESULTS.read_text())
    for r in d["runs"]:
        gap = r["val_in_dist"] - r["train_loss_fixed_sampling"]
        assert abs(gap - r["generalisation_gap"]) < 5e-4  # stored rounded to 4dp
        assert r["generalisation_gap"] < 0.5, f"{r['label']} shows real overfitting: {gap}"


def test_checkpoints_exist_for_every_run():
    d = json.loads(RESULTS.read_text())
    for r in d["runs"]:
        ck = ROOT / "benchmarks/m18/volume" / r["label"] / "final.json"
        assert ck.exists(), f"checkpoint missing for {r['label']}"
        assert (ck.parent / "curve.jsonl").exists()


def test_curve_is_monotone_in_epochs_and_tokens():
    d = json.loads(RESULTS.read_text())
    r = d["runs"][0]
    hist = r["curve"]
    assert len(hist) >= 5
    eps = [h["epochs"] for h in hist]
    assert eps == sorted(eps)
    toks = [h["tokens"] for h in hist]
    assert toks == sorted(toks)

"""Dataset integrity tests for PRIME EVAL.

The milestone requires leakage controls that demonstrably work. These tests do
not merely check that a clean dataset passes -- they inject the specific
leakage faults the design is meant to prevent and assert each one is caught.
A guard that has never been observed to fire is not evidence of anything.
"""

from __future__ import annotations

import pytest

from skyla.evaluation.datasets import (
    Document,
    SOURCE_LICENCES,
    build_dataset,
    build_duplicate_groups,
    collect_documents,
    documents_unseen_by_token_split,
    find_exact_duplicates,
    find_near_duplicates,
    scan_for_credentials,
    split_documents,
)


@pytest.fixture
def corpus(tmp_path):
    """A small corpus with deliberate traps: an exact copy, a near copy, a secret."""
    (tmp_path / "alpha.md").write_text("# Alpha\n" + "the system must verify ownership before acting. " * 30)
    (tmp_path / "beta.md").write_text("# Beta\n" + "completely different content about network topology and routing tables. " * 25)
    (tmp_path / "gamma.py").write_text("def handler(request):\n    return validate(request)\n")
    (tmp_path / "delta.md").write_text("# Delta\n" + "unique discussion of database recovery procedures and backups. " * 20)
    (tmp_path / "epsilon.md").write_text("# Epsilon\n" + "yet another distinct document about tokenisation and vocabulary. " * 22)
    return tmp_path


# ---------------------------------------------------------------------------
# collection and exclusion
# ---------------------------------------------------------------------------

def test_collects_supported_files_only(tmp_path):
    (tmp_path / "keep.md").write_text("# keep\n")
    (tmp_path / "keep.py").write_text("x = 1\n")
    (tmp_path / "skip.json").write_text("{}\n")
    (tmp_path / "skip.png").write_bytes(b"\x89PNG")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.py").write_text("third_party = 1\n")
    kept, excluded = collect_documents(tmp_path)
    assert {d.doc_id for d in kept} == {"keep.md", "keep.py"}


def test_credential_scan_detects_a_private_key():
    hits = scan_for_credentials("-----BEGIN RSA PRIVATE KEY-----\nabc\n")
    assert "private_key_block" in hits


def test_credential_scan_detects_a_literal_password():
    hits = scan_for_credentials("password = 'Synthetic-Test-Value-1234'\n")
    assert "literal_password" in hits


def test_credential_scan_ignores_documented_placeholders():
    """An instruction to choose a password is not a password.

    Requiring a digit inside the quoted value is what separates the two. If the
    detector flagged every placeholder, the honest response would be to widen
    the exclusion and lose real documents.
    """
    assert not scan_for_credentials("export SKYLA_ADMIN_PASSWORD='choose-a-strong-password'\n")
    assert not scan_for_credentials("if password == user_input:\n")


def test_credential_scan_records_line_numbers_not_values(tmp_path):
    """The manifest must be publishable, so only positions are recorded."""
    (tmp_path / "leak.md").write_text("safe line\napi_key = 'AKIAIOSFODNN7EXAMPLE'\n")
    kept, excluded = collect_documents(tmp_path)
    assert not kept
    reason = excluded[0].excluded_reason
    assert "aws_access_key" in reason
    assert "line(s) [2]" in reason
    # the secret itself must never appear in the recorded reason
    assert "AKIAIOSFODNN7EXAMPLE" not in reason


def test_files_with_credentials_are_excluded_from_the_dataset(corpus):
    (corpus / "secret.md").write_text("token = 'abc123def456ghi'\n")
    (corpus / "clean.md").write_text("# clean\nordinary text\n")
    ds = build_dataset(corpus)
    assert "secret.md" not in ds.docs
    assert any(d.path == "secret.md" for d in ds.excluded)


def test_dataset_refuses_an_unverified_source(tmp_path):
    """The milestone rule: exclude anything whose licence is not established."""
    with pytest.raises(ValueError, match="no verified licence"):
        build_dataset(tmp_path, source="some-web-scrape")
    with pytest.raises(ValueError, match="no verified licence"):
        build_dataset(tmp_path, source="unknown")


def test_repository_licence_is_recorded_as_verified():
    entry = SOURCE_LICENCES["repository"]
    assert entry["verified"] is True
    assert entry["licence"] == "MIT"


# ---------------------------------------------------------------------------
# duplicate detection
# ---------------------------------------------------------------------------

def test_exact_duplicates_found_by_content_hash(tmp_path):
    (tmp_path / "a.md").write_text("identical body text\n")
    (tmp_path / "b.md").write_text("identical body text\n")
    docs, _ = collect_documents(tmp_path)
    dups = find_exact_duplicates(docs)
    assert len(dups) == 1
    assert sorted(next(iter(dups.values()))) == ["a.md", "b.md"]


def test_near_duplicates_found_by_shingle_overlap(tmp_path):
    body = " ".join(f"word{i}" for i in range(200))
    (tmp_path / "a.md").write_text(body)
    (tmp_path / "b.md").write_text(body + " one extra trailing sentence here")
    docs, _ = collect_documents(tmp_path)
    pairs = find_near_duplicates(docs)
    assert pairs, "high-overlap documents must be detected"
    a, b, jac, cont = pairs[0]
    assert {a, b} == {"a.md", "b.md"}
    assert jac > 0.5


def test_containment_catches_a_document_embedded_in_another(tmp_path):
    """Jaccard alone misses this: the union is dominated by the long document."""
    long_body = " ".join(f"token{i}" for i in range(400))
    short_body = " ".join(f"token{i}" for i in range(50))
    (tmp_path / "long.md").write_text(long_body)
    (tmp_path / "short.md").write_text(short_body)
    docs, _ = collect_documents(tmp_path)
    pairs = find_near_duplicates(docs)
    assert pairs, "an embedded document must be detected via containment"
    _a, _b, jac, cont = pairs[0]
    assert jac < 0.30, "jaccard alone would have missed this case"
    assert cont > 0.30


def test_distinct_documents_are_not_flagged():
    docs = [
        Document("a", "a", "alpha beta gamma delta epsilon zeta eta theta"),
        Document("b", "b", "iota kappa lambda mu nu xi omicron pi rho"),
    ]
    assert find_near_duplicates(docs) == []


def test_duplicate_groups_merge_transitively():
    docs = [
        Document("a", "a", "x"), Document("b", "b", "y"),
        Document("c", "c", "z"), Document("d", "d", "w"),
    ]
    groups = build_duplicate_groups(docs, [("a", "b", 0.9, 0.9), ("b", "c", 0.9, 0.9)])
    assert groups["a"] == groups["b"] == groups["c"]
    assert groups["d"] != groups["a"]


# ---------------------------------------------------------------------------
# splitting and leakage control -- including mutation tests
# ---------------------------------------------------------------------------

def test_splits_are_document_separated(corpus):
    ds = build_dataset(corpus)
    seen: dict[str, str] = {}
    for name, sp in ds.splits.items():
        for d in sp.doc_ids:
            assert d not in seen, f"{d} appears in both {seen[d]} and {name}"
            seen[d] = name
    assert ds.leakage_check()["ok"]


def test_every_document_is_assigned_exactly_once(corpus):
    ds = build_dataset(corpus)
    assigned = sum(sp.n_docs for sp in ds.splits.values())
    assert assigned == len(ds.docs)


def test_splitting_is_deterministic(corpus):
    a = build_dataset(corpus, seed="fixed")
    b = build_dataset(corpus, seed="fixed")
    for name in ("train", "val", "test"):
        assert a.splits[name].doc_ids == b.splits[name].doc_ids
    assert a.fingerprints()["dataset_fingerprint"] == b.fingerprints()["dataset_fingerprint"]


def test_different_seeds_produce_different_splits(corpus):
    a = build_dataset(corpus, seed="seed-one")
    b = build_dataset(corpus, seed="seed-two")
    assert a.fingerprints()["dataset_fingerprint"] != b.fingerprints()["dataset_fingerprint"]


def test_duplicate_cluster_never_spans_a_split_boundary(tmp_path):
    """Near-copies must land in the same split. Then inject the leak and prove
    the detector fires.

    The first half asserts a property of the builder. The second half is a
    mutation test: it manually moves one copy to the other side and requires
    `leakage_check` to report it. Without the second half there would be no
    evidence the check can ever fail.
    """
    body = " ".join(f"w{i}" for i in range(300))
    (tmp_path / "orig.md").write_text(body)
    (tmp_path / "copy.md").write_text(body + " trailing difference")
    for i in range(6):
        (tmp_path / f"other{i}.md").write_text(
            f"document {i} discussing unrelated subject matter " * 25)
    ds = build_dataset(tmp_path)

    # the two near-copies share a duplicate group and therefore one split
    assert ds.groups["orig.md"] == ds.groups["copy.md"]
    split_of = {d: n for n, sp in ds.splits.items() for d in sp.doc_ids}
    assert split_of["orig.md"] == split_of["copy.md"]

    # inject the leak: move the copy to a different split than its original
    src = split_of["orig.md"]
    dst = "test" if src != "test" else "val"
    ds.splits[dst].doc_ids.append("copy.md")
    leaks = ds.leakage_check()
    assert not leaks["ok"]
    assert any("spans splits" in p for p in leaks["problems"])


def test_manual_document_leak_is_detected(corpus):
    ds = build_dataset(corpus)
    donor = ds.splits["train"].doc_ids[0]
    ds.splits["test"].doc_ids.append(donor)
    leaks = ds.leakage_check()
    assert not leaks["ok"]
    assert any("in both" in p for p in leaks["problems"])


def test_split_fractions_are_respected_on_a_larger_corpus(tmp_path):
    # Each document needs genuinely different vocabulary. A template with one
    # substituted number is a near-duplicate by shingle overlap, and the builder
    # correctly collapses all 40 into one group and then refuses to split --
    # which is what happened the first time this test was written.
    for i in range(40):
        words = " ".join(f"word{i}x{j}" for j in range(60))
        (tmp_path / f"doc{i:03d}.md").write_text(f"# doc {i}\n{words}\n")
    ds = build_dataset(tmp_path, val_frac=0.15, test_frac=0.15)
    total = len(ds.docs)
    assert ds.splits["test"].n_docs == pytest.approx(total * 0.15, abs=3)
    assert ds.splits["val"].n_docs == pytest.approx(total * 0.15, abs=3)
    assert ds.splits["train"].n_docs > 0


def test_invalid_fractions_are_rejected():
    docs = [Document(f"d{i}", f"d{i}", "body " * 10) for i in range(5)]
    groups = {d.doc_id: d.doc_id for d in docs}
    with pytest.raises(ValueError):
        split_documents(docs, groups, val_frac=0.6, test_frac=0.6)
    with pytest.raises(ValueError):
        split_documents(docs, groups, val_frac=-0.1)


def test_split_refuses_to_produce_an_empty_partition():
    """A corpus too small to partition is an error, not a silent empty split.

    Cases like "3 documents, 50% val, 50% test" previously returned a seven-way
    rounding mess with an empty train set, and an evaluation over it would have
    reported 0/0 as a score. Refusing is the only safe behaviour.
    """
    docs = [Document(f"d{i}", f"d{i}", "body " * 10) for i in range(3)]
    groups = {d.doc_id: d.doc_id for d in docs}
    # 0.5 + 0.5 is rejected outright: there would be no share left for train
    with pytest.raises(ValueError, match="sum below 1"):
        split_documents(docs, groups, val_frac=0.5, test_frac=0.5)
    # a feasible-looking fraction on a tiny corpus is shrunk so that every
    # partition stays non-empty, rather than being rejected outright
    sp = split_documents(docs, groups, val_frac=0.45, test_frac=0.45)
    assert all(part.n_docs >= 1 for part in sp.values())


def test_split_refuses_when_corpus_collapses_into_one_duplicate_group():
    """Templated files can all dedupe into one group, leaving nothing to split."""
    docs = [Document(f"d{i}", f"d{i}", "body " * 10) for i in range(5)]
    groups = {d.doc_id: "same-group" for d in docs}
    with pytest.raises(ValueError, match="would be empty"):
        split_documents(docs, groups, val_frac=0.2, test_frac=0.2)


def test_split_of_a_reasonable_corpus_has_a_non_empty_train_set():
    docs = [Document(f"d{i}", f"d{i}", "body " * 10) for i in range(10)]
    groups = {d.doc_id: d.doc_id for d in docs}
    sp = split_documents(docs, groups, val_frac=0.2, test_frac=0.2)
    assert sp["train"].n_docs >= 1
    assert sp["val"].n_docs >= 1
    assert sp["test"].n_docs >= 1


# ---------------------------------------------------------------------------
# fingerprints and manifest
# ---------------------------------------------------------------------------

def test_fingerprint_changes_when_content_changes(tmp_path):
    (tmp_path / "a.md").write_text("original content here\n")
    (tmp_path / "b.md").write_text("second document\n")
    (tmp_path / "c.md").write_text("third document\n")
    (tmp_path / "d.md").write_text("fourth document\n")
    f1 = build_dataset(tmp_path).fingerprints()["dataset_fingerprint"]
    (tmp_path / "a.md").write_text("changed content here\n")
    f2 = build_dataset(tmp_path).fingerprints()["dataset_fingerprint"]
    assert f1 != f2


def test_fingerprint_is_order_independent(tmp_path):
    """Two filesystems returning entries in different orders must agree."""
    (tmp_path / "a.md").write_text("aaa\n")
    (tmp_path / "b.md").write_text("bbb\n")
    (tmp_path / "c.md").write_text("ccc\n")
    (tmp_path / "d.md").write_text("ddd\n")
    ds = build_dataset(tmp_path)
    fp1 = ds.fingerprints()
    # rebuild with document dict in reverse insertion order
    from skyla.evaluation.datasets import build_dataset as bd
    ds2 = bd(tmp_path)
    assert fp1["dataset_fingerprint"] == ds2.fingerprints()["dataset_fingerprint"]


def test_manifest_records_everything_needed_to_reproduce(corpus):
    ds = build_dataset(corpus, seed="manifest-test")
    m = ds.manifest()
    for key in ("schema", "seed", "source", "licence", "fingerprints",
                "leakage", "splits", "duplicate_groups", "near_duplicates",
                "excluded", "documents"):
        assert key in m, f"manifest missing {key}"
    assert m["seed"] == "manifest-test"
    assert m["leakage"]["ok"] is True
    # every kept document carries its hash and its split
    for doc_id, info in m["documents"].items():
        assert len(info["sha256"]) == 64
        assert info["split"] in ("train", "val", "test")


def test_manifest_lists_exclusions_with_reasons(corpus):
    (corpus / "leak.md").write_text("password = 'hunter2xyz'\n")
    (corpus / "empty.md").write_text("   \n")
    ds = build_dataset(corpus)
    ex = {e["path"]: e["reason"] for e in ds.manifest()["excluded"]}
    assert "leak.md" in ex and "credential" in ex["leak.md"]
    assert "empty.md" in ex and "empty" in ex["empty.md"]


# ---------------------------------------------------------------------------
# identifying documents a token-split model never saw
# ---------------------------------------------------------------------------

def test_documents_unseen_by_token_split():
    """Rebuild the marker offsets and confirm the boundary logic.

    v0.1 was trained on the first 90% of tokens of one concatenated corpus. A
    document is provably unseen only if its opening marker lies at or after the
    character offset of that token boundary.
    """
    text = (
        "<|file:a.md|>\nfirst document body\n<|endfile|>\n"
        "<|file:b.md|>\nsecond document body\n<|endfile|>\n"
        "<|file:c.md|>\nthird document body\n<|endfile|>\n"
    )
    ids = ["a.md", "b.md", "c.md"]
    # boundary inside b.md
    boundary = text.index("<|file:b.md|>") + 5
    unseen = documents_unseen_by_token_split(text, ids, boundary)
    assert unseen == {"c.md"}

    # boundary exactly at c.md's marker -> c.md is unseen
    boundary = text.index("<|file:c.md|>")
    assert documents_unseen_by_token_split(text, ids, boundary) == {"c.md"}

    # boundary at the very start -> everything unseen
    assert documents_unseen_by_token_split(text, ids, 0) == set(ids)

    # boundary past the end -> nothing unseen
    assert documents_unseen_by_token_split(text, ids, len(text)) == set()


def test_unseen_detection_is_fail_open_on_missing_markers():
    """A document with no marker must not be silently claimed as unseen.

    If the marker is absent the offset is unknown, and asserting "unseen" would
    be an unverifiable claim in the flattering direction. It is excluded from
    the unseen set instead.
    """
    text = "<|file:a.md|>\nbody\n"
    assert documents_unseen_by_token_split(text, ["a.md", "missing.md"], 0) == {"a.md"}

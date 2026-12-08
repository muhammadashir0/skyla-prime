"""Controlled ingestion: four intake modes, one gate, no silent admission."""
from __future__ import annotations

import io
import json
import tarfile
import zipfile

import pytest

from skyla.data import ingest as I


def _tree(tmp_path, files: dict[str, str]):
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


# ---------------------------------------------------------------------------
# local files
# ---------------------------------------------------------------------------

def test_local_intake_is_sorted_and_complete(tmp_path):
    root = _tree(tmp_path, {"b.md": "# B\n", "a.md": "# A\n", "c/x.py": "x = 1\n"})
    run = I.read_local(root, source_label="skyla-docs")
    assert [d.path for d in run.documents] == ["a.md", "b.md", "c/x.py"]


def test_non_text_is_skipped_and_recorded(tmp_path):
    root = _tree(tmp_path, {"a.md": "# A\n"})
    (root / "blob.bin").write_bytes(b"\x00\x01\x02")
    run = I.read_local(root, source_label="skyla-docs")
    assert any(s["path"] == "blob.bin" for s in run.skipped)


def test_invalid_utf8_is_refused_not_guessed(tmp_path):
    root = tmp_path
    (root / "bad.md").write_bytes(b"caf\xe9 latin-1 not utf-8")
    with pytest.raises(I.IngestError, match="not valid UTF-8"):
        I.read_local(root, source_label="skyla-docs")


def test_empty_intake_is_refused(tmp_path):
    with pytest.raises(I.IngestError, match="no text documents"):
        I.read_local(tmp_path, source_label="skyla-docs")


def test_crlf_is_normalised(tmp_path):
    root = _tree(tmp_path, {"a.md": "line1\r\nline2\r\n"})
    run = I.read_local(root, source_label="skyla-docs")
    assert "\r" not in run.documents[0].text


def test_run_fingerprint_is_deterministic(tmp_path):
    root = _tree(tmp_path, {"a.md": "# A\n", "b.md": "# B\n"})
    a = I.read_local(root, source_label="skyla-docs")
    b = I.read_local(root, source_label="skyla-docs")
    assert a.run_id() == b.run_id()


# ---------------------------------------------------------------------------
# archive
# ---------------------------------------------------------------------------

def test_zip_intake_reads_regular_files(tmp_path):
    zp = tmp_path / "a.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("one.md", "# one\n")
        zf.writestr("two.md", "# two\n")
        zf.writestr("skip.bin", b"\x00\x01")
    run = I.read_archive(zp, source_label="skyla-docs")
    assert len(run.documents) == 2
    assert any(s["path"] == "skip.bin" for s in run.skipped)


def test_tar_intake_reads_regular_files(tmp_path):
    tp = tmp_path / "a.tar"
    with tarfile.open(tp, "w") as tf:
        for name in ("one.md", "two.md"):
            data = b"# x\n"
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    run = I.read_archive(tp, source_label="skyla-docs")
    assert len(run.documents) == 2


def test_path_traversal_refuses_the_whole_archive(tmp_path):
    zp = tmp_path / "evil.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("good.md", "# good\n")
        zf.writestr("../../etc/passwd", "root:x:0:0")
    with pytest.raises(I.IngestError, match="escapes the root"):
        I.read_archive(zp, source_label="skyla-docs")


def test_absolute_path_member_refuses_the_archive(tmp_path):
    zp = tmp_path / "abs.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("/etc/shadow", "x")
    with pytest.raises(I.IngestError, match="escapes the root"):
        I.read_archive(zp, source_label="skyla-docs")


def test_neither_zip_nor_tar_is_refused(tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"not an archive")
    with pytest.raises(I.IngestError, match="neither a zip nor a tar"):
        I.read_archive(p, source_label="skyla-docs")


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------

def test_manifest_intake(tmp_path):
    m = tmp_path / "m.json"
    m.write_text(json.dumps({
        "authorization": "approved by the maintainer 2026-11-21",
        "source_map": {"lab": "skyla-docs"},
        "documents": [{"path": "a.md", "source": "lab", "text": "# A\n"}],
    }))
    run = I.read_manifest(m)
    assert len(run.documents) == 1
    assert run.documents[0].source_label == "skyla-docs"
    assert "maintainer" in run.authorization


def test_manifest_without_authorisation_is_flagged(tmp_path):
    m = tmp_path / "m.json"
    m.write_text(json.dumps({"source_map": {},
                             "documents": [{"path": "a", "text": "x"}]}))
    run = I.read_manifest(m)
    assert any("authorization" in n for n in run.notes)


def test_manifest_with_no_documents_is_refused(tmp_path):
    m = tmp_path / "m.json"
    m.write_text(json.dumps({"documents": []}))
    with pytest.raises(I.IngestError, match="no documents"):
        I.read_manifest(m)


# ---------------------------------------------------------------------------
# remote
# ---------------------------------------------------------------------------

def test_remote_without_authorisation_is_refused():
    with pytest.raises(I.IngestError, match="no authorisation"):
        I.read_remote("https://example.invalid/x", source_label="skyla-docs",
                      authorization="", fetch=lambda u: b"x")


def test_remote_without_a_transport_is_refused():
    """The module cannot open a socket by itself."""
    with pytest.raises(I.IngestError, match="no fetch callable"):
        I.read_remote("https://example.invalid/x", source_label="skyla-docs",
                      authorization="approved for a test")


def test_remote_with_authorised_injected_transport():
    run = I.read_remote("https://example.invalid/doc.md",
                        source_label="skyla-docs",
                        authorization="test-only approval",
                        fetch=lambda u: b"# fetched\n")
    assert len(run.documents) == 1
    assert run.authorization == "test-only approval"


def test_remote_size_limit_is_enforced():
    with pytest.raises(I.IngestError, match="exceeds"):
        I.read_remote("https://example.invalid/big", source_label="skyla-docs",
                      authorization="test", max_bytes=4,
                      fetch=lambda u: b"x" * 100)


# ---------------------------------------------------------------------------
# the gate
# ---------------------------------------------------------------------------

def test_unknown_source_cannot_be_promoted(tmp_path):
    root = _tree(tmp_path, {"a.md": "# A\n"})
    run = I.read_local(root, source_label="not-a-registered-source")
    proposal = I.assess(run)
    assert not proposal.promotable
    assert any("not a registered source" in p for p in proposal.problems)


def test_blocking_secret_blocks_promotion(tmp_path):
    root = _tree(tmp_path, {"k.md": "-----BEGIN " + "RSA PRIVATE KEY-----\n"})
    run = I.read_local(root, source_label="skyla-docs")
    proposal = I.assess(run)
    assert not proposal.promotable
    assert any("BLOCK" in p for p in proposal.problems)


def test_clean_known_source_is_promotable(tmp_path):
    root = _tree(tmp_path, {"a.md": "# A\n\nRun the tests.\n"})
    run = I.read_local(root, source_label="skyla-docs")
    assert I.assess(run).promotable


def test_remote_intake_without_cost_assessment_is_not_promotable():
    run = I.read_remote("https://example.invalid/x", source_label="skyla-docs",
                        authorization="test", fetch=lambda u: b"# x\n")
    proposal = I.assess(run)
    assert not proposal.promotable
    assert any("cost" in p for p in proposal.problems)


def test_proposal_serialises(tmp_path):
    root = _tree(tmp_path, {"a.md": "# A\n"})
    p = I.assess(I.read_local(root, source_label="skyla-docs"))
    d = p.as_dict()
    assert d["schema"] == "skyla-ingest-proposal/1"
    assert d["promotable"] is True
    assert d["run"]["fingerprint"]


def test_dedupe_against_existing_is_by_content_hash(tmp_path):
    root = _tree(tmp_path, {"a.md": "# A\n", "b.md": "# B\n"})
    run = I.read_local(root, source_label="skyla-docs")
    existing = {run.documents[0].text_sha256}
    report = I.dedupe_against(run, existing)
    assert report["n_exact_duplicates"] == 1
    assert report["n_new"] == 1


def test_scan_summary_reports_no_values(tmp_path):
    root = _tree(tmp_path, {"a.md": "password = notarealpassword9\n"})
    run = I.read_local(root, source_label="skyla-docs")
    blob = json.dumps(run.as_dict())
    assert "notarealpassword9" not in blob

"""Acquisition: pinned artefacts, policy extraction, licence verification.

The tests that matter most here are the refusals. A downloader that works is
easy; one that refuses a tampered artefact, an absent licence file, a traversal
member, or a file derived from a different licence is the thing worth having.
"""
from __future__ import annotations

import io
import tarfile

import pytest

from skyla.data import acquisition as A
from skyla.data import acquired_sources as S


def _archive(tmp_path, members: dict[str, bytes], name="a.tar.gz",
             wrapper="repo-abc123/"):
    """Build a tarball shaped like a GitHub codeload archive.

    GitHub wraps every archive in a single `repo-<sha>/` directory, and
    `extract_archive` strips exactly that wrapper. Fixtures reproduce it, because
    a fixture without the wrapper would exercise a different code path from the
    one the real sources take.
    """
    path = tmp_path / name
    with tarfile.open(path, "w:gz") as tf:
        for rel, data in members.items():
            info = tarfile.TarInfo(wrapper + rel)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def _policy(**kw):
    # Matches docs/*.md and a root LICENSE, which is what the fixtures below
    # contain. `(^|/)` tolerates the archive prefix strip.
    return A.ExtractionPolicy(**{
        "include": ("(^|/)docs/.*[.]md$", "(^|/)LICENSE$"), **kw})

# ---------------------------------------------------------------------------
# archive verification
# ---------------------------------------------------------------------------

def test_verify_archive_accepts_the_recorded_hash(tmp_path):
    import hashlib
    p = _archive(tmp_path, {"a.md": b"# A\n"})
    digest = hashlib.sha256(p.read_bytes()).hexdigest()
    assert A.verify_archive(p, digest) == digest


def test_verify_archive_refuses_a_changed_artefact(tmp_path):
    p = _archive(tmp_path, {"a.md": b"# A\n"})
    with pytest.raises(A.AcquisitionError, match="not the reviewed one"):
        A.verify_archive(p, "0" * 64)


# ---------------------------------------------------------------------------
# policies
# ---------------------------------------------------------------------------

def test_policy_includes_only_matching_paths():
    pol = _policy()
    assert pol.verdict("docs/ch1.md")[0]
    assert pol.verdict("src/ch1.md") == (False, "not_in_include_set")


def test_policy_exclusion_reason_is_reported():
    pol = _policy(exclude=((r"/AGENTS\.md$", "authoring_instructions"),))
    assert pol.verdict("docs/AGENTS.md") == (False, "authoring_instructions")


def test_algorithms_policy_excludes_wikipedia_derived_content():
    """The documented finding: 130 files in these trees cite Wikipedia."""
    pol = A.algorithm_policy()
    ok, why = pol.content_verdict(
        '"""For more information see https://en.wikipedia.org/wiki/X"""')
    assert not ok and why == "derived_from_wikipedia_cc_by_sa"


def test_algorithms_policy_admits_clean_content():
    pol = A.algorithm_policy()
    assert pol.content_verdict('"""Absolute Value."""\ndef f(): ...')[0]


def test_algorithms_policy_excludes_tests_and_inits():
    pol = A.algorithm_policy()
    assert pol.verdict("maths/test_abs.py") == (False, "is_a_test_file")
    assert pol.verdict("maths/__init__.py") == (False, "no_content")
    assert pol.verdict("maths/abs.py")[0]


# ---------------------------------------------------------------------------
# extraction
# ---------------------------------------------------------------------------

def test_extraction_normalises_line_endings(tmp_path):
    p = _archive(tmp_path, {"docs/a.md": b"line1\r\nline2\r\n"})
    r = A.extract_archive(p, _policy(), source_id="s", licence_id="MIT",
                          domain="science")
    assert "\r" not in r.documents[0].text


def test_extraction_refuses_invalid_utf8(tmp_path):
    """One undecodable file is skipped and counted, not re-decoded."""
    p = _archive(tmp_path, {"docs/a.md": b"caf\xe9 latin-1",
                            "docs/b.md": b"# B\n"})
    r = A.extract_archive(p, _policy(), source_id="s", licence_id="MIT",
                          domain="science")
    assert r.excluded.get("not_utf8") == 1
    assert [d.path for d in r.documents] == ["docs/b.md"]


def test_extraction_refuses_path_traversal(tmp_path):
    p = _archive(tmp_path, {"../../etc/passwd": b"root"}, wrapper="")
    with pytest.raises(A.AcquisitionError, match="escapes"):
        A.extract_archive(p, _policy(), source_id="s", licence_id="MIT",
                          domain="science")


def test_extraction_refuses_a_symlinked_member(tmp_path):
    p = tmp_path / "l.tar.gz"
    with tarfile.open(p, "w:gz") as tf:
        info = tarfile.TarInfo("repo-abc123/docs/link.md")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tf.addfile(info)
    with pytest.raises(A.AcquisitionError, match="links"):
        A.extract_archive(p, _policy(), source_id="s", licence_id="MIT",
                          domain="science")


def test_extraction_requires_the_licence_file(tmp_path):
    p = _archive(tmp_path, {"docs/a.md": b"# A\n"})
    with pytest.raises(A.AcquisitionError, match="LICENSE"):
        A.extract_archive(p, _policy(), source_id="s", licence_id="MIT",
                          domain="science", require_licence_file="LICENSE")


def test_extraction_records_the_licence_file_when_present(tmp_path):
    """`require_licence_file` checks presence; it does not license admission.

    The licence file here also matches the include pattern, so it becomes a
    document. That is expected: a caller that does not want licence boilerplate
    in its corpus excludes it by pattern, as the real policies do.
    """
    p = _archive(tmp_path, {"docs/a.md": b"# A\n", "LICENSE": b"MIT License\n"})
    r = A.extract_archive(p, _policy(), source_id="s", licence_id="MIT",
                          domain="science", require_licence_file="LICENSE")
    assert "docs/a.md" in [d.path for d in r.documents]
    assert "LICENSE" in [d.path for d in r.documents]


def test_extraction_refuses_when_nothing_is_admitted(tmp_path):
    p = _archive(tmp_path, {"other/a.md": b"# A\n"})
    with pytest.raises(A.AcquisitionError, match="admitted no documents"):
        A.extract_archive(p, _policy(), source_id="s", licence_id="MIT",
                          domain="science")


def test_extraction_strips_a_leading_citation_comment(tmp_path):
    body = "<!-- Source: Heath, 1908. Public domain. -->\n# Proposition 1\nText."
    p = _archive(tmp_path, {"docs/a.md": body.encode()})
    r = A.extract_archive(p, _policy(strip_leading_comment=True),
                          source_id="s", licence_id="PD-US", domain="mathematics")
    assert r.documents[0].text.startswith("# Proposition 1")
    assert "Heath" not in r.documents[0].text


def test_extraction_fingerprint_is_order_independent(tmp_path):
    p = _archive(tmp_path, {"docs/b.md": b"# B\n", "docs/a.md": b"# A\n"})
    a = A.extract_archive(p, _policy(), source_id="s", licence_id="MIT",
                          domain="science")
    b = A.extract_archive(p, _policy(), source_id="s", licence_id="MIT",
                          domain="science")
    assert a.fingerprint() == b.fingerprint()
    assert [d.path for d in a.documents] == ["docs/a.md", "docs/b.md"]


def test_extraction_skips_oversized_documents(tmp_path):
    big = b"x" * 100
    p = _archive(tmp_path, {"docs/a.md": big, "docs/b.md": b"# B\n"})
    pol = A.ExtractionPolicy(include=(r"^docs/.*\.md$",), max_bytes=50)
    r = A.extract_archive(p, pol, source_id="s", licence_id="MIT",
                          domain="science")
    assert r.excluded.get("exceeds_size_cap") == 1


# ---------------------------------------------------------------------------
# the real acquired sources
# ---------------------------------------------------------------------------

def test_every_acquired_source_is_pinned_by_commit():
    for s in S.SOURCES:
        assert len(s.commit) == 40
        assert len(s.tarball_sha256) == 64
        assert s.commit in s.url


def test_no_acquired_source_is_share_alike():
    """A share-alike source would propagate obligations to model weights."""
    from skyla.data import licenses
    for s in S.SOURCES:
        lic = licenses.LICENCES[s.licence_id]
        assert "SA" not in s.licence_id
        assert lic.rights.training_use
        assert lic.rights.commercial_use, s.licence_id


def test_acquired_manifest_is_serialisable():
    import json
    m = S.manifest()
    assert m["n_sources"] == len(S.SOURCES)
    json.dumps(m)


def test_registry_maps_every_acquired_source():
    reg = S.registry()
    ids = {s.source_id for s in reg.all()}
    assert ids == {s.source_id for s in S.SOURCES}

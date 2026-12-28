"""Tests for the controlled training-corpus policy.

The two requirements that matter most, both tested by construction rather than
by inspection:

  1. **Self-inclusion is prevented.** Adding an evaluation report, a milestone
     document or PRIME EVAL source must not change the corpus fingerprint.
  2. **Approved content does change it.** Otherwise the fingerprint means
     nothing and two different corpora could share a version.

The first requirement failed twice while this module was being written --
once because a `^PRIME_MODEL_EVALUATION$` deny rule missed a file named
`PRIME_MODEL_EVALUATION_v0.2.md`, and once because a `*.md` glob silently
excluded the whole `docs/` tree. Both are pinned below.
"""

from __future__ import annotations

import hashlib

import pytest

from skyla.prime.corpus_policy import (
    APPROVED_SOURCES,
    DENY_PATTERNS,
    QUARANTINED_FILES,
    build_corpus_version,
    decide,
    deny_reason,
    scan_credentials,
    source_for,
    verify_immutability,
)


# ---------------------------------------------------------------------------
# helper: build a small tree that looks like this repository
# ---------------------------------------------------------------------------

@pytest.fixture
def repo(tmp_path):
    (tmp_path / "README.md").write_text("# Project\nFirst-party documentation.\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "GUIDE.md").write_text("# Guide\nHow to use it.\n")
    (tmp_path / "skyla").mkdir()
    (tmp_path / "skyla" / "core.py").write_text("def run():\n    return 1\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_core.py").write_text("def test_run():\n    assert True\n")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "deploy.sh").write_text("#!/bin/sh\necho deploy\n")
    return tmp_path


# ---------------------------------------------------------------------------
# allow-list
# ---------------------------------------------------------------------------

def test_approved_sources_all_declare_a_licence():
    for name, spec in APPROVED_SOURCES.items():
        assert spec["licence"], f"{name} has no licence"
        assert spec["statement"], f"{name} has no licence statement"
        assert spec["globs"], f"{name} has no globs"


def test_top_level_docs_are_approved():
    assert source_for("README.md") == "docs_root"


def test_docs_tree_is_approved(repo):
    """Regression: a `*.md`-only glob silently excluded the whole docs/ tree.

    That made the corpus 180 documents instead of 199 and meant a legitimate
    document added under docs/ did not change the fingerprint.
    """
    assert source_for("docs/GUIDE.md") == "docs_root"
    assert decide("docs/GUIDE.md", repo).included


def test_source_and_tests_are_approved(repo):
    assert source_for("skyla/core.py") == "source_code"
    assert source_for("tests/test_core.py") == "tests"
    assert decide("skyla/core.py", repo).included
    assert decide("tests/test_core.py", repo).included


def test_unlisted_paths_are_excluded(repo):
    (repo / "random.bin").write_text("x")
    d = decide("random.bin", repo)
    assert not d.included
    assert "approved source root" in d.reason


# ---------------------------------------------------------------------------
# deny-list: self-inclusion is the important case
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", [
    "PRIME_MODEL_EVALUATION.md",
    "PRIME_MODEL_EVALUATION_v0.2.md",     # the rule that originally failed
    "NEW_EVALUATION_REPORT.md",
    "CORRECTED_EVALUATION.md",
    "SKYLA_MODEL_V02_RESEARCH.md",
    "SKYLA_MODEL_V02_DATA_POLICY.md",
    "RESULTS.md",
])
def test_evaluation_and_milestone_reports_are_denied(path):
    assert deny_reason(path) is not None, f"{path} would enter the corpus"


def test_prime_eval_source_and_tests_are_denied():
    assert deny_reason("skyla/evaluation/metrics.py") is not None
    assert deny_reason("skyla/evaluation/datasets.py") is not None
    assert deny_reason("tests/evaluation/test_metrics.py") is not None


def test_ordinary_evaluation_named_source_is_not_over_blocked():
    """The deny rule must not swallow legitimate code.

    `skyla/prime/RESULTS.md` is not under an approved root, but neither is it
    a top-level report; it should be excluded for the root reason, not because
    the pattern misfired on code paths.
    """
    assert deny_reason("skyla/core/evaluation_helpers.py") is None
    assert deny_reason("skyla/models/router.py") is None


@pytest.mark.parametrize("path,needle", [
    (".git/config", "version control"),
    ("skyla/__pycache__/x.pyc", "bytecode"),
    (".venv/lib/python3.11/site.py", "virtual environment"),
    ("node_modules/pkg/index.js", "vendored"),
    ("skyla/prime/artifacts/checkpoint/params.json", "training artefacts"),
    ("model.params.json", "checkpoint"),
    ("qualification-results/run.json", "benchmark"),
    ("logs/train.log", "log"),
    ("something.log", "log"),
    ("deploy/server.pem", "key material"),
    (".env", "environment file"),
    (".git-credentials", "credential file"),
])
def test_deny_rules_cover_the_required_categories(path, needle):
    reason = deny_reason(path)
    assert reason is not None, f"{path} is not denied"
    assert needle in reason.lower(), f"{path}: {reason!r} lacks {needle!r}"


def test_quarantined_files_are_denied_with_a_reason():
    for path, why in QUARANTINED_FILES.items():
        assert deny_reason(path) is not None
        assert "credential" in deny_reason(path).lower()


# ---------------------------------------------------------------------------
# credentials
# ---------------------------------------------------------------------------

def test_credential_scanner_reports_lines_not_values():
    # A synthetic value, deliberately NOT the real credential from
    # STAGING_ACCEPTANCE_REPORT.md. Using the real one here would republish the
    # secret into the repository -- which is what happened the first time this
    # test was written.
    text = "safe\npassword = 'Synthetic-Test-Value-1234'\n"
    hits = scan_credentials(text)
    assert "literal_password" in hits
    assert hits["literal_password"] == [2]
    # the secret must not appear anywhere in what the scanner returns
    assert "Synthetic-Test-Value-1234" not in str(hits)


def test_credential_files_are_excluded_from_the_corpus(repo):
    (repo / "skyla" / "leaky.py").write_text("API = 'AKIAIOSFODNN7EXAMPLE'\n")
    d = decide("skyla/leaky.py", repo)
    assert not d.included
    assert "credential pattern" in d.reason
    assert "AKIAIOSFODNN7EXAMPLE" not in d.reason


def test_placeholder_passwords_do_not_trip_the_scanner():
    """An instruction to choose a password is not a password."""
    assert not scan_credentials("export ADMIN_PASSWORD='choose-a-strong-password'\n")
    assert not scan_credentials("if password == provided:\n")


# ---------------------------------------------------------------------------
# corpus versions and fingerprints
# ---------------------------------------------------------------------------

def test_corpus_version_is_content_addressed(repo):
    cv = build_corpus_version(repo)
    assert cv.version.startswith("v2-")
    # the version embeds a 12-char prefix of the fingerprint, so the readable
    # label and the full content hash can never disagree
    assert cv.version == f"v2-{cv.fingerprint[:12]}"
    assert cv.n_docs == 5


def test_version_is_stable_across_rebuilds(repo):
    a = build_corpus_version(repo)
    b = build_corpus_version(repo)
    assert a.fingerprint == b.fingerprint
    assert a.version == b.version


def test_adding_an_evaluation_report_does_not_change_the_corpus(repo):
    """The central requirement: reports must not silently enter training data."""
    before = build_corpus_version(repo)
    (repo / "PRIME_MODEL_EVALUATION_v0.3.md").write_text("# report\nx\n")
    (repo / "SKYLA_MODEL_V03_RESEARCH.md").write_text("# milestone\ny\n")
    (repo / "skyla" / "evaluation").mkdir(parents=True, exist_ok=True)
    (repo / "skyla" / "evaluation" / "metrics.py").write_text("x = 1\n")
    after = build_corpus_version(repo)
    assert after.fingerprint == before.fingerprint
    assert after.n_docs == before.n_docs


def test_adding_approved_content_changes_the_version(repo):
    before = build_corpus_version(repo)
    (repo / "docs" / "NEW_GUIDE.md").write_text("# New\nApproved content.\n")
    after = build_corpus_version(repo)
    assert after.fingerprint != before.fingerprint
    assert after.version != before.version
    assert after.n_docs == before.n_docs + 1


def test_editing_an_included_file_changes_the_version(repo):
    before = build_corpus_version(repo)
    (repo / "skyla" / "core.py").write_text("def run():\n    return 2\n")
    after = build_corpus_version(repo)
    assert after.fingerprint != before.fingerprint


def test_immutability_guard_catches_a_changed_corpus(repo):
    cv = build_corpus_version(repo)
    manifest = cv.manifest()
    (repo / "skyla" / "core.py").write_text("def run():\n    return 99\n")
    changed = build_corpus_version(repo)
    with pytest.raises(ValueError):
        verify_immutability(manifest, changed)


def test_immutability_guard_accepts_an_unchanged_corpus(repo):
    cv = build_corpus_version(repo)
    verify_immutability(cv.manifest(), build_corpus_version(repo))


def test_immutability_guard_rejects_a_version_mismatch(repo):
    cv = build_corpus_version(repo)
    m = dict(cv.manifest())
    m["version"] = "v2-000000000000"
    with pytest.raises(ValueError, match="version mismatch"):
        verify_immutability(m, cv)


# ---------------------------------------------------------------------------
# manifest completeness
# ---------------------------------------------------------------------------

def test_manifest_records_included_and_excluded_with_reasons(repo):
    (repo / "skyla" / "leaky.py").write_text("token = 'abc123def456ghi'\n")
    (repo / "skyla" / "empty.py").write_text("   \n")
    m = build_corpus_version(repo).manifest()
    assert m["schema"] == "skyla-corpus/2"
    assert m["n_docs"] == len(m["included"])
    paths = {e["path"] for e in m["included"]}
    assert "skyla/core.py" in paths
    assert "skyla/leaky.py" not in paths
    excluded = {e["path"]: e["reason"] for e in m["excluded"]}
    assert "credential" in excluded["skyla/leaky.py"]
    assert excluded["skyla/empty.py"] == "empty"


def test_manifest_records_licence_provenance_per_document(repo):
    m = build_corpus_version(repo).manifest()
    for entry in m["included"]:
        assert entry["source"] in APPROVED_SOURCES
        # a per-document hash makes tampering detectable document by document
        assert len(entry["sha256"]) == 64
    assert m["sources"]


def test_corpus_text_marks_document_boundaries(repo):
    cv = build_corpus_version(repo)
    text = cv.text()
    assert "<|file:README.md|>" in text
    assert "<|endfile|>" in text
    # no document may run straight into the next
    assert text.count("<|file:") == text.count("<|endfile|>") == cv.n_docs


def test_corpus_text_is_deterministic(repo):
    a = build_corpus_version(repo).text()
    b = build_corpus_version(repo).text()
    assert a == b


def test_empty_tree_yields_an_empty_corpus(tmp_path):
    cv = build_corpus_version(tmp_path)
    assert cv.n_docs == 0
    assert cv.fingerprint == hashlib.sha256(b"").hexdigest()


# ---------------------------------------------------------------------------
# guard: the test suite must not contain real credentials
# ---------------------------------------------------------------------------

def test_test_suite_does_not_republish_a_real_credential():
    """Every credential-shaped string in this file must be synthetic.

    This test exists because writing the suite above accidentally copied the
    live staging credential out of STAGING_ACCEPTANCE_REPORT.md and into a test
    fixture -- republishing a secret while trying to protect it. The source
    file's value is read here only to compare hashes; it is never stored.
    """
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[2]
    source = root / "STAGING_ACCEPTANCE_REPORT.md"
    if not source.is_file():
        pytest.skip("source credential file not present")

    m = re.search(r"(?i)password\s*[:=]\s*['\"]([^'\"]+)['\"]",
                  source.read_text(encoding="utf-8"))
    if not m:
        pytest.skip("no credential on the expected line")
    real = m.group(1)

    offenders = []
    for path in (root / "tests").rglob("*.py"):
        if real in path.read_text(encoding="utf-8", errors="replace"):
            offenders.append(path.relative_to(root).as_posix())
    assert not offenders, f"real credential republished in: {offenders}"


# ---------------------------------------------------------------------------
# regression: milestone and audit reports must not be training data
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", [
    "PRIME_ASSURANCE_REPORT.md",
    "SECURITY_EVIDENCE_REGISTRY.md",
    "PRODUCTION_READINESS_ASSESSMENT.md",
    "EXTERNAL_REVIEW_PACKAGE.md",
    "INDEPENDENT_REVIEW_PACKAGE.md",
    "CREDENTIAL_INVESTIGATION.md",
    "SKYLA_MODEL_V02_RESEARCH.md",
    "V027_PHASE2_EVIDENCE_CLOSURE.md",
    "SECURITY_HARDENING_REPORT.md",
])
def test_reports_about_the_apparatus_are_not_training_data(path):
    """These describe how the model is graded, so they are self-inclusion.

    Found during the screening run: the allow-listed `docs_root` was admitting
    reports about the evaluation and the security apparatus because their
    filenames contain none of the words the first deny rule looked for.
    """
    assert deny_reason(path) is not None, f"{path} would enter the corpus"


def test_ordinary_documentation_is_still_included():
    """The fix must not exclude the documentation the corpus actually needs."""
    assert deny_reason("README.md") is None
    assert deny_reason("SECURITY.md") is None
    assert deny_reason("docs/API_REFERENCE.md") is None


def test_source_and_tests_are_unaffected_by_report_rules():
    assert deny_reason("skyla/api/app.py") is None
    assert deny_reason("skyla/auth.py") is None
    assert deny_reason("tests/security/test_host_containment.py") is None


# ---------------------------------------------------------------------------
# regression: a command that generates a secret is not a stored secret
# ---------------------------------------------------------------------------

def test_secret_generating_commands_do_not_trip_the_scanner():
    """`SECRET="$(openssl rand -hex 16)"` stores no secret.

    The first scanner flagged this, which meant legitimate deployment
    documentation was excluded and the scanner was unusable for its purpose.
    """
    assert not scan_credentials('SKYLA_EGRESS_SECRET="$(openssl rand -hex 16)"\n')
    assert not scan_credentials('TOKEN="$(uuidgen)"\n')


def test_a_literal_assignment_is_still_caught():
    assert scan_credentials('SKYLA_ADMIN_PASSWORD="Hunter2-Local-Only"\n')


# ---------------------------------------------------------------------------
# regression: milestone reports and experiment outputs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", [
    "PRIME_TRAINING_STABILITY.md",
    "PRIME_TRAINING_FEASIBILITY.md",
    "PRIME_MODEL_EVALUATION_CANONICAL.md",
    "SKYLA_MODEL_V02_CONFIGURATION.md",
    "SKYLA_MODEL_V02_EXPERIMENTS.md",
    "experiments/canonical_eval.json",
    "experiments/corpus_snapshot.txt",
])
def test_milestone_reports_and_experiment_outputs_are_denied(path):
    """Found by running the control check, not by reviewing the rule list.

    The first deny rules covered `*evaluation*` and `*milestone*` filenames, so
    PRIME_TRAINING_STABILITY.md and PRIME_TRAINING_FEASIBILITY.md were eligible
    for training even though both describe the evaluation apparatus.
    """
    assert deny_reason(path) is not None, f"{path} would enter the corpus"


def test_documentation_still_survives_the_wider_report_rules():
    for path in ("README.md", "SECURITY.md", "docs/API_REFERENCE.md"):
        assert deny_reason(path) is None, f"{path} should still be included"


def test_the_scanner_cannot_detect_a_bare_secret_in_prose():
    """A documented limitation, asserted so it is not mistaken for coverage.

    Regression context: the staging credential sat in a comment in
    `skyla/evaluation/datasets.py` as
        `# while still catching a real assignment like '<value>'.`
    with no `key =` prefix. A shape-based scanner cannot see that, and it did
    not: the value survived several milestones in a file the scanner passes.

    This test records the gap rather than pretending it is closed. The
    complement is `known_secret_scan`, which matches a *specific* value by
    fingerprint and does catch it.
    """
    assert scan_credentials("# a real assignment like 'Hunter2-Local-Only' would match\n") == {}
    # but the same value in an assignment shape is caught
    assert "literal_password" in scan_credentials("password = 'Hunter2-Local-Only'\n")


def test_known_secret_scan_finds_a_value_in_prose():
    """Fingerprint matching complements shape matching for known secrets."""
    from skyla.prime.corpus_policy import known_secret_scan

    text = "# a real assignment like 'Hunter2-Local-Only' would match\n"
    found = known_secret_scan(text, ["Hunter2-Local-Only"])
    assert found == [1]
    assert "Hunter2-Local-Only" not in str(found), "must report lines, never values"


def test_known_secret_scan_reports_nothing_when_absent():
    from skyla.prime.corpus_policy import known_secret_scan
    assert known_secret_scan("clean text\n", ["Hunter2-Local-Only"]) == []


def test_no_credential_value_appears_anywhere_under_tests_or_skyla():
    """The broader version of the earlier guard: not just tests/ but all first-party code."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[2]
    source = root / "STAGING_ACCEPTANCE_REPORT.md"
    if not source.is_file():
        pytest.skip("source credential file not present")
    m = re.search(r"(?i)password\s*[:=]\s*['\"]([^'\"]+)['\"]",
                  source.read_text(encoding="utf-8"))
    if not m:
        pytest.skip("no credential on the expected line")
    real = m.group(1)

    offenders = []
    for sub in ("skyla", "tests"):
        for path in (root / sub).rglob("*.py"):
            if real in path.read_text(encoding="utf-8", errors="replace"):
                offenders.append(path.relative_to(root).as_posix())
    assert not offenders, f"real credential republished in: {offenders}"

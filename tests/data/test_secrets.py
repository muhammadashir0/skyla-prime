"""Secret scanning: shape, severity, and the promise never to echo a value.

Every fixture here is synthetic. None is a working credential, and none is
derived from the staging credential found in Milestone 4 -- that value is not
in this repository, not in this test file, and not in any report.

The load-bearing property is the last section: a scanner that reports the value
it found re-leaks the secret into logs, CI output and screenshots. The scanner
therefore receives the text, decides, and returns only a rule id, a path and a
line number.
"""
from __future__ import annotations

import pytest

from skyla.data import secrets


# Synthetic shapes, deliberately *assembled at import time* rather than written
# as literals.
#
# Why: tests/ is one of this repository's own corpus sources. A credential-shaped
# literal committed here would be scanned by `skyla.data.secrets` at the next
# corpus freeze and produce a BLOCK finding on the project's own test suite. The
# scanner cannot tell a fixture from a leak, and teaching it to ignore
# `tests/` would be teaching it to ignore the one place fixtures live.
#
# Assembling the shapes keeps the detection logic under test while the repository
# never contains a matching literal. `test_no_credential_shaped_literal_in_this_file`
# enforces that.
_PEM = "-----BEGIN " + "RSA PRIVATE KEY" + "-----"
_AWS = "AKIA" + "IOSFODNN7EXAMPLE"
_ANTHROPIC = "sk-" + "ant-" + "api03-" + "EXAMPLEEXAMPLEEXAMPLEEXAMPLE"
_OPENAI = "sk-" + "proj-" + "EXAMPLEEXAMPLEEXAMPLEEXAMPLE"
_DB = "postgres" + "://u:" + "examplepw" + "@db.internal/x"

FIXTURES = {
    "prose": "# Configuration\n\nSet the `api_key` value to something secret.\n",
    "comment": "# TODO: set password = notarealpassword9 before deploy\n",
    "yaml": "service:\n  password: " + '"' + "example-not-real-19" + '"' + "\n",
    "env_example": "API_KEY=placeholdervalue1234\nDEBUG=false\n",
    "placeholder": "API_KEY=your-key-here\nDEBUG=false\n",
    "pem": (_PEM + "\nEXAMPLEEXAMPLEEXAMPLE\n"
            "-----END " + "RSA PRIVATE KEY" + "-----\n"),
    "clean": "# Usage\n\nRun `skyla train --steps 200`.\n",
    "aws": "aws_access_key_id = " + _AWS + "\n",
    "assignment": "token = " + '"' + "abcd1234efgh5678" + '"' + "\n",
}


def sev(text: str, path: str = "f.md") -> list[str]:
    res = secrets.scan(text, path=path)
    return sorted({f.severity.value for f in res.findings})


# ---------------------------------------------------------------------------
# detection beyond `key=`
# ---------------------------------------------------------------------------

def test_private_key_block_is_blocking():
    assert "block" in sev(FIXTURES["pem"])


def test_provider_token_shape_is_blocking():
    assert "block" in sev(FIXTURES["aws"])


def test_secret_in_markdown_prose_is_flagged():
    """A key quoted in documentation is still a key."""
    assert sev("The key is `" + _ANTHROPIC + "`.\n") == ["block"]


def test_openai_shape_in_prose_is_blocking():
    assert "block" in sev("Set the key `" + _OPENAI + "` in the environment.\n")


def test_secret_in_comment_is_review_not_block():
    found = sev(FIXTURES["comment"])
    assert "review" in found and "block" not in found


def test_secret_in_yaml_is_detected():
    assert sev(FIXTURES["yaml"], "config.yaml")


def test_env_example_value_is_review():
    """An .env.example with a value-shaped value is quarantined for review."""
    found = sev(FIXTURES["env_example"], ".env.example")
    assert "review" in found


def test_obvious_placeholder_is_not_noise():
    """`your-key-here` is the documented-safe form and must not be flagged.

    A scanner that flags the correct pattern trains people to add
    `# noqa` instead of fixing the file.
    """
    assert sev(FIXTURES["placeholder"], ".env.example") == []


def test_high_entropy_assignment_is_detected():
    assert sev(FIXTURES["assignment"], "settings.py")


def test_clean_document_produces_nothing():
    assert sev(FIXTURES["clean"]) == []


def test_connection_string_with_inline_credentials_blocks():
    assert "block" in sev('DATABASE_URL = "' + _DB + '"\n')


def test_jwt_is_review():
    # Assembled for the same reason as the shapes above: tests/ is a corpus
    # source, and a literal here would be a finding on the project's own suite.
    token = ("eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiJleGFtcGxlIn0" +
             "." + "c2lnbmF0dXJlLWV4YW1wbGU")
    assert "review" in sev('token = "' + token + '"\n')


# ---------------------------------------------------------------------------
# policy: block fails a build, review is quarantined
# ---------------------------------------------------------------------------

def test_blocked_property_only_for_block_severity():
    assert secrets.scan(FIXTURES["pem"], path="k.pem").blocked
    assert not secrets.scan(FIXTURES["comment"], path="c.py").blocked


def test_review_is_quarantined_not_dropped():
    res = secrets.scan(FIXTURES["comment"], path="c.py")
    assert res.needs_review and not res.blocked
    assert res.findings, "an uncertain finding must be recorded for review"


def test_findings_carry_path_and_line():
    res = secrets.scan("line one\nline two\n" + FIXTURES["aws"], path="a.py")
    assert res.findings
    # The path lives on the result, not on each finding, so a finding cannot be
    # detached from its location and reported without one.
    assert res.path == "a.py"
    assert all(f.line == 3 for f in res.findings)


# ---------------------------------------------------------------------------
# the value is never returned
# ---------------------------------------------------------------------------

def test_no_credential_shaped_literal_in_this_file():
    """The repository must not contain a string its own scanner would block.

    `tests/` is a corpus source. A blocked fixture would fail the next corpus
    freeze -- correctly, because the scanner cannot distinguish it from a leak.
    """
    import pathlib
    src = pathlib.Path(__file__).read_text()
    # Strip the assembled names so the check looks for *literals*, not the
    # variable definitions that build them.
    scanned = secrets.scan(src, path=__file__)
    assert not scanned.blocked, [f.rule for f in scanned.findings
                                 if f.severity is secrets.Severity.BLOCK]


def test_findings_never_contain_the_matched_text():
    marker = "EXAMPLEEXAMPLEEXAMPLE"
    res = secrets.scan(FIXTURES["pem"], path="k.pem")
    dumped = repr(res.findings) + repr(res.as_dict())
    assert marker not in dumped
    assert "PRIVATE KEY" not in dumped


def test_report_contains_no_values():
    results = {p: secrets.scan(t, path=p) for p, t in FIXTURES.items()}
    report = secrets.report(results)
    dumped = repr(report)
    for needle in ("EXAMPLEEXAMPLEEXAMPLE", "abcd1234efgh5678", "example-not-real-1"):
        assert needle not in dumped


def test_finding_has_no_value_attribute():
    """Structural guarantee: there is nowhere to put a value."""
    res = secrets.scan(FIXTURES["aws"], path="a.py")
    f = res.findings[0]
    assert not hasattr(f, "value")
    assert not hasattr(f, "match")
    assert not hasattr(f, "text")


# ---------------------------------------------------------------------------
# known-value scan (the Milestone 4 regression guard)
# ---------------------------------------------------------------------------

NEEDLE = "hunter2synthetic"


def test_known_value_scan_detects_a_supplied_value():
    assert secrets.known_value_scan("the value is hunter2synthetic here",
                                    [NEEDLE]) == [1]


def test_known_value_scan_reports_line_numbers_only():
    """Returns ints. There is no channel through which a value could leak."""
    hits = secrets.known_value_scan("a\nb\nvalue=" + NEEDLE + "\n", [NEEDLE])
    assert hits == [3]
    assert all(isinstance(h, int) for h in hits)
    assert NEEDLE not in repr(hits)


def test_known_value_scan_finds_every_occurrence():
    text = "hunter2synthetic\nclean\nhunter2synthetic\n"
    assert secrets.known_value_scan(text, [NEEDLE]) == [1, 3]


def test_known_value_scan_clean_text_returns_nothing():
    assert secrets.known_value_scan("nothing to see here", [NEEDLE]) == []


def test_known_value_scan_ignores_values_too_short_to_be_meaningful():
    assert secrets.known_value_scan("abc appears here", ["abc"]) == []

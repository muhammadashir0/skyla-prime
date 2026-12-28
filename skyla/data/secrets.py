"""Secret and privacy detection for training data.

Milestone 4 established, expensively, that the previous scanner could not see a
credential in prose. `scan_credentials` keyed on shapes like `password = "..."`,
so a value quoted inside a sentence -- ``a real assignment like '...'`` -- passed
cleanly, and did so for several milestones in a file that was in the training
corpus. It was found only by scanning for the specific value, which requires
already knowing it.

This module generalises the lesson. The failure was not one missing regex; it
was that the scanner assumed secrets have a fixed shape and a nearby key. In
real text they do not. A credential can appear:

  * in a comment, with no assignment form at all
  * in Markdown prose, quoted, as an example
  * in a config file, in YAML/TOML/INI/JSON form
  * in an `.env.example`, which is *supposed* to be safe and is not
  * in a fenced code block inside documentation
  * as a structured blob (JSON web token, PEM block, connection string)
  * in a test fixture, which is how things end up in CI logs

So detection here is layered:

  1. **Value-free reporting.** Findings carry a rule id, a path and line
     numbers. Never the matched text, not even truncated. A scanner that prints
     its findings becomes the leak it was meant to prevent.
  2. **Entropy scoring.** High-entropy tokens near secret-ish context are
     flagged even when no pattern matches. This is the generalisation that
     catches a credential with no recognisable prefix.
  3. **Quarantine, not panic.** Low-confidence matches are reported as
     `REVIEW` and are excluded from training pending a human decision. Silence
     and rejection are both wrong answers; the correct answer is "hold this".
  4. **Synthetic fixtures only.** Every test in `tests/data/` uses invented
     values. No real credential is written into a test, a docstring or a
     fixture file -- that would reproduce the exact defect being fixed.

The scanner is a filter, not a proof. It is documented as such, and
`known_value_scan` remains the only way to be sure about one specific value.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from enum import Enum

from .ids import sha256_text


class Severity(str, Enum):
    """How a finding should be treated.

    BLOCK  -- definite secret material; the document must not be ingested.
    REVIEW -- plausible secret; hold for a human, do not ingest automatically.
    INFO   -- a pattern that often co-occurs with secrets but is not one.
    """

    BLOCK = "block"
    REVIEW = "review"
    INFO = "info"


@dataclass(frozen=True)
class Finding:
    """One detection. Deliberately carries no matched text."""

    rule: str
    severity: Severity
    line: int
    detail: str = ""

    def as_dict(self) -> dict:
        return {"rule": self.rule, "severity": self.severity.value,
                "line": self.line, "detail": self.detail}


@dataclass
class ScanResult:
    path: str = ""
    findings: list[Finding] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return any(f.severity is Severity.BLOCK for f in self.findings)

    @property
    def needs_review(self) -> bool:
        return any(f.severity is Severity.REVIEW for f in self.findings)

    @property
    def clean(self) -> bool:
        return not self.findings

    def worst(self) -> Severity | None:
        for sev in (Severity.BLOCK, Severity.REVIEW, Severity.INFO):
            if any(f.severity is sev for f in self.findings):
                return sev
        return None

    def rule_ids(self) -> list[str]:
        return sorted({f.rule for f in self.findings})

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "clean": self.clean,
            "blocked": self.blocked,
            "needs_review": self.needs_review,
            "rules": self.rule_ids(),
            "findings": [f.as_dict() for f in self.findings],
        }


# ---------------------------------------------------------------------------
# rule set
# ---------------------------------------------------------------------------

# Ordered by confidence. Each entry is (rule id, severity, compiled pattern).
# The patterns never capture the value; they only have to match around it.

_RULES: list[tuple[str, Severity, re.Pattern]] = []


def _rule(rule_id: str, severity: Severity, pattern: str) -> None:
    _RULES.append((rule_id, severity, re.compile(pattern)))


# -- structured secret material ---------------------------------------------
_rule("private_key_block", Severity.BLOCK,
      r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY")
_rule("certificate_block", Severity.INFO,
      r"-----BEGIN CERTIFICATE")
_rule("putty_private_key", Severity.BLOCK,
      r"PuTTY-User-Key-File-\d")
_rule("age_identity", Severity.BLOCK,
      r"(?m)^AGE-SECRET-KEY-1[0-9A-Z]{20,}")
_rule("ssh_private_key_openssh", Severity.BLOCK,
      r"ssh-(?:rsa|ed25519)\s+AAAA[A-Za-z0-9+/]{40,}")

# -- provider-shaped tokens -------------------------------------------------
# Prefixes are stable enough to be a real signal.
_rule("aws_access_key_id", Severity.BLOCK, r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_rule("aws_secret_access_key", Severity.REVIEW,
      r"(?i)aws_?secret_?access_?key\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{40}")
_rule("github_token", Severity.BLOCK, r"\bgh[pousr]_[A-Za-z0-9]{20,}")
_rule("github_pat_v2", Severity.BLOCK, r"\bgithub_pat_[A-Za-z0-9_]{20,}")
_rule("slack_token", Severity.BLOCK, r"\bxox[baprs]-[A-Za-z0-9-]{10,}")
_rule("stripe_key", Severity.BLOCK, r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{20,}")
_rule("openai_key", Severity.BLOCK, r"\bsk-[A-Za-z0-9_-]{24,}")
_rule("anthropic_key", Severity.BLOCK, r"\bsk-ant-[A-Za-z0-9_-]{20,}")
_rule("google_api_key", Severity.BLOCK, r"\bAIza[0-9A-Za-z_-]{35}")
_rule("npm_token", Severity.BLOCK, r"\bnpm_[A-Za-z0-9]{36}\b")
_rule("pypi_token", Severity.BLOCK, r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{20,}")
_rule("jwt", Severity.REVIEW,
      r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")
_rule("connection_string", Severity.BLOCK,
      r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://"
      r"[^\s:/@]+:[^\s@/]+@")
_rule("basic_auth_url", Severity.REVIEW,
      r"(?i)\bhttps?://[^\s:/@]+:[^\s@/]{4,}@")

# -- assignment forms -------------------------------------------------------
# These are the shapes the old scanner handled. They still matter, but note the
# value group is a lookahead-only assertion where possible so nothing is
# captured.
_SECRET_WORDS = (r"(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|"
                 r"access[_-]?key|auth[_-]?token|client[_-]?secret|"
                 r"private[_-]?key|credential|passphrase|"
                 r"admin[_-]?password|db[_-]?password)")

_rule("assignment_quoted", Severity.BLOCK,
      _SECRET_WORDS + r"\s*[:=]\s*['\"](?!\$[({])(?=[^'\"]*\d)[^'\"]{8,}['\"]")
_rule("assignment_quoted_any", Severity.REVIEW,
      _SECRET_WORDS + r"\s*[:=]\s*['\"](?!\$[({])[^'\"]{12,}['\"]")
_rule("assignment_unquoted", Severity.REVIEW,
      _SECRET_WORDS + r"\s*[:=]\s*(?!\$[({]|\s*$)[A-Za-z0-9_\-+/=.]{12,}")
_rule("yaml_secret", Severity.REVIEW,
      r"(?m)^\s*" + _SECRET_WORDS + r"\s*:\s*[|>]?\s*\S{8,}\s*$")
_rule("ini_secret", Severity.REVIEW,
      r"(?m)^\s*" + _SECRET_WORDS + r"\s*=\s*\S{8,}\s*$")
_rule("json_secret", Severity.REVIEW,
      r"['\"]" + _SECRET_WORDS + r"['\"]\s*:\s*['\"](?!\$[({])[^'\"]{8,}['\"]")
_rule("http_header_auth", Severity.REVIEW,
      r"(?i)\b(?:authorization|proxy-authorization)\s*:\s*(?:bearer|basic)\s+\S+")
_rule("bearer_value", Severity.REVIEW,
      r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{20,}=*")

# -- prose and comment forms ------------------------------------------------
# This block is the actual fix. A credential quoted inside a sentence has no
# assignment operator anywhere near it.
_rule("quoted_in_prose", Severity.REVIEW,
      r"(?i)(?:password|passphrase|secret|credential|token)\s+"
      r"(?:is|was|of|like|reads?|equals?|set to)\s+['\"`][^'\"`\s]{8,}['\"`]")
_rule("quoted_in_prose_parenthetical", Severity.REVIEW,
      r"(?i)(?:password|passphrase|secret|credential|token)\s*"
      r"\((?:currently|which is|i\.e\.)[^)]*\)")
_rule("value_in_quotes_after_colon_prose", Severity.REVIEW,
      r"(?i)(?:use|using|with)\s+(?:the\s+)?(?:password|secret|token)\s*"
      r"['\"`][^'\"`\s]{8,}['\"`]")
_rule("comment_assignment", Severity.REVIEW,
      r"(?m)#.*" + _SECRET_WORDS + r"\s*[:=]\s*\S{8,}")
_rule("slash_comment_assignment", Severity.REVIEW,
      r"(?m)//.*" + _SECRET_WORDS + r"\s*[:=]\s*\S{8,}")
_rule("env_example_value", Severity.REVIEW,
      r"(?m)^\s*[A-Z][A-Z0-9_]*"
      r"(?:PASSWORD|PASSWD|SECRET|TOKEN|KEY|CREDENTIAL)[A-Z0-9_]*"
      r"\s*=\s*(?!\$\{|\$\(|$|x{4,}|\.\.\.|changeme|<|your-|<your)"
      r"\S{8,}")
_rule("curl_with_credential", Severity.REVIEW,
      r"(?i)curl[^\n]*\s(?:-u|--user)\s+\S+:\S+")

# -- privacy categories -----------------------------------------------------
# Not secrets, but material a training corpus should not carry.
_rule("email_address", Severity.INFO,
      r"\b[A-Za-z0-9._%+-]+@(?!example\.(?:com|org|net)|test\.|"
      r"localhost)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_rule("phone_number", Severity.INFO,
      r"(?m)^\s*\+?[0-9][0-9\s().-]{9,}[0-9]\s*$")
_rule("national_id_like", Severity.REVIEW,
      r"\b(?:ssn|social security|national insurance)\b[^\n]{0,20}"
      r"\b\d{3}[- ]?\d{2}[- ]?\d{4}\b")
_rule("card_number_like", Severity.REVIEW,
      r"\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13})\b")


# ---------------------------------------------------------------------------
# entropy
# ---------------------------------------------------------------------------

_ENTROPY_TOKEN = re.compile(r"[A-Za-z0-9+/=_\-]{20,}")
# Words that are long and high-entropy but obviously not secrets. Without this,
# base64 in documentation and long identifiers in code produce constant noise.
_BENIGN_HINTS = ("example", "sample", "placeholder", "download", "sha256sum",
                 "abcdef", "123456", "copyright", "readme", "changelog")


def shannon_entropy(value: str) -> float:
    """Bits per character. Random base64 is ~6; English prose is ~4.2."""
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(value)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _context_is_secretish(line: str) -> bool:
    lowered = line.lower()
    return any(w in lowered for w in (
        "password", "passwd", "secret", "token", "api", "key", "credential",
        "auth", "bearer", "private", "admin", "staging", "prod", "login",
    ))


def entropy_findings(text: str, *, min_entropy: float = 4.3,
                     min_length: int = 24) -> list[Finding]:
    """Flag high-entropy tokens that sit in a secret-ish context.

    This is what catches a credential with an unrecognised prefix. The context
    requirement is what keeps it usable: a random base64 blob in an HTML page
    is not interesting, but the same blob next to the word "token" is.
    """
    out: list[Finding] = []
    for lineno, line in enumerate(text.split("\n"), start=1):
        for m in _ENTROPY_TOKEN.finditer(line):
            tok = m.group(0)
            if len(tok) < min_length:
                continue
            low = tok.lower()
            if any(h in low for h in _BENIGN_HINTS):
                continue
            ent = shannon_entropy(tok)
            if ent < min_entropy:
                continue
            if not _context_is_secretish(line):
                continue
            out.append(Finding("high_entropy_in_secret_context", Severity.REVIEW,
                               lineno, f"entropy {ent:.2f} bits/char"))
            break            # one finding per line is enough to hold it
    return out


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def scan(text: str, *, path: str = "", entropy: bool = True) -> ScanResult:
    """Scan one document. Values are never returned.

    A document with any BLOCK finding must not be ingested. A document with a
    REVIEW finding is quarantined: it is not silently dropped, because a
    dropped document leaves no trace and the next person to add a similar file
    learns nothing.
    """
    result = ScanResult(path=path)
    if not text:
        return result

    for rule_id, severity, rx in _RULES:
        for m in rx.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            result.findings.append(Finding(rule_id, severity, line))

    if entropy:
        result.findings.extend(entropy_findings(text))

    # Stable, deduplicated ordering so two runs report identically.
    seen: set[tuple[str, int, str]] = set()
    unique: list[Finding] = []
    for f in sorted(result.findings, key=lambda x: (x.line, x.rule,
                                                    x.severity.value)):
        key = (f.rule, f.line, f.severity.value)
        if key in seen:
            continue
        seen.add(key)
        unique.append(f)
    result.findings = unique
    return result


def scan_files(paths: list[str], read=None) -> dict[str, ScanResult]:
    """Scan several paths. `read` is injectable for testing."""
    from pathlib import Path
    out: dict[str, ScanResult] = {}
    for p in paths:
        try:
            text = (read(p) if read else
                    Path(p).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        out[p] = scan(text, path=p)
    return out


def known_value_scan(text: str, known_values: list[str]) -> list[int]:
    """Line numbers where a *specific* known value appears.

    Kept in addition to rule-based scanning because it is the only method that
    can find a real credential quoted in prose with no surrounding signal --
    which is precisely the case that started this. Values are supplied by the
    caller, never stored, and never returned.
    """
    if not known_values:
        return []
    lines: set[int] = set()
    for value in known_values:
        if not value or len(value) < 4:
            continue
        start = 0
        while True:
            idx = text.find(value, start)
            if idx < 0:
                break
            lines.add(text.count("\n", 0, idx) + 1)
            start = idx + len(value)
    return sorted(lines)


def value_fingerprint(value: str) -> str:
    """A stable way to say "this is the value" without saying the value.

    Two registries can agree they concern the same credential by comparing
    fingerprints, without either storing the credential.
    """
    return sha256_text(value)[:16]


def report(results: dict[str, ScanResult]) -> dict:
    """Aggregate scan results for a manifest.

    Summarises by rule and severity. No matched text is included, by
    construction: ScannerResult does not hold any.
    """
    by_rule: dict[str, int] = {}
    by_severity: dict[str, int] = {"block": 0, "review": 0, "info": 0}
    blocked_files: list[str] = []
    review_files: list[str] = []
    for path, res in sorted(results.items()):
        for f in res.findings:
            by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
            by_severity[f.severity.value] += 1
        if res.blocked:
            blocked_files.append(path)
        elif res.needs_review:
            review_files.append(path)
    return {
        "schema": "skyla-secret-scan/1",
        "files_scanned": len(results),
        "by_rule": dict(sorted(by_rule.items())),
        "by_severity": by_severity,
        "blocked_files": blocked_files,
        "review_files": review_files,
        "note": ("Findings report rule ids, paths and line numbers only. "
                 "Matched values are never captured, stored or returned."),
    }

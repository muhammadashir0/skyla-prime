"""Controlled training-corpus policy for SKYLA Prime.

Replaces the previous unrestricted repository scan. The v0.1 corpus was built by
walking the whole tree and including anything with a text suffix, which had two
consequences this module fixes:

  1. **Evaluation artefacts became training data.** PRIME EVAL's source entered
     the corpus, and so did its report. A model trained on that corpus has read
     the rubric it is graded against. That is disqualifying for a clean
     experiment.
  2. **Adding a document silently changed the corpus.** Writing one .md file
     shifted the dataset fingerprint. Nothing recorded *which* sources were
     approved, so there was no way to tell a deliberate inclusion from an
     accident.

The policy is therefore an explicit allow-list of source roots with a stated
licence, plus an explicit deny-list that no allow-entry can override. A file is
included only if it matches an allow root, matches no deny rule, parses as
UTF-8, contains no credential pattern, and is non-empty.

Corpus versions are immutable: the version and fingerprint are derived from the
included content, and a manifest records exactly what was included, what was
excluded and why. A change in content produces a new version, never a silent
update to an old one.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# source policy
# ---------------------------------------------------------------------------

# Only these roots may contribute training text. Each declares its licence.
# A root not listed here is excluded, which is the safe default: adding a root
# is a deliberate, reviewable act.
APPROVED_SOURCES: dict[str, dict] = {
    "docs_root": {
        # Top-level markdown and the docs/ tree. A `*.md`-only glob silently
        # excluded every file under docs/, which made the corpus 180 documents
        # instead of the expected set and meant an approved-looking document in
        # docs/ did not change the fingerprint.
        #
        # NOTE: most top-level markdown in this repository is milestone and
        # audit reporting rather than documentation. Those files are denied
        # individually below, so this root is narrower in practice than it
        # looks. See the "self-inclusion" block in DENY_PATTERNS.
        "globs": ["docs/*.md", "docs/**/*.md", "README.md", "SECURITY.md"],
        "licence": "MIT",
        "holder": "Muhammad Ashir",
        "statement": "LICENSE (MIT License, Copyright (c) 2026 Muhammad Ashir)",
        "rationale": "Project documentation written for this repository.",
    },
    "source_code": {
        "globs": ["skyla/**/*.py"],
        "licence": "MIT",
        "holder": "Muhammad Ashir",
        "statement": "LICENSE (MIT License, Copyright (c) 2026 Muhammad Ashir)",
        "rationale": "First-party implementation source.",
    },
    "tests": {
        "globs": ["tests/**/*.py"],
        "licence": "MIT",
        "holder": "Muhammad Ashir",
        "statement": "LICENSE (MIT License, Copyright (c) 2026 Muhammad Ashir)",
        "rationale": "First-party test code.",
    },
    "scripts": {
        "globs": ["scripts/*.sh", "deploy/**/*.py"],
        "licence": "MIT",
        "holder": "Muhammad Ashir",
        "statement": "LICENSE (MIT License, Copyright (c) 2026 Muhammad Ashir)",
        "rationale": "First-party operational scripts.",
    },
}

# Deny rules. These win over any allow entry. Patterns are matched against the
# repository-relative POSIX path.
DENY_PATTERNS: list[tuple[str, str]] = [
    # Version control and caches
    (r"^\.git/", "version control internals"),
    (r"(^|/)__pycache__/", "compiled bytecode cache"),
    (r"(^|/)\.pytest_cache/", "test cache"),
    (r"(^|/)\.mypy_cache/", "type-check cache"),
    (r"(^|/)\.ruff_cache/", "linter cache"),
    (r"(^|/)\.arena/", "agent runtime state"),
    # Environments and build output
    (r"(^|/)\.venv/", "virtual environment"),
    (r"(^|/)venv/", "virtual environment"),
    (r"(^|/)node_modules/", "vendored dependencies"),
    (r"(^|/)build/", "build output"),
    (r"(^|/)dist/", "distribution output"),
    (r"(^|/)\.egg-info/", "packaging metadata"),
    # Model and training artefacts
    (r"^skyla/prime/artifacts/", "training artefacts: checkpoints and corpora"),
    (r"(^|/)checkpoints?/", "model checkpoints"),
    (r".*\.params\.json$", "model checkpoint"),
    (r"(^|/)qualification-results/", "generated benchmark output"),
    # Evaluation: this is the self-inclusion fix
    (r"^skyla/evaluation/", "PRIME EVAL source: excluded to prevent a model "
                            "training on the rubric it is graded against"),
    (r"^tests/evaluation/", "PRIME EVAL tests"),
    # Any top-level evaluation or milestone report, by pattern. Enumerating
    # exact filenames failed in practice: a new report named
    # PRIME_MODEL_EVALUATION_v0.2.md slipped through a `^PRIME_MODEL_EVALUATION$
    # rule and entered the corpus.
    (r"^[^/]*(?i:evaluation|milestone)[^/]*\.md$",
     "evaluation or milestone report"),
    (r"^[^/]*RESULTS[^/]*\.md$", "results report"),
    # Reports about the model or the evaluation apparatus. These describe how
    # the model is graded, so training on them is self-inclusion even when the
    # filename does not contain the word "evaluation".
    # Character classes, not scoped (?i:...) groups: a scoped group only applies
    # case-insensitivity to its own body, so "ASSURANCE_REPORT" needs the
    # class on every letter that can vary.
    (r"^[^/]*[Ee][Vv][Ii][Dd][Ee][Nn][Cc][Ee][^/]*\.md$", "evidence report"),
    (r"^[^/]*[Aa][Ss][Ss][Ee][Ss][Ss][Mm][Ee][Nn][Tt][^/]*\.md$",
     "assessment report"),
    (r"^[^/]*[Rr][Ee][Pp][Oo][Rr][Tt][^/]*\.md$", "report"),
    (r"^[^/]*[Pp][Aa][Cc][Kk][Aa][Gg][Ee][^/]*\.md$", "review package"),
    (r"^SKYLA_MODEL_V[0-9].*\.md$", "model milestone report"),
    (r"^CREDENTIAL_INVESTIGATION\.md$",
     "credential investigation: quotes a credential-generating command"),
    # Milestone reports about training stability, feasibility and configuration.
    # Found by running the control check, not by reviewing the rule list: the
    # first version of these rules missed PRIME_TRAINING_STABILITY.md and
    # PRIME_TRAINING_FEASIBILITY.md, so two reports describing the evaluation
    # apparatus were eligible for training.
    (r"^PRIME_[A-Z0-9_]*\.md$", "PRIME milestone report"),
    (r"^SKYLA_MODEL_[A-Z0-9_]*\.md$", "SKYLA milestone report"),
    (r"^SKYLA_MODEL_V[0-9].*\.md$", "milestone report on the model"),
    (r"^PRIME_EVAL.*\.md$", "PRIME EVAL artefact"),
    # Logs, temporaries, data dumps
    (r"(^|/)logs?/", "logs"),
    (r".*\.log$", "log file"),
    (r"(^|/)tmp/", "temporary files"),
    (r".*\.(tmp|bak|swp|orig)$", "temporary or backup file"),
    (r"^data/", "generated data"),
    # Experiment outputs. These are not under an approved root, so they are
    # already excluded, but an explicit rule means a future change to the
    # allow-list cannot quietly pull measured results into training data.
    (r"^experiments/", "experiment outputs and frozen corpus snapshot"),
    # Credentials and secrets, by kind
    (r".*\.(pem|key|crt|p12|pfx)$", "key material"),
    (r".*\.env(\..*)?$", "environment file"),
    (r"(^|/)\.netrc$", "credential file"),
    (r"(^|/)\.git-credentials$", "credential file"),
    (r".*id_(rsa|ed25519|ecdsa|dsa).*", "private key"),
]

# Files known to contain a credential and kept out of training regardless of
# what the scanner decides, until the owner confirms rotation. This is a
# belt-and-braces list: the scanner already flags them, but an explicit entry
# makes the exclusion intentional and auditable rather than incidental.
QUARANTINED_FILES: dict[str, str] = {
    "STAGING_ACCEPTANCE_REPORT.md":
        "contains a literal staging credential (see CREDENTIAL_INVESTIGATION.md); "
        "excluded until the owning service confirms rotation",
    "EGRESS_GATEWAY_DEPLOYMENT.md":
        "contains a credential assignment in a deployment example; excluded "
        "pending review",
}

# Credential patterns. Conservative: a false positive costs one document, a
# false negative puts a live secret into a training set.
CREDENTIAL_PATTERNS: dict[str, str] = {
    "private_key_block": r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY",
    "aws_access_key": r"AKIA[0-9A-Z]{16}",
    "github_token": r"gh[pousr]_[A-Za-z0-9]{20,}",
    "openai_key": r"sk-[A-Za-z0-9]{20,}",
    "slack_token": r"xox[baprs]-[A-Za-z0-9-]{10,}",
    # A literal assignment of a value that looks chosen by a human. The
    # negative lookahead excludes shell substitutions such as
    # `SECRET="$(openssl rand -hex 16)"`: a command that generates a secret at
    # runtime is not a stored secret, and flagging it makes the scanner
    # unusable on legitimate deployment documentation.
    "literal_password": (
        r"(?i)(?:password|passwd|secret|token)\s*[:=]\s*['\"](?!\$\()"
        r"(?=[^'\"]*\d)[^'\"]{8,}['\"]"
    ),
    "bearer_value": r"(?i)bearer\s+[A-Za-z0-9._-]{20,}",
}

_ALLOWED_SUFFIXES = {".md", ".py", ".sh", ".toml", ".cfg", ".yml", ".yaml"}


# ---------------------------------------------------------------------------
# decisions
# ---------------------------------------------------------------------------

@dataclass
class Decision:
    path: str
    included: bool
    source: str | None = None
    reason: str = ""
    sha256: str = ""
    n_chars: int = 0


def _match_glob(rel: str, pattern: str) -> bool:
    """Minimal glob supporting `*` and `**`, which is all the policy needs."""
    if pattern.startswith("**/"):
        return _match_glob(rel, pattern[3:]) or ("/" in rel and
                                                 _match_glob(rel.split("/", 1)[1],
                                                             pattern[3:]))
    if pattern.endswith("/**/*.py"):
        prefix = pattern[: -len("/**/*.py")]
        return rel.startswith(prefix + "/") and rel.endswith(".py")
    if pattern == "*.md":
        return "/" not in rel and rel.endswith(".md")
    import fnmatch
    return fnmatch.fnmatch(rel, pattern)


def source_for(rel: str) -> str | None:
    """The approved source that covers this path, or None."""
    for name, spec in APPROVED_SOURCES.items():
        for pattern in spec["globs"]:
            if _match_glob(rel, pattern):
                return name
    return None


def deny_reason(rel: str) -> str | None:
    """Why this path is denied, or None if it is not denied.

    Explicit quarantine is checked first. A quarantined file usually matches a
    generic rule as well, and the specific reason ("contains a literal staging
    credential") is the one an auditor needs to see; falling through to
    "report" would hide why the file is really excluded.
    """
    if rel in QUARANTINED_FILES:
        return QUARANTINED_FILES[rel]
    for pattern, reason in DENY_PATTERNS:
        if re.search(pattern, rel):
            return reason
    return None


def scan_credentials(text: str) -> dict[str, list[int]]:
    """{pattern: [line numbers]}. Values are never returned."""
    out: dict[str, list[int]] = {}
    for name, rx in CREDENTIAL_PATTERNS.items():
        lines = sorted({text[: m.start()].count("\n") + 1
                        for m in re.finditer(rx, text)})
        if lines:
            out[name] = lines
    return out


def decide(rel: str, root: Path) -> Decision:
    """Apply the policy to one repository-relative path."""
    denied = deny_reason(rel)
    if denied:
        return Decision(path=rel, included=False, reason=f"denied: {denied}")

    src = source_for(rel)
    if src is None:
        return Decision(path=rel, included=False,
                        reason="not under any approved source root")

    path = root / rel
    if not path.is_file():
        return Decision(path=rel, included=False, reason="not a regular file")
    if path.suffix not in _ALLOWED_SUFFIXES:
        return Decision(path=rel, included=False,
                        reason=f"suffix {path.suffix} not in the allowed set")

    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        return Decision(path=rel, included=False,
                        reason=f"unreadable: {type(exc).__name__}")

    if not text.strip():
        return Decision(path=rel, included=False, reason="empty")

    creds = scan_credentials(text)
    if creds:
        detail = "; ".join(f"{k} line(s) {v}" for k, v in sorted(creds.items()))
        return Decision(path=rel, included=False,
                        reason=f"credential pattern: {detail}")

    return Decision(path=rel, included=True, source=src,
                    sha256=hashlib.sha256(text.encode()).hexdigest(),
                    n_chars=len(text))


# ---------------------------------------------------------------------------
# corpus assembly
# ---------------------------------------------------------------------------

@dataclass
class CorpusVersion:
    """An immutable corpus snapshot, identified by its content."""
    version: str
    fingerprint: str
    documents: list[Decision]
    excluded: list[Decision]
    sources: dict
    root: str = ""
    root_commit: str = ""
    notes: str = ""

    @property
    def n_docs(self) -> int:
        return len(self.documents)

    @property
    def n_chars(self) -> int:
        return sum(d.n_chars for d in self.documents)

    def text(self, separator: str = "\n") -> str:
        """Concatenated corpus text with per-file markers.

        Markers keep documents from running together, which otherwise teaches a
        spurious boundary correlation.
        """
        chunks = []
        for d in self.documents:
            body = (Path(self.root) / d.path).read_text(encoding="utf-8")
            chunks.append(f"<|file:{d.path}|>\n{body}\n<|endfile|>\n")
        return "".join(chunks)

    def manifest(self) -> dict:
        return {
            "schema": "skyla-corpus/2",
            "version": self.version,
            "fingerprint": self.fingerprint,
            "rule": ("content-addressed: version and fingerprint derive from "
                     "the sorted (path, sha256) list of included documents"),
            "root_commit": self.root_commit,
            "notes": self.notes,
            "n_docs": self.n_docs,
            "n_chars": self.n_chars,
            "sources": self.sources,
            "included": [{"path": d.path, "sha256": d.sha256,
                          "chars": d.n_chars, "source": d.source}
                         for d in self.documents],
            "excluded": [{"path": d.path, "reason": d.reason}
                         for d in self.excluded],
        }


def _content_fingerprint(docs: list[Decision]) -> str:
    h = hashlib.sha256()
    for d in sorted(docs, key=lambda x: x.path):
        h.update(f"{d.path}\x00{d.sha256}\n".encode())
    return h.hexdigest()


def build_corpus_version(root: str | Path, *, commit: str = "",
                         notes: str = "") -> CorpusVersion:
    """Apply the policy to the whole tree and return a versioned corpus."""
    base = Path(root)
    candidates: list[str] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        candidates.append(path.relative_to(base).as_posix())

    included: list[Decision] = []
    excluded: list[Decision] = []
    for rel in candidates:
        d = decide(rel, base)
        (included if d.included else excluded).append(d)

    fp = _content_fingerprint(included)
    # Version is derived from content, never assigned by hand: two corpora with
    # the same version must have the same content.
    version = f"v2-{fp[:12]}"
    return CorpusVersion(version=version, fingerprint=fp, documents=included,
                         excluded=excluded, sources=APPROVED_SOURCES,
                         root=str(base), root_commit=commit, notes=notes)


def verify_immutability(manifest: dict, current: CorpusVersion) -> None:
    """Raise if the corpus changed under a fixed version.

    The failure this prevents: a report is added, the corpus shifts, and an
    experiment is re-run against different data while still quoting the old
    version.
    """
    if manifest.get("version") == current.version:
        if manifest.get("fingerprint") != current.fingerprint:
            raise ValueError(
                f"corpus version {current.version} has changed content "
                f"({manifest.get('fingerprint')} -> {current.fingerprint})"
            )
        return
    raise ValueError(
        f"corpus version mismatch: manifest says {manifest.get('version')}, "
        f"tree is {current.version}"
    )


# ---------------------------------------------------------------------------
# known-secret matching
# ---------------------------------------------------------------------------

def known_secret_scan(text: str, known_values: list[str]) -> list[int]:
    """Line numbers where any *known* secret value appears verbatim.

    Complements `scan_credentials`. Shape-based scanning finds secrets it has a
    pattern for; this finds a specific value anywhere, including in prose or a
    comment where there is no `key =` prefix for the shape rules to key on.

    That gap is not hypothetical. The staging credential sat in a comment in
    `skyla/evaluation/datasets.py` for several milestones, in a file the
    shape scanner passed cleanly, because the sentence was "a real assignment
    like '<value>'" with nothing for the pattern to anchor to.

    Values are supplied by the caller and are never stored, logged or returned;
    only line numbers come back.
    """
    if not known_values:
        return []
    lines: set[int] = set()
    for value in known_values:
        if not value:
            continue
        start = 0
        while True:
            idx = text.find(value, start)
            if idx < 0:
                break
            lines.add(text.count("\n", 0, idx) + 1)
            start = idx + len(value)
    return sorted(lines)

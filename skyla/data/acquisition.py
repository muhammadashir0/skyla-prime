"""Real acquisition: fetch a pinned artefact, verify it, extract governed text.

Milestone 6 built the ingestion pipeline and proved it on data that was already
in the repository. This module does the part that requires the network: it
fetches a specific commit of a specific repository, verifies the bytes against a
recorded hash, and extracts documents under a per-source licence policy.

Three properties matter more than the downloading.

**1. Pinned, never floating.** Every acquisition names a commit SHA. A branch
name resolves to whatever it points at today, so a corpus built from `master` is
a corpus nobody can rebuild. The tarball hash is recorded too: GitHub's codeload
archives are deterministic for a given commit, and recording the hash makes that
assumption checkable rather than assumed.

**2. The licence is a policy, not a string.** Each source carries an
`ExtractionPolicy` that says which files may be taken and which must be left
behind. The policy exists because of a specific finding: 557 of TheAlgorithms'
1608 files cite Wikipedia, so an MIT repository licence does not reach most of
its prose. The policy excludes those files by rule, and the exclusion is counted.

**3. Nothing is admitted on this module's authority.** Extraction produces
`SourceDocument` records; promotion into a dataset still goes through
`ingest.assess()`, the secret scanner, the review gate and the holdout gate. An
acquisition module that could write a dataset directly would be a bypass.
"""

from __future__ import annotations

import hashlib
import io
import re
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

from .ids import sha256_json, sha256_text


class AcquisitionError(RuntimeError):
    """A source could not be acquired, verified or extracted as specified."""


#: GitHub tarballs are the only network route this environment permits
#: (codeload.github.com). Recorded so a future operator knows what was used.
CODELOAD = "https://codeload.github.com/{repo}/tar.gz/{ref}"


@dataclass(frozen=True)
class ExtractionPolicy:
    """Which files a source may contribute, and on what terms.

    `include` and `exclude` are regular expressions matched against the path
    inside the archive. A file is taken when it matches `include` and matches no
    `exclude`. `exclude_reason` gives a short label per exclusion rule so the
    report can say *why* 557 files were left behind rather than just that they
    were.
    """

    include: tuple[str, ...]
    exclude: tuple[tuple[str, str], ...] = ()
    max_bytes: int = 2_000_000
    #: Strip a leading HTML comment or YAML front matter block.
    strip_leading_comment: bool = False
    #: Rules tested against the decoded *text*, not the path. This is the field
    #: that matters for provenance: a file's attribution usually appears in its
    #: docstring, not its name, so a path-only check would admit derived text.
    content_exclude: tuple[tuple[str, str], ...] = ()

    def verdict(self, path: str) -> tuple[bool, str]:
        if not any(re.search(p, path) for p in self.include):
            return False, "not_in_include_set"
        for pattern, reason in self.exclude:
            if re.search(pattern, path):
                return False, reason
        return True, "included"

    def content_verdict(self, text: str) -> tuple[bool, str]:
        for pattern, reason in self.content_exclude:
            if re.search(pattern, text, re.I):
                return False, reason
        return True, "included"


@dataclass
class SourceDocument:
    """One extracted document, before any dataset admits it."""

    doc_id: str
    path: str
    text: str
    text_sha256: str
    byte_length: int
    source_id: str
    licence_id: str
    domain: str
    language: str

    @property
    def n_words(self) -> int:
        return len(self.text.split())


@dataclass
class AcquisitionResult:
    """Everything one source contributed, plus everything it did not."""

    source_id: str
    repo: str
    commit: str
    tarball_sha256: str
    url: str
    licence_id: str
    documents: list[SourceDocument] = field(default_factory=list)
    excluded: dict[str, int] = field(default_factory=dict)
    skipped_examples: list[dict] = field(default_factory=list)

    @property
    def n_documents(self) -> int:
        return len(self.documents)

    @property
    def n_bytes(self) -> int:
        return sum(d.byte_length for d in self.documents)

    def fingerprint(self) -> str:
        return sha256_json({
            "source_id": self.source_id, "commit": self.commit,
            "tarball": self.tarball_sha256,
            "documents": sorted([d.path, d.text_sha256]
                                for d in self.documents),
        })

    def as_dict(self) -> dict:
        return {
            "source_id": self.source_id, "repo": self.repo,
            "commit": self.commit, "url": self.url,
            "tarball_sha256": self.tarball_sha256,
            "licence_id": self.licence_id,
            "n_documents": self.n_documents, "n_bytes": self.n_bytes,
            "excluded": dict(sorted(self.excluded.items())),
            "fingerprint": self.fingerprint(),
            "documents": sorted(
                ({"path": d.path, "domain": d.domain, "language": d.language,
                  "words": d.n_words, "sha256": d.text_sha256}
                 for d in self.documents), key=lambda r: r["path"]),
        }


# ---------------------------------------------------------------------------
# verification
# ---------------------------------------------------------------------------

def verify_archive(path: str | Path, expected_sha256: str) -> str:
    """Confirm an archive's bytes match the recorded hash.

    A mismatch means the artefact is not the one that was adjudicated. That is a
    refusal, not a warning: a source whose bytes changed after licensing review
    is a source that has not been reviewed.
    """
    data = Path(path).read_bytes()
    got = hashlib.sha256(data).hexdigest()
    if got != expected_sha256:
        raise AcquisitionError(
            f"{Path(path).name}: sha256 {got[:16]}… does not match the recorded "
            f"{expected_sha256[:16]}…. The artefact is not the reviewed one.")
    return got


def _strip_dot_prefix(name: str) -> str:
    """Remove a leading `./` from an archive member name.

    Not `name.lstrip("./")`: `lstrip` removes any of the characters `.` and `/`
    from the left, so it turns `"../../etc/passwd"` into `"etc/passwd"` and
    silently disarms the traversal check that runs on the result. The prefix
    form is what was meant.
    """
    while name.startswith("./"):
        name = name[2:]
    return name


def _norm(line: str) -> str:
    return line.replace("\r\n", "\n").replace("\r", "\n")


def extract_archive(archive: str | Path, policy: ExtractionPolicy, *,
                    source_id: str, licence_id: str, domain: str,
                    language: str = "en", strip_prefix: bool = True,
                    require_licence_file: str = "") -> AcquisitionResult:
    """Read text out of a pinned tarball under a policy.

    Refuses the whole archive on path traversal, absolute members and symlinks,
    on the same reasoning as `ingest.read_archive`: a partial extraction of a
    hostile archive is not resumable.
    """
    path = Path(archive)
    docs: list[SourceDocument] = []
    excluded: dict[str, int] = {}
    licence_seen = not require_licence_file
    prefix = ""

    with tarfile.open(path, "r:gz") as tf:
        members = tf.getmembers()
        for m in members:
            name = _strip_dot_prefix(m.name)
            if not prefix and strip_prefix and "/" in name:
                prefix = name.split("/", 1)[0] + "/"
            if m.issym() or m.islnk():
                raise AcquisitionError(f"{name}: archive contains links")
            if name.startswith("/") or ".." in Path(name).parts:
                raise AcquisitionError(f"{name}: escapes the archive root")

        for m in members:
            if not m.isfile():
                continue
            name = _strip_dot_prefix(m.name)
            rel = name[len(prefix):] if prefix and name.startswith(prefix) else name
            if require_licence_file and Path(rel).name == require_licence_file:
                licence_seen = True
            ok, reason = policy.verdict(rel)
            if not ok:
                excluded[reason] = excluded.get(reason, 0) + 1
                continue
            if m.size > policy.max_bytes:
                excluded["exceeds_size_cap"] = excluded.get("exceeds_size_cap", 0) + 1
                continue
            raw = tf.extractfile(m)
            if raw is None:
                continue
            try:
                text = _norm(raw.read().decode("utf-8"))
            except UnicodeDecodeError:
                excluded["not_utf8"] = excluded.get("not_utf8", 0) + 1
                continue
            clean, why = policy.content_verdict(text)
            if not clean:
                excluded[why] = excluded.get(why, 0) + 1
                continue
            if policy.strip_leading_comment:
                text = _strip_leading_comment(text)
            if not text.strip():
                excluded["empty_after_strip"] = excluded.get("empty_after_strip", 0) + 1
                continue
            docs.append(SourceDocument(
                doc_id=f"{source_id}#{rel}", path=rel, text=text,
                text_sha256=sha256_text(text), byte_length=len(text.encode()),
                source_id=source_id, licence_id=licence_id, domain=domain,
                language=language))

    if require_licence_file and not licence_seen:
        raise AcquisitionError(
            f"{path.name} does not contain {require_licence_file}; the licence "
            f"that was adjudicated is not present in the artefact")
    if not docs:
        raise AcquisitionError(f"{path.name}: the policy admitted no documents")

    docs.sort(key=lambda d: d.path)
    return AcquisitionResult(
        source_id=source_id, repo="", commit="",
        tarball_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        url="", licence_id=licence_id, documents=docs, excluded=excluded)


_LEADING_COMMENT = re.compile(r"\A\s*<!--.*?-->", re.S)


def _strip_leading_comment(text: str) -> str:
    """Remove a leading HTML comment citation block, keeping the body.

    Used for texts whose provenance is stated in a comment at the top. The
    citation is captured into the source manifest separately; leaving it inline
    would teach the model to emit scan-leaf references.
    """
    return _LEADING_COMMENT.sub("", text, count=1).lstrip("\n")


# ---------------------------------------------------------------------------
# per-source policies
# ---------------------------------------------------------------------------

def euclid_policy() -> ExtractionPolicy:
    """Heath's 1908 Euclid, from `heath/`.

    Only `heath/` is taken. The repository's commentary, figures and Lean
    proofs are CC BY 4.0 and Apache-2.0 respectively -- both usable, but each
    needs its own attribution record, and the Lean proofs are code rather than
    mathematical prose. Taking one clearly-licensed subtree keeps the licence
    claim exact.
    """
    return ExtractionPolicy(
        include=(r"^heath/.*\.md$",),
        strip_leading_comment=True)


def biology_policy() -> ExtractionPolicy:
    """Manuscript chapters from the CC BY 4.0 biology textbook.

    The text is CC BY 4.0; the code is Apache-2.0. Only `docs/manuscript/` is
    taken, and inside it only chapter prose -- not the lab packets, question
    banks, appendices or authoring instructions, which are outline material
    rather than the knowledge the corpus is acquiring.

    Attribution is required by CC BY 4.0 and is recorded per document in the
    manifest.
    """
    return ExtractionPolicy(
        include=(r"^docs/manuscript/unit_[^/]+/[a-z_]+\.md$",),
        exclude=((r"/AGENTS\.md$", "authoring_instructions"),
                 (r"/README\.md$", "navigation_index")),
        max_bytes=400_000)


def algorithm_policy(topics: tuple[str, ...] = ("maths", "physics")) -> ExtractionPolicy:
    """TheAlgorithms/Python, restricted to files with clean provenance.

    The repository is MIT, but 135 of its 211 `maths/` files and 33 of its 47
    `physics/` files carry an explicit Wikipedia attribution in their docstring.
    Wikipedia prose is CC BY-SA, which the MIT root licence does not relicense.
    Those files are excluded by rule -- this is the bundled-third-party-material
    check from Milestone 6, applied to a real source and finding something.

    Tests are excluded (they duplicate the code's own doctests) and `__init__`
    files carry no content.
    """
    return ExtractionPolicy(
        include=(r"^(?:%s)/[^/]+\.py$" % "|".join(topics),),
        exclude=((r"^(?:%s)/test_" % "|".join(topics), "is_a_test_file"),
                 (r"/__init__\.py$", "no_content")),
        # Tested against the text. `wikipedia` appears in docstrings as an
        # attribution line; the prose around it is CC BY-SA and cannot be
        # relicensed by the repository's MIT licence.
        content_exclude=((r"wikipedia", "derived_from_wikipedia_cc_by_sa"),))


def dialogue_policy(languages: tuple[str, ...]) -> ExtractionPolicy:
    """ChatterBot dialogue corpora, one document per (language, category).

    Each YAML file holds a category's conversation pairs. The unit of knowledge
    here is the pair, so pairs are rendered as "A: …\\nB: …" blocks and grouped
    per file -- a document the model can learn dialogue structure from.
    """
    return ExtractionPolicy(
        include=tuple(r"^chatterbot_corpus/data/%s/.*\.yml$" % l for l in languages),
        max_bytes=2_000_000)


# ---------------------------------------------------------------------------
# dialogue corpora
# ---------------------------------------------------------------------------

def extract_dialogue(archive: str | Path, policy: ExtractionPolicy, *,
                     source_id: str, licence_id: str) -> AcquisitionResult:
    """Read ChatterBot-style dialogue YAML into one document per file.

    The unit of content in this source is a conversation *pair*, not a file, so
    each pair is rendered as a two-line block and all pairs in one category file
    become one document. That keeps document-level deduplication meaningful: a
    category is a coherent dialogue topic, whereas a single pair is too short to
    carry structure.

    Two guards matter here. Pairs are prefixed by speaker so the model sees a
    turn structure rather than undifferentiated text. And a file whose language
    cannot be confirmed from its directory is refused rather than guessed --
    the multilingual claim has to rest on the source's own organisation.
    """
    import yaml

    path = Path(archive)
    docs: list[SourceDocument] = []
    excluded: dict[str, int] = {}
    n_pairs = 0
    prefix = ""

    with tarfile.open(path, "r:gz") as tf:
        members = [m for m in tf.getmembers() if m.isfile()]
        for m in members:
            name = _strip_dot_prefix(m.name)
            if not prefix and "/" in name:
                prefix = name.split("/", 1)[0] + "/"
            if name.startswith("/") or ".." in Path(name).parts:
                raise AcquisitionError(f"{name}: escapes the archive root")
        for m in members:
            rel = _strip_dot_prefix(m.name)
            if prefix and rel.startswith(prefix):
                rel = rel[len(prefix):]
            ok, reason = policy.verdict(rel)
            if not ok:
                excluded[reason] = excluded.get(reason, 0) + 1
                continue
            raw = tf.extractfile(m)
            if raw is None:
                continue
            try:
                payload = yaml.safe_load(raw.read().decode("utf-8"))
            except Exception:  # noqa: BLE001 - malformed YAML is a skip
                excluded["invalid_yaml"] = excluded.get("invalid_yaml", 0) + 1
                continue
            pairs = (payload or {}).get("conversations") or []
            # The language is the directory name; it comes from the source's
            # own layout, not from a detector run on the text.
            parts = rel.split("/")
            language = parts[-2] if len(parts) >= 2 else "unknown"
            lines = []
            for pair in pairs:
                if not isinstance(pair, list) or len(pair) < 2:
                    continue
                said = " ".join(str(x).strip() for x in pair if str(x).strip())
                if not said:
                    continue
                turns = [f"{'AB'[i % 2]}: {str(t).strip()}"
                         for i, t in enumerate(pair) if str(t).strip()]
                lines.append("\n".join(turns))
            if not lines:
                excluded["no_conversation_pairs"] = \
                    excluded.get("no_conversation_pairs", 0) + 1
                continue
            n_pairs += len(lines)
            text = f"# {language} dialogue: {Path(rel).stem}\n\n" + "\n\n".join(lines)
            docs.append(SourceDocument(
                doc_id=f"{source_id}#{rel}", path=rel, text=text,
                text_sha256=sha256_text(text), byte_length=len(text.encode()),
                source_id=source_id, licence_id=licence_id,
                domain="language", language=language))

    if not docs:
        raise AcquisitionError(f"{path.name}: no dialogue documents produced")
    docs.sort(key=lambda d: (d.language, d.path))
    result = AcquisitionResult(
        source_id=source_id, repo="", commit="",
        tarball_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        url="", licence_id=licence_id, documents=docs, excluded=excluded)
    result.excluded = dict(sorted(excluded.items()))
    return result

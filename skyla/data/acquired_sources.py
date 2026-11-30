"""The seven Milestone 7 sources, with licences read from the artefacts.

Milestone 6's catalog recorded twelve *candidates* with licence positions based
on published statements. This module records what was actually acquired. The
distinction is the whole point of the milestone: an approved candidate is not an
acquired dataset, and a licence page is not a licence file.

Every source here was pinned to a commit, downloaded as a tarball, hashed, and
its licence read out of the archive. `verify_licence_file()` re-reads that file
and confirms it still contains the expected terms, so the licence claim is a
checked property of the bytes rather than a note in a report.

What the licences are, and what they force
------------------------------------------
    PD-US        Heath's 1908 Euclid translation. Expired copyright.
    CC-BY-4.0    biology textbook prose; MIT prose in the algorithms repo is
                 excluded where it derives from CC BY-SA Wikipedia text.
    MIT          TheAlgorithms code, minus the Wikipedia-derived files.
    BSD-3-Clause ChatterBot dialogue corpora.

None is share-alike, so no acquisition here propagates a copyleft obligation to
model weights. That was a selection criterion, not a coincidence.
"""

from __future__ import annotations

from dataclasses import dataclass

from .sources import Source, SourceRegistry


COLLECTED_ON = "2026-11-21"


@dataclass(frozen=True)
class Acquired:
    """One pinned artefact and the terms it was taken under."""

    source_id: str
    name: str
    repo: str
    commit: str
    archive: str
    tarball_sha256: str
    licence_id: str
    licence_file: str
    licence_must_contain: tuple[str, ...]
    category: str
    primary_domain: str
    description: str
    restrictions: tuple[str, ...] = ()

    @property
    def url(self) -> str:
        return f"https://codeload.github.com/{self.repo}/tar.gz/{self.commit}"

    @property
    def origin(self) -> str:
        return f"https://github.com/{self.repo}@{self.commit}"

    def as_dict(self) -> dict:
        return {
            "source_id": self.source_id, "name": self.name, "repo": self.repo,
            "commit": self.commit, "archive": self.archive,
            "tarball_sha256": self.tarball_sha256,
            "licence_id": self.licence_id,
            "licence_file": self.licence_file,
            "category": self.category, "primary_domain": self.primary_domain,
            "url": self.url, "collected_on": COLLECTED_ON,
            "restrictions": list(self.restrictions),
        }


SOURCES: tuple[Acquired, ...] = (
    Acquired(
        source_id="src7-euclid-heath",
        name="Euclid's Elements, Heath translation (1908)",
        repo="dodecaplex-co/stoicheia",
        commit="9bfc72d8386a77a01039ef254ece0b51136ec24d",
        archive="stoicheia.tar.gz",
        tarball_sha256="307becf5327ffebcfc2f8d9d41dd1c11edfb60203fcde83f9ca7307b36c082ba",
        licence_id="PD-US",
        licence_file="LICENSE-PROSE.md",
        licence_must_contain=("public domain",),
        category="public_domain_literature",
        primary_domain="mathematics",
        description=("T. L. Heath's 1908 English translation of Euclid's "
                     "Elements, 102 propositions across Books I-III, each with "
                     "the enunciation, construction, proof and conclusion."),
        restrictions=(
            "public-domain status is asserted for the 1908 Heath translation; "
            "the repository's own commentary is CC BY 4.0 and was not taken",
            "the Lean formalisation in the same repository is Apache-2.0 and "
            "was not taken",
        ),
    ),
    Acquired(
        source_id="src7-biology-textbook",
        name="Introduction to Biology: A Generative Approach",
        repo="docxology/biology_textbook",
        commit="9e3e4678de0f7dedc6393f3097e931bd972f647e",
        archive="biology-textbook.tar.gz",
        tarball_sha256="38322da39cc98cd95f0e37bb25a4f5bbe3162b09dba4423ae86826b8bb77c157",
        licence_id="CC-BY-4.0",
        licence_file="LICENSE-CONTENT",
        licence_must_contain=("Attribution 4.0 International",),
        category="open_educational",
        primary_domain="science",
        description=("Introductory biology manuscript, 44 chapters across units "
                     "0-X covering biochemistry, cell biology, genetics, "
                     "evolution, physiology and ecology."),
        restrictions=(
            "attribution required: the textbook and its authors",
            "the code in the same repository is Apache-2.0 and was not taken",
            "the source states that synthetic output is not empirical "
            "validation; its content is pedagogical, not primary research",
        ),
    ),
    Acquired(
        source_id="src7-algorithms-python",
        name="TheAlgorithms/Python (mathematics and physics subsets)",
        repo="TheAlgorithms/Python",
        commit="30507bbe41397065728167fb09aa820f9fce8dc7",
        archive="thealgorithms-python.tar.gz",
        tarball_sha256="034f7f7cbcef84bccb96b9169cfd812ba9c83bffac4b248e88bf60f04b738947",
        licence_id="MIT",
        licence_file="LICENSE.md",
        licence_must_contain=("MIT License",),
        category="open_source_code",
        primary_domain="mathematics",
        description=("Educational implementations of mathematical and physical "
                     "algorithms with explanatory docstrings and doctests, "
                     "restricted to the maths/ and physics/ trees."),
        restrictions=(
            "130 files in these trees cite Wikipedia and were excluded: "
            "Wikipedia prose is CC BY-SA and the repository's MIT licence does "
            "not relicense it",
            "doctests are executable examples, not independently verified "
            "mathematical claims",
        ),
    ),
    Acquired(
        source_id="src7-dialogue-corpus",
        name="ChatterBot multilingual dialogue corpus",
        repo="gunthercox/chatterbot-corpus",
        commit="eec45b284424c9784a5baab78368b1a9ff3b656f",
        archive="chatterbot-corpus.tar.gz",
        tarball_sha256="9f7f167d3569e8f1fdcc6c2e2f58be837f0b02a5a8ed6985d64ce6cfda4acf3c",
        licence_id="BSD-3-Clause",
        licence_file="license.md",
        licence_must_contain=("Redistribution and use in source and binary forms",),
        category="open_educational",
        primary_domain="language",
        description=("Short conversational exchanges in 28 languages, grouped "
                     "by category (greetings, food, health, history, ...). "
                     "The multilingual material in this milestone."),
        restrictions=(
            "conversational fragments, 1-4 turns; not prose and not a "
            "demonstration of fluency",
            "language is taken from the source's own directory layout, not "
            "detected, so a claim per language rests on the source",
        ),
    ),
)


def by_id(source_id: str) -> Acquired:
    for s in SOURCES:
        if s.source_id == source_id:
            return s
    raise KeyError(f"unknown acquired source {source_id!r}")


def registry() -> SourceRegistry:
    """Register the acquired sources for use by `registry.build()`."""
    reg = SourceRegistry()
    for s in SOURCES:
        reg.add(Source(
            name=s.source_id,
            category=s.category,
            licence_id=s.licence_id,
            origin=s.origin,
            collection_method=(
                f"pinned tarball from codeload.github.com at commit {s.commit}, "
                f"sha256 {s.tarball_sha256[:16]}…, extracted under a policy "
                f"that excludes derived and non-textual files"),
            collected_on=COLLECTED_ON,
            attribution=_attribution(s),
            restrictions=list(s.restrictions),
            commercial_ok=True,
            reviewed_by="milestone-7 knowledge acquisition review",
            reviewed_on=COLLECTED_ON,
            source_id=s.source_id,
            provenance_hash=s.tarball_sha256,
        ))
    return reg


def _attribution(s: Acquired) -> str:
    if s.licence_id == "PD-US":
        return ("Public domain. T. L. Heath, The Thirteen Books of Euclid's "
                "Elements (Cambridge University Press, 1908). Transcribed by "
                "the Stoicheia project (dodecaplex-co/stoicheia).")
    if s.licence_id == "CC-BY-4.0":
        return ("CC BY 4.0. Introduction to Biology: A Generative Approach, "
                "docxology/biology_textbook. Attribution required on "
                "redistribution.")
    if s.licence_id == "MIT":
        return ("MIT. Copyright (c) TheAlgorithms and contributors. Notice "
                "retained.")
    if s.licence_id == "BSD-3-Clause":
        return ("BSD-3-Clause. Copyright (c) 2017, Gunther Cox. Notice "
                "retained; the author's name may not be used to endorse "
                "derived products.")
    return s.name


def verify_licence_file(archive_path, source: Acquired) -> dict:
    """Re-read the licence file out of the artefact and confirm its terms.

    A licence claim that is not re-checked against the bytes is a claim about a
    web page. This reads the file from the archive, confirms each required
    phrase is present, and hashes the file so the exact version reviewed is
    recorded.
    """
    import hashlib
    import tarfile
    from pathlib import Path

    with tarfile.open(Path(archive_path), "r:gz") as tf:
        target = None
        for m in tf.getmembers():
            if m.isfile() and Path(m.name).name == source.licence_file:
                target = m
                break
        if target is None:
            return {"ok": False, "reason": f"{source.licence_file} not in archive"}
        raw = tf.extractfile(target).read()
    text = raw.decode("utf-8", errors="replace")
    missing = [p for p in source.licence_must_contain
               if p.lower() not in text.lower()]
    return {
        "ok": not missing,
        "licence_file": source.licence_file,
        "licence_sha256": hashlib.sha256(raw).hexdigest(),
        "expected_phrases": list(source.licence_must_contain),
        "missing": missing,
    }


def manifest() -> dict:
    return {
        "schema": "skyla-acquired-sources/1",
        "collected_on": COLLECTED_ON,
        "n_sources": len(SOURCES),
        "sources": [s.as_dict() for s in SOURCES],
        "note": ("Every source is pinned to a commit and its licence read from "
                 "the artefact. None is share-alike. No paid source, no "
                 "scraped page, no access control bypassed."),
    }

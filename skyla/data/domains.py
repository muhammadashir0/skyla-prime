"""The knowledge-domain taxonomy.

Requirement 3 asks for a balanced general-purpose taxonomy across seven areas,
and for it to *evolve without changing existing frozen datasets*. Those two
requirements conflict unless the taxonomy is versioned separately from the data
it labels.

The resolution used here:

  * the taxonomy is **versioned** and **immutable** once referenced;
  * a dataset records the taxonomy version it was labelled with, plus its
    per-domain document counts;
  * relabelling a document produces a new dataset version, never an edit;
  * a taxonomy version, once cited by a stored dataset, cannot be altered --
    `registry.check_taxonomy_immutability()` refuses it.

So the taxonomy can grow: v2 can add subdomains, split a category or change a
definition. What it cannot do is change the meaning of an existing label, because
the old version stays addressable by hash.

Domains are a *label*, not a measurement
----------------------------------------
Every assignment here is heuristic: path structure, keyword evidence and an
explicit per-document override file. A heuristic label is good enough to answer
"is the corpus collapsed into one area?", which is the failure mode that matters.
It is not good enough to claim coverage of a domain's *content*, and
`coverage_report()` reports confidence per assignment for that reason.

Nothing here claims that a document labelled `mathematics` teaches mathematics
correctly. That is requirement 6's point, and it is why technical accuracy is
reported as NOT ASSESSED elsewhere.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .ids import sha256_json, short_id


TAXONOMY_VERSION = "1"
TAXONOMY_SCHEMA = "skyla-domain-taxonomy/1"


@dataclass(frozen=True)
class Domain:
    """One leaf domain in the taxonomy."""

    domain_id: str
    name: str
    parent: str
    description: str
    #: Path fragments and keyword evidence used by the heuristic labeller.
    path_hints: tuple[str, ...] = ()
    keyword_hints: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"domain_id": self.domain_id, "name": self.name,
                "parent": self.parent, "description": self.description,
                "path_hints": list(self.path_hints),
                "keyword_hints": list(self.keyword_hints)}


#: The seven top-level areas, then their leaves.
#:
#: Kept as plain data rather than an enum so that a later taxonomy version can
#: add leaves without a code change to anything that consumes labels.
_AREAS: tuple[tuple[str, str, str], ...] = (
    ("language", "Language and communication",
     "Language as such: grammar, vocabulary, writing, comprehension, dialogue, translation"),
    ("mathematics", "Mathematics and formal reasoning",
     "Number, structure, proof and structured problem solving"),
    ("science", "Science",
     "Physics, chemistry, biology, computer science, engineering and method"),
    ("programming", "Programming",
     "Languages, algorithms, architecture, debugging, testing, documentation, secure development"),
    ("general_knowledge", "General knowledge",
     "History, geography, culture, economics, institutions and everyday knowledge"),
    ("instruction_following", "Instruction following",
     "Question answering, explanation, summarisation, structured output, planning"),
    ("multilingual", "Multilingual capability",
     "Coverage of languages other than the primary language, measured per language"),
)

_LEAVES: tuple[Domain, ...] = (
    # language
    Domain("language.general", "General language", "language",
           "Everyday prose and general composition",
           (), ("sentence", "paragraph", "prose")),
    Domain("language.grammar", "Grammar", "language",
           "Syntax and morphology", (), ("grammar", "syntax", "tense", "clause")),
    Domain("language.vocabulary", "Vocabulary", "language",
           "Lexis and word usage", (), ("vocabulary", "glossary", "definition")),
    Domain("language.writing", "Writing", "language",
           "Producing text: structure, style, editing", (), ("style", "draft", "edit")),
    Domain("language.reading", "Reading comprehension", "language",
           "Understanding a passage", (), ("summary", "summary of", "explain the")),
    Domain("language.explanation", "Explanation", "language",
           "Making something intelligible", (), ("because", "therefore", "explain")),
    Domain("language.dialogue", "Dialogue", "language",
           "Turn-taking conversation", (), ("user:", "assistant:", "reply")),
    Domain("language.translation", "Translation", "language",
           "Cross-language rendering", (), ("translation", "translate", "locale")),

    # mathematics
    Domain("mathematics.arithmetic", "Arithmetic", "mathematics",
           "Operations on numbers", (), ("sum", "product", "quotient", "modulo")),
    Domain("mathematics.algebra", "Algebra", "mathematics",
           "Symbolic manipulation and equations", (), ("equation", "solve for", "polynomial")),
    Domain("mathematics.geometry", "Geometry", "mathematics",
           "Shape, space and measure", (), ("triangle", "angle", "area", "radius")),
    Domain("mathematics.statistics", "Statistics", "mathematics",
           "Describing data", (), ("mean", "median", "variance", "distribution")),
    Domain("mathematics.probability", "Probability", "mathematics",
           "Uncertainty and stochastic models", (), ("probability", "likelihood", "random")),
    Domain("mathematics.reasoning", "Mathematical reasoning", "mathematics",
           "Proof and derivation", (), ("proof", "theorem", "lemma", "q.e.d")),
    Domain("mathematics.logic", "Logic", "mathematics",
           "Formal logic and inference", (), ("implies", "contradiction", "predicate")),
    Domain("mathematics.problem_solving", "Structured problem solving", "mathematics",
           "Multi-step quantitative problems", (), ("given that", "therefore", "solution")),

    # science
    Domain("science.physics", "Physics", "science",
           "Matter, motion, energy", (), ("force", "velocity", "energy", "quantum")),
    Domain("science.chemistry", "Chemistry", "science",
           "Substances and reactions", (), ("molecule", "reaction", "compound", "ph")),
    Domain("science.biology", "Biology", "science",
           "Living systems", (), ("cell", "protein", "species", "organism")),
    Domain("science.computer_science", "Computer science", "science",
           "Computation and information", (), ("algorithm", "complexity", "turing")),
    Domain("science.engineering", "Engineering", "science",
           "Design under constraint", (), ("design", "tolerance", "load", "specification")),
    Domain("science.method", "Scientific methodology", "science",
           "Hypothesis, measurement, replication", (),
           ("hypothesis", "experiment", "reproduc", "measurement")),

    # programming
    Domain("programming.languages", "Programming languages", "programming",
           "Syntax, semantics and idioms", (), ("def ", "class ", "import ")),
    Domain("programming.algorithms", "Algorithms", "programming",
           "Procedures and complexity", (), ("sort", "search", "o(n", "recursion")),
    Domain("programming.data_structures", "Data structures", "programming",
           "Containers and their trade-offs", (), ("list", "dict", "heap", "tree")),
    Domain("programming.architecture", "Software architecture", "programming",
           "Structure of systems", (), ("module", "interface", "boundary", "layer")),
    Domain("programming.debugging", "Debugging", "programming",
           "Diagnosis of faults", (), ("traceback", "bug", "exception", "assert")),
    Domain("programming.testing", "Testing", "programming",
           "Verification of behaviour", ("tests/", "/test_"), ("assert", "fixture", "pytest")),
    Domain("programming.documentation", "Documentation", "programming",
           "Explaining software", ("docs/",), ("usage", "example", "returns")),
    Domain("programming.security", "Secure software development", "programming",
           "Building software that resists misuse", (),
           ("authenticat", "authoriz", "sanitiz", "injection")),

    # general knowledge
    Domain("general_knowledge.history", "History", "general_knowledge",
           "Past events and their interpretation", (), ("century", "war", "treaty", "dynasty")),
    Domain("general_knowledge.geography", "Geography", "general_knowledge",
           "Places and spatial relations", (), ("country", "capital", "river", "region")),
    Domain("general_knowledge.culture", "Culture", "general_knowledge",
           "Arts, custom and society", (), ("tradition", "art", "music", "festival")),
    Domain("general_knowledge.economics", "Economics", "general_knowledge",
           "Production, trade and incentives", (), ("market", "inflation", "supply", "price")),
    Domain("general_knowledge.institutions", "Public institutions", "general_knowledge",
           "Government, law and civic structure", (), ("legislat", "court", "statute", "agency")),
    Domain("general_knowledge.everyday", "Everyday knowledge", "general_knowledge",
           "Practical knowledge of ordinary life", (), ("recipe", "schedule", "timetable")),

    # instruction following
    Domain("instruction_following.qa", "Question answering", "instruction_following",
           "Direct answers to direct questions", (), ("q:", "question:", "answer")),
    Domain("instruction_following.step_by_step", "Step-by-step explanations",
           "instruction_following", "Ordered reasoning",
           (), ("step 1", "first,", "secondly", "finally")),
    Domain("instruction_following.summarization", "Summarisation", "instruction_following",
           "Compression without distortion", (), ("summary", "tl;dr", "in short")),
    Domain("instruction_following.structured_output", "Structured output",
           "instruction_following", "JSON, tables and formats",
           (), ("json", "yaml", "schema", "table")),
    Domain("instruction_following.task_planning", "Task planning", "instruction_following",
           "Decomposing a goal into steps", (), ("plan", "milestone", "then", "checklist")),
    Domain("instruction_following.multi_step", "Multi-step problem solving",
           "instruction_following", "Problems requiring several dependent operations",
           (), ("then", "after that", "having done", "next")),

    # multilingual — one leaf per language, added as coverage is measured
    Domain("multilingual.english", "English", "multilingual",
           "Primary language of the current corpus", (), ()),
    Domain("multilingual.german", "German", "multilingual",
           "Not yet present in the corpus", (), ("der ", "die ", "das ", "und ")),
    Domain("multilingual.french", "French", "multilingual",
           "Not yet present in the corpus", (), ("le ", "les ", "des ", "est ")),
    Domain("multilingual.spanish", "Spanish", "multilingual",
           "Not yet present in the corpus", (), ("el ", "los ", "que ", "para ")),
)


@dataclass(frozen=True)
class Taxonomy:
    """An immutable, versioned set of domains."""

    version: str = TAXONOMY_VERSION
    areas: tuple[tuple[str, str, str], ...] = _AREAS
    leaves: tuple[Domain, ...] = _LEAVES
    schema: str = TAXONOMY_SCHEMA

    @property
    def domain_ids(self) -> tuple[str, ...]:
        return tuple(d.domain_id for d in self.leaves)

    def get(self, domain_id: str) -> Domain | None:
        for d in self.leaves:
            if d.domain_id == domain_id:
                return d
        return None

    def children(self, area: str) -> list[Domain]:
        return [d for d in self.leaves if d.parent == area]

    @property
    def area_ids(self) -> tuple[str, ...]:
        return tuple(a[0] for a in self.areas)

    def as_dict(self) -> dict:
        return {
            "schema": self.schema,
            "version": self.version,
            "areas": [{"area_id": a, "name": n, "description": d}
                      for a, n, d in self.areas],
            "domains": [d.as_dict() for d in self.leaves],
            "fingerprint": self.fingerprint(),
        }

    def fingerprint(self) -> str:
        """Content hash. Changing any definition changes this."""
        return sha256_json({
            "schema": self.schema,
            "version": self.version,
            "areas": list(self.areas),
            "domains": [d.as_dict() for d in self.leaves],
        })

    def taxonomy_id(self) -> str:
        return "tax-" + short_id(self.fingerprint())


TAXONOMY = Taxonomy()


def taxonomy(version: str | None = None) -> Taxonomy:
    """Return a taxonomy version.

    Only version 1 exists. The function exists so callers never hard-code the
    current version, which is what makes adding v2 possible without touching
    every consumer.
    """
    if version is None or version == TAXONOMY_VERSION:
        return TAXONOMY
    raise ValueError(
        f"taxonomy version {version!r} is not defined; available: "
        f"[{TAXONOMY_VERSION!r}]. A new version must be added deliberately so "
        f"that the meaning of existing labels stays fixed.")


# ---------------------------------------------------------------------------
# heuristic labelling
# ---------------------------------------------------------------------------

@dataclass
class Assignment:
    """One document's domain label, with the evidence that produced it."""

    path: str
    domain_id: str
    confidence: float
    basis: str
    alternatives: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"path": self.path, "domain_id": self.domain_id,
                "confidence": round(self.confidence, 3), "basis": self.basis,
                "alternatives": list(self.alternatives)}


#: Files whose extension says "this is source code" but whose content carries no
#: domain evidence. Labelled `programming.languages` at low confidence, because
#: the honest statement is "this is code and I cannot tell what it is about".
_CODE_SUFFIXES = (".py", ".c", ".h", ".js", ".ts", ".rs", ".go", ".java",
                  ".sh", ".rb", ".cpp", ".hpp")

#: Distinct function words of a language that must appear before the document is
#: called that language. Four is arbitrary but not unprincipled: a page of German
#: prose contains "der", "die", "das" and "und" almost regardless of subject,
#: whereas an English technical document that happens to use "die" (a verb) will
#: not contain four distinct German function words.
_LANGUAGE_MIN_HINTS = 4


def _hint_present(hint: str, lowered_text: str) -> bool:
    """Whether a keyword hint occurs as a *word*, not as a substring.

    Plain substring matching on short words is unreliable and produced a visible
    defect: the German hint `die`, the Spanish `que` and the French `est` all
    occur inside ordinary English text (``die``, ``technique``, ``interest``),
    which labelled twenty English documents as multilingual.

    Boundary matching for alphabetic hints fixes that. Hints that end in a space
    or contain punctuation (``"def "``, ``"q:"``) are matched literally, because
    the author wrote the delimiter deliberately.
    """
    stripped = hint.strip()
    if not stripped.isalpha():
        return hint in lowered_text
    # Word-boundary match on the stripped word. Checking only the start is not
    # enough: `"est "` matched inside "per-request" and `"les "` inside
    # "handles", which is how six English source files were labelled French.
    return re.search(rf"(?<![a-z]){re.escape(stripped)}(?![a-z])",
                     lowered_text) is not None

_STRUCTURAL_CONFIDENCE = 0.9
_CODE_DEFAULT_CONFIDENCE = 0.35


def label_document(path: str, text: str, *,
                   tax: Taxonomy | None = None,
                   overrides: dict[str, str] | None = None) -> Assignment:
    """Assign a domain by explicit override, then structure, then vocabulary.

    The tiers are ordered by how much they actually tell you:

    1. **Override.** A human decision outranks every heuristic.
    2. **Structural path.** A file under `tests/` is a test whatever words it
       contains; the directory is a fact, the vocabulary is a guess.
    3. **Keyword evidence.** Scored so that a document matching one domain's
       keywords many times beats one matching many domains once each.
    4. **Code default.** A source file with no other signal is
       `programming.languages` at 0.35 -- the label says "code, subject
       unknown", which is true, rather than inventing a subject.

    A file extension is deliberately *not* structural evidence for a subject. A
    `.py` file can be about mathematics, networking or cooking; treating the
    suffix as a domain hint made every Python file in this repository
    `programming.languages`, including the test suite.
    """
    tax = tax or TAXONOMY
    path_norm = path.replace("\\", "/")

    if overrides:
        chosen = overrides.get(path)
        if chosen:
            if tax.get(chosen) is None:
                raise ValueError(f"override for {path} names unknown domain "
                                 f"{chosen!r}")
            return Assignment(path, chosen, 1.0, "explicit override")

    path_scores: dict[str, float] = {}
    for d in tax.leaves:
        for hint in d.path_hints:
            if hint in path_norm:
                path_scores[d.domain_id] = max(
                    path_scores.get(d.domain_id, 0.0), _STRUCTURAL_CONFIDENCE)
    if path_scores:
        best = max(path_scores, key=path_scores.get)
        tied = sorted(k for k, v in path_scores.items() if v == path_scores[best])
        return Assignment(path, best, path_scores[best],
                          "structural path hint", tied[1:])

    lowered = text.lower()
    counts: dict[str, int] = {}
    for d in tax.leaves:
        # A language is not a topic. Claiming `multilingual.german` because the
        # word "die" occurs twice in English prose is the same class of error as
        # claiming mathematics because "proof" appears. Language leaves need
        # dense function-word evidence, so they are held to a higher bar, and a
        # document that fails it falls through to its topic instead.
        if d.parent == "multilingual" and d.domain_id != "multilingual.english":
            n = sum(1 for kw in d.keyword_hints if _hint_present(kw, lowered))
            if n < _LANGUAGE_MIN_HINTS:
                continue
            counts[d.domain_id] = n
            continue
        n = sum(1 for kw in d.keyword_hints if _hint_present(kw, lowered))
        if n:
            counts[d.domain_id] = n
    if counts:
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        best, n = ranked[0]
        total = sum(counts.values())
        # Confidence falls as more domains compete: a document matching one
        # domain's keywords six times is a better bet than one matching six
        # domains once each.
        confidence = min(0.7, n / (n + 1.0)) * (n / total)
        return Assignment(path, best, confidence,
                          f"{n} keyword hint(s) across {len(counts)} domain(s)",
                          [k for k, _ in ranked[1:4]])

    if path_norm.endswith(_CODE_SUFFIXES):
        return Assignment(path, "programming.languages", _CODE_DEFAULT_CONFIDENCE,
                          "source file with no subject evidence; subject unknown")

    return Assignment(path, "language.general", 0.2,
                      "no path, keyword or code evidence; defaulted to general language")


def label_corpus(documents: list[tuple[str, str]], *,
                 tax: Taxonomy | None = None,
                 overrides: dict[str, str] | None = None) -> dict:
    """Label every document and summarise the distribution."""
    tax = tax or TAXONOMY
    assignments = [label_document(p, t, tax=tax, overrides=overrides)
                   for p, t in documents]
    by_domain: dict[str, int] = {}
    by_area: dict[str, int] = {a: 0 for a in tax.area_ids}
    confident = 0
    for a in assignments:
        by_domain[a.domain_id] = by_domain.get(a.domain_id, 0) + 1
        leaf = tax.get(a.domain_id)
        if leaf:
            by_area[leaf.parent] = by_area.get(leaf.parent, 0) + 1
        if a.confidence >= 0.5:
            confident += 1
    n = len(assignments)
    return {
        "schema": "skyla-domain-labelling/1",
        "taxonomy_version": tax.version,
        "taxonomy_id": tax.taxonomy_id(),
        "taxonomy_fingerprint": tax.fingerprint(),
        "n_documents": n,
        "assignments": [a.as_dict() for a in assignments],
        "by_domain": dict(sorted(by_domain.items())),
        "by_area": dict(sorted(by_area.items())),
        "confident_assignments": confident,
        "confidence_fraction": round(confident / n, 4) if n else 0.0,
        "method": ("override > path hint > keyword evidence; heuristic, not a "
                   "classifier"),
    }


def coverage_report(labelling: dict, *, tax: Taxonomy | None = None) -> dict:
    """Per-area coverage: how much of the taxonomy the corpus actually touches.

    Reports *counts and gaps*, never a "coverage score". A single number would
    invite the reading that 0.6 means "60% of human knowledge", which the
    labelling cannot support.
    """
    tax = tax or TAXONOMY
    by_domain = labelling.get("by_domain", {})
    n = sum(by_domain.values())
    rows = []
    for area, name, _desc in tax.areas:
        leaves = tax.children(area)
        present = [(d.domain_id, by_domain.get(d.domain_id, 0)) for d in leaves]
        covered = sum(1 for _, c in present if c > 0)
        rows.append({
            "area": area, "name": name,
            "leaves": len(leaves),
            "leaves_covered": covered,
            "documents": sum(c for _, c in present),
            "share_of_corpus": round(sum(c for _, c in present) / n, 4) if n else 0.0,
            "empty_leaves": [d for d, c in present if c == 0],
        })
    return {
        "schema": "skyla-domain-coverage/1",
        "taxonomy_version": tax.version,
        "n_documents": n,
        "areas": rows,
        "note": ("Counts of labelled documents per area. This measures how much "
                 "of the taxonomy the corpus touches, not how well it covers "
                 "any domain's content, and not factual accuracy."),
    }


# ---------------------------------------------------------------------------
# taxonomy version 2 — multilingual leaves for actually-acquired languages
# ---------------------------------------------------------------------------

#: The languages Milestone 7 acquired dialogue material in, taken from the
#: source's own directory layout. Adding a leaf here is a claim that material in
#: that language exists and was licensed; it is not a claim of competence, and
#: each is measured separately.
ACQUIRED_LANGUAGES: tuple[tuple[str, str], ...] = (
    ("english", "English"), ("german", "German"), ("french", "French"),
    ("spanish", "Spanish"), ("italian", "Italian"), ("portuguese", "Portuguese"),
    ("dutch", "Dutch"), ("russian", "Russian"), ("ukrainian", "Ukrainian"),
    ("swedish", "Swedish"), ("turkish", "Turkish"), ("persian", "Persian"),
    ("arabic", "Arabic"), ("hebrew", "Hebrew"), ("hindi", "Hindi"),
    ("bengali", "Bengali"), ("urdu", "Urdu"), ("marathi", "Marathi"),
    ("oriya", "Odia"), ("tamil", "Tamil"), ("telugu", "Telugu"),
    ("chinese", "Chinese (simplified)"),
    ("traditionalchinese", "Chinese (traditional)"),
    ("japanese", "Japanese"), ("korean", "Korean"),
    ("indonesian", "Indonesian"), ("yoruba", "Yoruba"),
    ("hinglish", "Hinglish"), ("thai", "Thai"),
)

#: Function-word hints for version 2. Deliberately empty for most languages.
#: The Milestone 6 lesson was that short function words produce false positives
#: on English text (`die`, `est`, `les`), so a language is claimed here from the
#: *source's* organisation, not from a keyword guess. An empty hint tuple means
#: "this leaf is assigned by an explicit override or not at all".
_LANGUAGE_HINTS_V2: dict[str, tuple[str, ...]] = {
    "english": (), "german": ("der ", "die ", "das ", "und "),
    "french": ("le ", "les ", "des ", "est "), "spanish": ("el ", "los ", "que ", "para "),
}


def _v2_leaves() -> tuple[Domain, ...]:
    kept = [d for d in _LEAVES if d.parent != "multilingual"]
    langs = tuple(
        Domain(f"multilingual.{code}", name, "multilingual",
               f"Material acquired in {name}; measured independently of other "
               f"languages", (),
               _LANGUAGE_HINTS_V2.get(code, ()))
        for code, name in ACQUIRED_LANGUAGES)
    return tuple(kept) + langs


TAXONOMY_V2 = Taxonomy(version="2", areas=_AREAS, leaves=_v2_leaves())

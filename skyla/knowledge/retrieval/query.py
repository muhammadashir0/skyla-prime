"""Query parsing: a small, documented query language.

Deliberately small. A retrieval system with a rich query syntax that nobody can
predict is harder to evaluate than one with three operators whose behaviour is
stated. Each operator below exists because a user need was identified, not
because the grammar looked thin.

    euclid triangle          free terms -> BM25 over both
    "equilateral triangle"   quoted -> must appear adjacently
    pref:equi                prefix match (recovers inflection without a stemmer)
    domain:mathematics       metadata filter, exact match
    lang:de                  language filter
    source:src7-euclid-heath source filter
    licence:PD-US            licence filter
    -circle                  exclude documents containing this term
    title:triangle           restrict scoring to chunk sections/headings

Filters are ANDed. Any filter value may be a comma list: `domain:science,mathematics`.

Unknown `field:` prefixes are treated as literal terms rather than raising --
a user typing `ratio:2` should not get an error, they should get documents.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

FILTER_FIELDS = ("domain", "lang", "language", "source", "licence", "dataset")

_QUOTED = re.compile(r'"([^"]+)"')
_FIELD = re.compile(r"\b(" + "|".join(FILTER_FIELDS) + r"):([^\s]+)", re.I)
_NEG = re.compile(r"(?:^|\s)-(\w+)")


@dataclass
class Query:
    text: str
    terms: list[str] = field(default_factory=list)
    phrases: list[str] = field(default_factory=list)
    prefixes: list[str] = field(default_factory=list)
    negations: list[str] = field(default_factory=list)
    filters: dict[str, set[str]] = field(default_factory=dict)
    residual: str = ""

    @property
    def is_empty(self) -> bool:
        return not (self.terms or self.phrases or self.prefixes)

    def filter_summary(self) -> dict:
        return {k: sorted(v) for k, v in sorted(self.filters.items())}


def parse(raw: str) -> Query:
    """Parse a raw query string. Never raises on malformed input."""
    q = Query(text=raw)
    work = raw

    for m in _FIELD.finditer(work):
        field_name = m.group(1).lower()
        if field_name == "language":
            field_name = "lang"
        values = {v.strip().lower() for v in m.group(2).split(",") if v.strip()}
        q.filters.setdefault(field_name, set()).update(values)
    work = _FIELD.sub(" ", work)

    for m in _QUOTED.finditer(work):
        phrase = m.group(1).strip()
        if phrase:
            q.phrases.append(phrase)
    work = _QUOTED.sub(" ", work)

    for m in _NEG.finditer(" " + work):
        q.negations.append(m.group(1).lower())

    plain = re.sub(r"(?:^|\s)-\w+", " ", work)
    for tok in plain.split():
        low = tok.lower().strip(".,;:!?")
        if not low:
            continue
        if low.startswith("pref:") and len(low) > 5:
            q.prefixes.append(low[5:])
        else:
            q.terms.append(low)

    q.terms = [t for t in q.terms if t not in q.negations]
    q.residual = " ".join(q.terms)
    for p in q.phrases:
        q.terms.extend(p.lower().split())
    return q

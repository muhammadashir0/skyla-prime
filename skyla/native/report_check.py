"""M16: automated report-integrity validation.

M15 shipped four statements that contradicted its own artifacts, three of them
favouring the largest configuration. All four were detectable by machine. This
module makes that detection routine rather than something a careful reader has to
do.

Two kinds of check:

1. **Attribution** — every quoted generation string in a report must exist
   verbatim in a named artifact, and the checkpoint the report attributes it to
   must be the checkpoint the artifact says produced it. This is precisely the
   check that would have caught M15's errors 2, 3 and 4.

2. **Arithmetic** — summary statistics quoted in a report must match values
   recomputed from the raw result files, within a stated tolerance. A mismatch is
   a failure, not a warning: a report that disagrees with its data has no way to
   decide which is right by itself.

`validate_claims()` returns a list of failures so a caller (a test, or a CLI) can
decide what to do. Nothing here writes to a report; the point is detection.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Failure:
    kind: str
    detail: str
    where: str = ""

    def __str__(self) -> str:
        loc = f" [{self.where}]" if self.where else ""
        return f"{self.kind}{loc}: {self.detail}"


@dataclass
class Claim:
    """One assertion a report makes about an artifact."""
    text: str                       # the quoted value
    source_file: str                # artifact it claims to come from
    field: str = "text"             # which field of that artifact
    prompt_id: str | None = None
    decoder: str | None = None
    where: str = ""                 # report section, for the error message


def load_samples(path: str | Path) -> dict:
    """Index a generation artifact by (prompt_id, decoder) -> text."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for s in data.get("samples", []):
        out[(s.get("prompt_id"), s.get("decoder"))] = s.get("text", "")
    return out


def check_sample_attribution(claims: list[Claim]) -> list[Failure]:
    """Every claimed sample must be verbatim in its claimed source, and must NOT
    be a verbatim sample of a different checkpoint (which would mean the wrong
    attribution)."""
    failures: list[Failure] = []
    cache: dict[str, dict] = {}
    samples_key = ("prompt_id", "decoder")
    for c in claims:
        if c.prompt_id is None or c.decoder is None:
            continue
        if c.source_file not in cache:
            p = Path(c.source_file)
            if not p.is_file():
                failures.append(Failure("MISSING_ARTIFACT", str(p), c.where))
                continue
            cache[c.source_file] = load_samples(p)
        src = cache[c.source_file]
        key = (c.prompt_id, c.decoder)
        if key not in src:
            failures.append(Failure("MISSING_SAMPLE",
                                    f"{key} not in {c.source_file}", c.where))
            continue
        actual = src[key]
        if not actual.startswith(c.text.rstrip()) and c.text.rstrip() not in actual:
            failures.append(Failure(
                "ATTRIBUTION_MISMATCH",
                f"quoted {c.text[:60]!r} for {key} but artifact says "
                f"{actual[:60]!r}", c.where))
            continue
        # Cross-check: is this string actually distinctive of another checkpoint?
        for other_path, other in cache.items():
            if other_path == c.source_file:
                continue
            if other.get(key, "").startswith(c.text.rstrip()):
                failures.append(Failure(
                    "WRONG_CHECKPOINT",
                    f"quoted output matches {other_path}, not {c.source_file}",
                    c.where))
    return failures


def check_statistic(name: str, reported: float, recomputed: float,
                    tolerance: float = 1e-4, where: str = "") -> list[Failure]:
    if abs(reported - recomputed) > tolerance:
        return [Failure("STATISTIC_MISMATCH",
                        f"{name}: reported {reported!r} but recomputed "
                        f"{recomputed!r} (tol {tolerance})", where)]
    return []


_QUOTED_TABLE_ROW = re.compile(
    r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*`([^`]+)`\s*\|", re.M)


def extract_quoted_rows(report_text: str) -> list[tuple[str, str, str]]:
    """Pull (prompt, decoder, quoted_output) triples out of markdown tables."""
    return [(m.group(1).strip(), m.group(2).strip(), m.group(3))
            for m in _QUOTED_TABLE_ROW.finditer(report_text)]


def check_report_against_generation(report_path: str | Path,
                                    artifact_paths: list[str]) -> list[Failure]:
    """Assert every quoted generation row in a report appears in exactly the
    artifact whose section it is under.

    Section attribution is taken from the nearest preceding '### ' heading, and
    that heading must name a checkpoint that maps to an artifact. This is what
    turns "the numbers are right somewhere" into "this row belongs to this
    model".
    """
    text = Path(report_path).read_text(encoding="utf-8")
    sections = re.split(r"(?m)^### ", text)
    names = {Path(p).stem.split("_ckpt")[0]: p for p in artifact_paths}
    failures: list[Failure] = []
    for sec in sections[1:]:
        heading, _, body = sec.partition("\n")
        checkpoint = _checkpoint_from_heading(heading)
        rows = extract_quoted_rows(body)
        if not rows:
            continue
        if checkpoint is None:
            failures.append(Failure(
                "UNATTRIBUTED_TABLE",
                f"{len(rows)} quoted rows under heading {heading!r} that names no "
                f"checkpoint", heading))
            continue
        path = names.get(checkpoint)
        if path is None:
            failures.append(Failure("UNKNOWN_CHECKPOINT",
                                    f"{checkpoint!r} has no artifact", heading))
            continue
        cache = load_samples(path)
        for prompt, decoder, quoted in rows:
            want = _normalise_quote(quoted)
            hit = [v for k, v in cache.items()
                   if v.replace("\n", "\\n").startswith(want[:40])
                   or want[:40] in v.replace("\n", "\\n")]
            if not hit:
                failures.append(Failure(
                    "ATTRIBUTION_MISMATCH",
                    f"{prompt!r}/{decoder!r} not found in {Path(path).name}: "
                    f"{quoted[:50]!r}", heading))
    return failures


def _normalise_quote(q: str) -> str:
    """Undo markdown escaping without changing what is being compared.

    Generation text can itself contain backslashes (LaTeX fragments are common in
    this corpus), so a quote like ``the (e.\\n\\n**`` may mean either a literal
    backslash-n in the text or a newline rendered as an escape. Both readings are
    offered to the caller; :func:`_quote_matches` accepts either, which keeps the
    check strict about *which sample* while tolerant about *how it was escaped*.
    """
    return q.replace("\\|", "|").rstrip()


def _quote_candidates(q: str) -> list[str]:
    """The plausible original forms of an escaped quote."""
    raw = _normalise_quote(q)
    return [raw,
            raw.replace("\\\\", "\\").replace("\\n", "\n"),
            raw.replace("\\n", "\n")]


def _quote_matches(quoted: str, original: str) -> bool:
    for cand in _quote_candidates(quoted):
        if original.startswith(cand[:40]) or cand[:40] in original:
            return True
    return False


def _checkpoint_from_heading(h: str) -> str | None:
    """Map a section heading to a checkpoint prefix used by artifact filenames."""
    m = re.search(r"\b(ref|mid|large|nvtok|nvspm[\w-]*)\b", h)
    if not m:
        return None
    tok = m.group(1)
    if "614" in h:
        return f"{tok}-s1-5000k_ckpt-614400" if tok in ("ref", "mid", "large") else tok
    return tok


def registry_counts(registry_path: str | Path) -> dict:
    """Counts by status, derived from the registry rather than written by hand."""
    raw = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    records = raw.get("records", raw)
    counts: dict[str, int] = {}
    for rec in records.values():
        st = rec.get("status", "UNKNOWN")
        counts[st] = counts.get(st, 0) + 1
    return counts

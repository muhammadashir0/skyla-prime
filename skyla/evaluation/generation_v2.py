"""Generation evaluation for v0.2 candidate models.

Measures what a sample actually contains: repetition, vocabulary diversity,
syntax-level structure, UTF-8 validity, stability, prompt continuation,
memorisation and long-range coherence. It does **not** measure reasoning,
intelligence or capability, and nothing in this module produces such a label.

The distinction matters. A 112k-parameter model trained for 500 steps on 0.36
epochs of repository text will emit text that is locally plausible and globally
meaningless. Reporting that as anything other than "lexical structure at the
character and token level" would be false.

What each metric can and cannot support:

  distinct-n        vocabulary spread. High distinct-n does not mean coherent;
                    random tokens also score high.
  repetition rate   fraction of repeated n-grams. Low is better but a model
                    that emits one word also scores zero repetition.
  memorisation      longest verbatim overlap with training text. A long match
                    means the model is reciting, not generalising.
  utf8 validity     whether output decodes. A byte-level BPE can emit invalid
                    sequences; that is a real defect when it happens.
  coherence         whether the sample stays on a topic across a prompt
                    boundary. Reported as token overlap with the prompt domain,
                    which is a weak proxy and is labelled as such.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

# Fixed prompts. Chosen so that continuation quality is visible to a human
# reader and so every model sees identical input. Sources are deliberately
# from different domains so topic drift is measurable.
FIXED_PROMPTS: list[dict] = [
    {"id": "code", "prompt": "def authenticate(username, password):",
     "domain": "python", "expects": "an indented function body"},
    {"id": "doc", "prompt": "The deployment process requires",
     "domain": "prose", "expects": "a sentence continuation"},
    {"id": "config", "prompt": "SKYLA_DB_PATH=/tmp/staging",
     "domain": "shell", "expects": "an environment assignment"},
    {"id": "test", "prompt": "def test_rejects_expired_token():",
     "domain": "python", "expects": "a test body"},
    {"id": "markdown", "prompt": "## Installation",
     "domain": "markdown", "expects": "a heading followed by prose"},
]


@dataclass
class GenerationSettings:
    """Sampling settings. Recorded with every sample so a result is reproducible."""
    max_new_tokens: int = 120
    temperature: float = 0.8
    top_k: int = 40
    seed: int = 1337

    def as_dict(self) -> dict:
        return {"max_new_tokens": self.max_new_tokens,
                "temperature": self.temperature, "top_k": self.top_k,
                "seed": self.seed}

    def fingerprint(self) -> str:
        import hashlib, json
        return hashlib.sha256(
            json.dumps(self.as_dict(), sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# lexical metrics
# ---------------------------------------------------------------------------

def distinct_n(tokens: list[int], n: int) -> float:
    """Distinct n-grams / total n-grams. 0.0 when there are none."""
    if len(tokens) < n:
        return 0.0
    grams = [tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)]
    return len(set(grams)) / len(grams)


def repetition_rate(tokens: list[int], n: int = 3) -> float:
    """Fraction of n-gram occurrences that repeat an earlier occurrence.

    This is the complement of distinct-n on the occurrence axis, and it is the
    number that exposes a degenerate loop: a model that emits `the the the ...`
    scores close to 1.0.
    """
    if len(tokens) < n:
        return 0.0
    grams = [tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)]
    return 1.0 - len(set(grams)) / len(grams)


def longest_repeat_run(tokens: list[int]) -> int:
    """Length of the longest immediately repeated block.

    Catches the specific failure where a model emits a phrase and then repeats
    that exact phrase indefinitely, which distinct-n averages away.
    """
    # Scan by period rather than by growing length. Growing the length and
    # breaking on the first mismatch is wrong: for a period-3 cycle the very
    # first length-1 comparison fails, so the real period is never tried. That
    # bug made this function return 0 for [1,2,3] repeated, which is exactly
    # the pattern it exists to catch.
    best = 0
    n = len(tokens)
    for period in range(1, n // 2 + 1):
        if period <= best:
            continue
        for start in range(0, n - 2 * period + 1):
            if tokens[start:start + period] == tokens[start + period:
                                                      start + 2 * period]:
                best = period
                break
    return best


def utf8_status(text: str) -> dict:
    """Whether the sample survives a UTF-8 round trip, plus replacement chars."""
    try:
        raw = text.encode("utf-8")
        raw.decode("utf-8")
        ok = True
    except UnicodeError:
        ok, raw = False, b""
    return {"valid": ok, "n_bytes": len(raw),
            "replacement_chars": text.count("\ufffd"),
            "n_chars": len(text)}


def memorisation(text: str, training_text: str, min_len: int = 40) -> dict:
    """Longest verbatim overlap with training text.

    Uses a binary search over suffix-automaton-free substring search: for a
    candidate length L, check whether any L-char window of `text` occurs in
    `training_text`. O(log n) searches of O(len(text)) windows each.

    A long match is evidence of recitation. Absence of a long match is *not*
    evidence of generalisation -- a model can memorise at shorter spans or in
    paraphrase. Reported as a maximum, not a rate.
    """
    if not text or not training_text:
        return {"longest_match": 0, "matched_text": "", "share_of_sample": 0.0}

    lo, hi = min_len, len(text)
    best, best_span = 0, ""
    if hi < min_len:
        return {"longest_match": 0, "matched_text": "", "share_of_sample": 0.0}
    while lo <= hi:
        mid = (lo + hi) // 2
        found = ""
        for i in range(0, len(text) - mid + 1):
            cand = text[i:i + mid]
            if cand in training_text:
                found = cand
                break
        if found:
            best, best_span = mid, found
            lo = mid + 1
        else:
            hi = mid - 1
    return {"longest_match": best,
            "matched_text": best_span if best >= 100 else "",
            "share_of_sample": best / len(text) if text else 0.0}


def prompt_retention(sample: str, prompt: str) -> dict:
    """Did the model continue the prompt, or restart and ignore it?"""
    if not sample.startswith(prompt):
        return {"continues_prompt": False, "reason": "prompt not reproduced"}
    tail = sample[len(prompt):]
    if not tail.strip():
        return {"continues_prompt": False, "reason": "no continuation"}
    if tail.strip() == prompt.strip():
        return {"continues_prompt": False, "reason": "repeated prompt verbatim"}
    return {"continues_prompt": True, "continuation_chars": len(tail)}


def lexical_coherence(sample: str, prompt: str, domain: str) -> dict:
    """Weak proxy for topical continuity. Labelled weak on purpose.

    Measures whether the continuation reuses vocabulary from the prompt or from
    the prompt's expected domain. A model that emits fluent unrelated prose
    scores low here even though its text looks fine, which is the intended
    behaviour: fluency is not coherence.
    """
    tail = sample[len(prompt):] if sample.startswith(prompt) else sample
    words_p = set(re.findall(r"[A-Za-z_]{3,}", prompt.lower()))
    words_t = set(re.findall(r"[A-Za-z_]{3,}", tail.lower()))
    if not words_t:
        return {"score": 0.0, "note": "no alphabetic continuation"}
    overlap = len(words_p & words_t)
    return {"score": overlap / len(words_p) if words_p else 0.0,
            "prompt_words": len(words_p), "reused": overlap,
            "note": "weak proxy: vocabulary reuse, not understanding"}


# ---------------------------------------------------------------------------
# structural checks
# ---------------------------------------------------------------------------

def structure_score(sample: str, domain: str) -> dict:
    """Domain-specific surface checks. Deliberately shallow."""
    tail = sample.split("\n", 1)[1] if "\n" in sample else ""
    if domain == "python":
        indented = sum(1 for ln in tail.splitlines()
                       if ln.startswith((" ", "\t")) and ln.strip())
        return {"indented_lines": indented,
                "has_colon_body": indented > 0,
                "note": "surface syntax only; not parsed as valid Python"}
    if domain == "shell":
        parts = sample.split("=", 1)
        return {"assignment_shaped": len(parts) == 2 and "\n" not in parts[0],
                "note": "surface shape only"}
    if domain == "markdown":
        return {"heading_then_prose":
                bool(re.search(r"^##+\s.*\n\s*\n?\S", sample, re.M)),
                "note": "surface shape only"}
    return {"sentence_like": bool(re.search(r"[.!?](\s|$)", tail)),
            "note": "surface shape only"}


# ---------------------------------------------------------------------------
# aggregate
# ---------------------------------------------------------------------------

def analyse_sample(sample: str, prompt: str, domain: str, tokens: list[int],
                   training_text: str) -> dict:
    """Every measurable property of one sample, with no capability claim."""
    return {
        "tokens": len(tokens),
        "chars": len(sample),
        "distinct_1": distinct_n(tokens, 1),
        "distinct_2": distinct_n(tokens, 2),
        "distinct_3": distinct_n(tokens, 3),
        "distinct_4": distinct_n(tokens, 4),
        "repetition_3": repetition_rate(tokens, 3),
        "longest_repeat_run": longest_repeat_run(tokens),
        "utf8": utf8_status(sample),
        "memorisation": memorisation(sample, training_text),
        "prompt": prompt_retention(sample, prompt),
        "coherence": lexical_coherence(sample, prompt, domain),
        "structure": structure_score(sample, domain),
    }


def summarize(samples: list[dict]) -> dict:
    """Aggregate across prompts. Means only; no ranking without a baseline."""
    if not samples:
        return {"n": 0}
    def mean(key, sub=None):
        vals = []
        for s in samples:
            v = s[key]
            if sub:
                v = v.get(sub) if isinstance(v, dict) else None
            if isinstance(v, (int, float)):
                vals.append(v)
        return sum(vals) / len(vals) if vals else 0.0

    degenerate = sum(1 for s in samples
                     if s["repetition_3"] > 0.5 or not s["utf8"]["valid"])
    return {
        "n": len(samples),
        "mean_distinct_3": mean("distinct_3"),
        "mean_repetition_3": mean("repetition_3"),
        "max_repeat_run": max(s["longest_repeat_run"] for s in samples),
        "all_utf8_valid": all(s["utf8"]["valid"] for s in samples),
        "mean_prompt_retention": mean("prompt", "continues_prompt"),
        "mean_coherence": mean("coherence", "score"),
        "longest_memorised": max(s["memorisation"]["longest_match"]
                                 for s in samples),
        "degenerate_samples": degenerate,
        "degenerate_share": degenerate / len(samples),
        "claim_boundary": (
            "These are lexical and structural statistics. They do not "
            "establish reasoning, understanding or general capability, and no "
            "such claim may be made from them or from loss alone."
        ),
    }

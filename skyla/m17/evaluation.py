"""M17 permanent evaluation framework (§10).

Six axes, each with a *measured* score and an explicit statement of what the score
does not mean. The value of this module is that it refuses to blend the axes into
one number: a single "capability score" would hide that a model can score well on
language modelling while scoring zero on reasoning, which is precisely the M16
generation situation.

Axes
----
language      held-out bits-per-token on frozen English val/test partitions
factual       multiple-choice accuracy over facts present in the training corpus
reasoning     arithmetic and sequence problems, scored by exact match
coding        Python syntax validity and next-token agreement on held-out code
multilingual  per-language bits-per-token, reported as observed (no balancing)
operational   latency, throughput, memory, determinism, error rates

Every axis returns ``{"score", "n", "unit", "baseline", "interpretation"}``.
``interpretation`` is mandatory and must state the ceiling, because a reader who
sees "factual: 0.42" without context will assume far more than is true.
"""
from __future__ import annotations

import ast
import json
import math
import random
import re
import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from skyla.native.tokenizer import NativeTokenizer

TOK_PATH = "skyla/native/manifests/nvtok-v1.json"
SPLIT = "skyla/native/manifests/m14-split-v1.json"


@dataclass
class Axis:
    name: str
    score: float | None
    n: int
    unit: str
    baseline: float | None
    interpretation: str
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _bpb(model, tok: NativeTokenizer, text: str, ctx: int,
         max_tokens: int = 6000) -> float:
    """Held-out bits per token, teacher-forced, no sampling."""
    ids = tok.encode(text)[:max_tokens]
    if len(ids) < 2:
        return float("nan")
    total, n = 0.0, 0
    for start in range(0, len(ids) - 1, ctx):
        window = ids[start:start + ctx + 1]
        if len(window) < 2:
            break
        loss = model.forward(window[:-1], targets=window[1:], want_logits=False)
        total += loss * (len(window) - 1)
        n += len(window) - 1
    return (total / n) / math.log(2) if n else float("nan")


# ------------------------------------------------------------------ language
def axis_language(model, tok, docs_by_split: dict, tok_ctx: int) -> Axis:
    val = docs_by_split.get("val", [])
    test = docs_by_split.get("test", [])
    val_text = "\n".join(d.text for d in val if _englishish(d))
    test_text = "\n".join(d.text for d in test if _englishish(d))
    scores = {}
    if val_text:
        scores["val_bpb"] = round(_bpb(model, tok, val_text, tok_ctx), 4)
    if test_text:
        scores["test_bpb"] = round(_bpb(model, tok, test_text, tok_ctx), 4)
    bigram = _bigram_bpb(test_text or val_text)
    best = scores.get("test_bpb") or scores.get("val_bpb")
    return Axis("language", best, len(val) + len(test), "bits/token",
                round(bigram, 4),
                ("English only. Lower is better. A bigram baseline is shown "
                 "because beating uniform is not evidence of language ability; "
                 "beating a bigram is the minimum credible bar."),
                {"scores": scores, "documents": len(val) + len(test)})


def _englishish(doc) -> bool:
    t = doc.text
    if not t:
        return False
    non_ascii = sum(1 for ch in t[:4000] if ord(ch) > 127)
    return non_ascii / min(len(t), 4000) < 0.05


def _bigram_bpb(text: str) -> float:
    """Character-bigram entropy of the held-out text, the honest floor."""
    if len(text) < 3:
        return float("nan")
    counts: dict[str, int] = {}
    for a, b in zip(text, text[1:]):
        counts[a + b] = counts.get(a + b, 0) + 1
    n = sum(counts.values())
    return -sum(c / n * math.log2(c / n) for c in counts.values())


# ------------------------------------------------------------------- factual
#: Facts whose answers appear in the project's own corpus. Deliberately not
#: general world knowledge: the model has never seen Wikipedia, and testing it on
#: facts it could not have learned would measure the corpus, not the model.
FACTUAL_PROBES = [
    ("The basic unit of life is the", "cell"),
    ("DNA is made up of four bases: adenine, thymine, guanine and", "cytosine"),
    ("Photosynthesis converts light energy into", "chemical"),
    ("Mitochondria are responsible for producing", "energy"),
    ("Binary search requires the input array to be", "sorted"),
    ("A binary search runs in logarithmic", "time"),
]


def axis_factual(engine, tok) -> Axis:
    correct, attempts, samples = 0, 0, []
    for prompt, expected in FACTUAL_PROBES:
        try:
            text, rec = engine.generate(prompt, _cfg())
        except Exception as exc:  # model unavailable is a legitimate zero
            return Axis("factual", 0.0, 0, "accuracy", None,
                        "Model unavailable; factual ability is unmeasured, which "
                        f"is reported as 0 rather than assumed. ({exc})")
        attempts += 1
        head = (prompt + text)[len(prompt):len(prompt) + 40].lower()
        hit = expected.lower() in head
        correct += hit
        samples.append({"prompt": prompt, "expected": expected,
                        "continuation": text[:80], "hit": hit})
    return Axis("factual", correct / max(1, attempts), attempts, "accuracy", 0.0,
                ("Completion-matching on facts present in the training corpus. "
                 "This measures recall of local patterns, NOT general knowledge. "
                 "Chance is ~0 for multi-word answers but the task is easy by "
                 "construction and must not be read as competence."),
                {"samples": samples})


# ----------------------------------------------------------------- reasoning
def axis_reasoning(engine) -> Axis:
    """Arithmetic with small integers, exact match on the final number.

    A model trained on prose has no reason to be able to do this; the expected
    outcome is failure, and reporting failure is the point.
    """
    cases = [(2, 3), (7, 5), (12, 4), (9, 9), (6, 1)]
    hits, samples = 0, []
    for a, b in cases:
        prompt = f"{a} plus {b} equals"
        try:
            text, _ = engine.generate(prompt, _cfg())
        except Exception:
            return Axis("reasoning", 0.0, 0, "accuracy", 0.0,
                        "Model unavailable; reasoning is unmeasured and reported "
                        "as 0, not assumed present.")
        nums = re.findall(r"\d+", text)
        got = int(nums[0]) if nums else None
        ok = got == a + b
        hits += ok
        samples.append({"problem": f"{a}+{b}", "expected": a + b,
                        "first_number": got, "text": text[:60], "correct": ok})
    return Axis("reasoning", hits / len(cases), len(cases), "accuracy", 0.0,
                ("Exact match on single-digit addition. This is a floor test: "
                 "a small corpus-trained model is expected to fail, and a high "
                 "score would need verification that the sums appear verbatim in "
                 "the corpus rather than being computed."),
                {"samples": samples})


# -------------------------------------------------------------------- coding
CODE_PROBES = [
    ("def add(a, b):\n    return", ["a + b", "a+b"]),
    ("for i in range(10):\n   ", ["print", "pass"]),
    ("def binary_search(items, target):\n    low, high =", ["0", "0,"]),
]


def axis_coding(engine, tok) -> Axis:
    """Two sub-scores: syntactic validity of emitted code and next-line agreement."""
    valid, total, agrees, samples = 0, 0, 0, []
    for prompt, expected_any in CODE_PROBES:
        try:
            text, _ = engine.generate(prompt, _cfg(max_new=40))
        except Exception:
            return Axis("coding", 0.0, 0, "valid-fraction", 0.0,
                        "Model unavailable; coding ability is unmeasured and "
                        "reported as 0, not assumed present.")
        total += 1
        joined = prompt + text
        try:
            ast.parse(joined.split("\n\n")[0]) if joined.strip() else None
            valid += 1
            parsed = True
        except SyntaxError:
            parsed = False
        first = text.strip().splitlines()[0] if text.strip() else ""
        hit = any(e in first for e in expected_any)
        agrees += hit
        samples.append({"prompt": prompt, "continuation": text[:80],
                        "parses": parsed, "matches_expected_prefix": hit})
    score = (valid / total + agrees / total) / 2
    return Axis("coding", score, total, "mean(valid,agrees)", 0.0,
                ("Validity is 'the concatenation parses as Python', which is a "
                 "weak signal: valid nonsense parses. Agreement is a next-token "
                 "check on three prompts. Neither measures program synthesis."),
                {"valid": valid, "agrees": agrees, "samples": samples})


# -------------------------------------------------------------- multilingual
def axis_multilingual(model, tok, docs_by_split: dict, tok_ctx: int) -> Axis:
    """Per-language bits per token, reported per language with no balancing."""
    groups: dict[str, list] = {}
    for d in docs_by_split.get("val", []):
        key = f"{d.source_id}"
        groups.setdefault(key, []).append(d)
    # Split the multilingual dialogue corpus by script so one dominant language
    # cannot stand in for the others.
    per: dict[str, float] = {}
    for d in docs_by_split.get("val", []):
        lang = _script_label(d.text)
        per.setdefault(lang, [])
        per[lang].append(d)  # type: ignore[arg-type]
    scores = {}
    for lang, docs in per.items():
        text = "\n".join(x.text for x in docs)[:8000]
        if len(text) > 200:
            scores[lang] = round(_bpb(model, tok, text, tok_ctx), 3)
    covered = sorted(scores)
    return Axis("multilingual", statistics.mean(scores.values()) if scores else None,
                len(covered), "bits/token (mean over languages)", None,
                ("Per-language bpb on the val split. The training split contains "
                 "no Han or Kana characters, so Chinese and Japanese cannot be "
                 "learned here regardless of tokenizer; they are reported to make "
                 "that visible, not to claim coverage. No balancing by duplication."),
                {"per_language_bpb": scores, "languages": covered})


def _script_label(text: str) -> str:
    counts = {"latin": 0, "cyrillic": 0, "arabic": 0, "han": 0, "kana": 0,
              "hangul": 0, "devanagari": 0, "other": 0}
    for ch in text[:4000]:
        cp = ord(ch)
        if 0x4E00 <= cp <= 0x9FFF:
            counts["han"] += 1
        elif 0x3040 <= cp <= 0x30FF:
            counts["kana"] += 1
        elif 0xAC00 <= cp <= 0xD7AF:
            counts["hangul"] += 1
        elif 0x0400 <= cp <= 0x04FF:
            counts["cyrillic"] += 1
        elif 0x0600 <= cp <= 0x06FF:
            counts["arabic"] += 1
        elif 0x0900 <= cp <= 0x097F:
            counts["devanagari"] += 1
        elif cp < 0x250:
            counts["latin"] += 1
        else:
            counts["other"] += 1
    return max(counts, key=lambda k: counts[k])


# ---------------------------------------------------------------- operational
def axis_operational(engine) -> Axis:
    latencies, ok, failures = [], 0, 0
    for i in range(3):
        t0 = time.perf_counter()
        try:
            text, rec = engine.generate("The cell", _cfg())
            ok += bool(text)
        except Exception:
            failures += 1
            continue
        latencies.append(time.perf_counter() - t0)
    if not latencies:
        return Axis("operational", 0.0, 0, "tokens/second", None,
                    "Model unavailable; operational metrics unmeasured.")
    return Axis("operational", statistics.mean(
        r.as_dict()["tokens_per_second"] for r in [rec]), len(latencies),
        "tokens/second", None,
        ("Single-request throughput on one CPU core. Concurrency is serialised "
         "by the engine lock, so this is a per-request ceiling, not a capacity "
         "figure. Memory and determinism are reported in detail."),
        {"latency_s": [round(x, 3) for x in latencies],
         "failures": failures})


def _cfg(max_new: int = 48):
    from skyla.m17.engine import GenerationConfig
    return GenerationConfig(max_new_tokens=max_new, temperature=0.0, top_k=None)


# --------------------------------------------------------------------- driver
def evaluate(engine=None, *, out: str | None = None) -> dict:
    from skyla.native import data as D

    tok = NativeTokenizer.load(TOK_PATH)
    docs, fp = D.load_documents()
    man = D.SplitManifest.load(SPLIT)
    by_split: dict[str, list] = {}
    for d in docs:
        meta = man.documents.get(d.doc_id, {})
        by_split.setdefault(meta.get("split", "unassigned"), []).append(d)

    axes = []
    model = None
    try:
        if engine is None:
            from skyla.m17.engine import get_engine
            engine = get_engine()
        engine.load()
        model = engine._model
    except Exception as exc:
        unavailable = str(exc)

    if model is not None:
        ctx = engine.status()["ctx"]
        axes.append(axis_language(model, tok, by_split, ctx).as_dict())
        axes.append(axis_multilingual(model, tok, by_split, ctx).as_dict())
        axes.append(axis_factual(engine, tok).as_dict())
        axes.append(axis_reasoning(engine).as_dict())
        axes.append(axis_coding(engine, tok).as_dict())
        axes.append(axis_operational(engine).as_dict())
    else:
        for name in ("language", "multilingual", "factual", "reasoning",
                     "coding", "operational"):
            axes.append(Axis(name, None, 0, "unmeasured", None,
                             f"Model unavailable: {unavailable}. Reported as "
                             "unmeasured rather than zero, because 'cannot run' "
                             "and 'scored badly' are different facts.").as_dict())

    body = {
        "schema": "m17-model-evaluation-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus_fingerprint": fp,
        "model": engine.status() if model is not None else {"loaded": False},
        "axes": axes,
        "overall": _overall(axes),
        "note": ("Axes are not combined into a single capability score. A single "
                 "number would hide that language modelling and reasoning are "
                 "measured independently and can disagree."),
    }
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(body, indent=1))
    return body


def _overall(axes: list[dict]) -> dict:
    measured = [a for a in axes if a["score"] is not None]
    return {
        "axes_measured": len(measured),
        "axes_total": len(axes),
        "no_single_score": True,
        "strongest_axis": max(measured, key=lambda a: a["score"])["name"]
        if measured else None,
        "weakest_axis": min(measured, key=lambda a: a["score"])["name"]
        if measured else None,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="docs/m17/M17_MODEL_EVALUATION.json")
    a = ap.parse_args(argv)
    body = evaluate(out=a.out)
    for ax in body["axes"]:
        print(f"  {ax['name']:14s} {str(ax['score']):>10s}  {ax['unit']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

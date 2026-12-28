"""Controlled generation evaluation for PRIME EVAL.

Measures what can be measured mechanically, and is explicit about what cannot.

The milestone's warning is the design constraint here: *do not label simple
lexical statistics as general intelligence*. Repetition rates, entropy and
memorisation overlap say something about output quality and nothing about
capability. Every function returns raw measurements; nothing in this module
produces a composite "intelligence score", because any such number would be a
judgement dressed up as arithmetic.

Human review: a blind rubric is defined in `HUMAN_REVIEW_PROTOCOL` with fixed
prompts and a documented scale. It is a protocol, not an executed study -- no
human raters were available, so no human-review results are reported. Claiming
otherwise would be fabrication.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import time
from dataclasses import dataclass, field

from skyla.evaluation.metrics import (
    diversity_metrics,
    memorization_metrics,
    repetition_metrics,
    text_integrity,
)

# ---------------------------------------------------------------------------
# fixed prompts and settings
# ---------------------------------------------------------------------------

# Prompts are fixed so a rerun compares like with like. They are drawn from the
# register the model was trained on, which is the fairest test available: a
# prompt from an unrelated domain would measure domain mismatch, not model
# quality.
FIXED_PROMPTS: list[dict] = [
    {"id": "doc-heading", "prompt": "# SKYLA", "kind": "markdown"},
    {"id": "code-def", "prompt": "def validate(request):", "kind": "python"},
    {"id": "prose-sentence", "prompt": "The firewall must", "kind": "prose"},
    {"id": "list-item", "prompt": "- Commit:", "kind": "structured"},
    {"id": "table-row", "prompt": "| Check | Result |", "kind": "structured"},
]

# One decoding configuration, recorded with every result. Multiple temperatures
# would multiply runtime for little added insight at this model size.
FIXED_SETTINGS = {"temperature": 0.8, "top_k": None, "max_tokens": 80,
                  "seed": 0}


@dataclass
class GenerationConfig:
    temperature: float = 0.8
    max_tokens: int = 80
    seed: int = 0

    def fingerprint(self) -> str:
        return hashlib.sha256(
            json.dumps({"t": self.temperature, "n": self.max_tokens,
                        "s": self.seed}, sort_keys=True).encode()
        ).hexdigest()[:16]


# ---------------------------------------------------------------------------
# sampling
# ---------------------------------------------------------------------------

def generate(cfg, params: dict, tokenizer, prompt: str,
             gcfg: GenerationConfig) -> dict:
    """Sample a continuation and record exactly what the model produced.

    Greedy at temperature 0, otherwise multinomial. The RNG is seeded per call,
    so the same (prompt, settings, seed) reproduces the same text.
    """
    from skyla.prime.model import forward, softmax

    rng = random.Random(gcfg.seed)
    ids = tokenizer.encode(prompt) if prompt else [tokenizer.vocab_size - 1]
    ctx = ids[-cfg.block_size:]
    produced: list[int] = []
    per_token: list[dict] = []
    t0 = time.perf_counter()

    for _ in range(gcfg.max_tokens):
        logits, _ = forward(cfg, params, ctx)
        row = logits[-1]
        if gcfg.temperature <= 0:
            nxt = max(range(len(row)), key=lambda v: row[v])
            p = 1.0
        else:
            probs = softmax([v / gcfg.temperature for v in row])
            r = rng.random()
            acc = 0.0
            nxt = len(probs) - 1
            for v, pv in enumerate(probs):
                acc += pv
                if r <= acc:
                    nxt = v
                    p = pv
                    break
        # record the probability the model assigned to what it chose, which is
        # the number that separates confident output from noise
        per_token.append({"id": nxt, "p": p})
        produced.append(nxt)
        ids.append(nxt)
        ctx = ids[-cfg.block_size:]

    elapsed = time.perf_counter() - t0
    text = tokenizer.decode(produced)
    return {
        "prompt": prompt,
        "text": text,
        "token_ids": produced,
        "n_tokens": len(produced),
        "elapsed_seconds": elapsed,
        "tokens_per_second": len(produced) / elapsed if elapsed else 0.0,
        "mean_token_probability": (sum(t["p"] for t in per_token) / len(per_token)
                                   if per_token else 0.0),
        "settings": gcfg.__dict__,
        "settings_fingerprint": gcfg.fingerprint(),
    }


# ---------------------------------------------------------------------------
# structured-output checks
# ---------------------------------------------------------------------------

def structure_metrics(text: str, kind: str) -> dict:
    """Check whether the output keeps the shape the prompt implied.

    These are shallow syntactic checks. They are reported as "broken structure",
    never as "incoherent", because a document can keep perfect markdown shape
    while saying nothing.
    """
    out = {"kind": kind, "chars": len(text), "lines": text.count("\n") + 1}
    if kind == "markdown":
        out["has_heading"] = any(l.startswith("#") for l in text.splitlines())
        out["unclosed_bold"] = text.count("**") % 2 == 1
        out["unclosed_code_fence"] = text.count("```") % 2 == 1
    elif kind == "python":
        import io
        import tokenize
        try:
            list(tokenize.generate_tokens(io.StringIO(text).readline))
            out["valid_python_tokens"] = True
        except (tokenize.TokenError, IndentationError, SyntaxError):
            out["valid_python_tokens"] = False
    elif kind == "structured":
        info = [l for l in text.splitlines() if l.strip().startswith(("|", "-"))]
        out["structured_lines"] = len(info)
        out["structured_line_fraction"] = len(info) / max(1, out["lines"])
    out["broken"] = _looks_broken(out)
    return out


def _looks_broken(m: dict) -> bool:
    if m.get("unclosed_bold") or m.get("unclosed_code_fence"):
        return True
    if m.get("valid_python_tokens") is False:
        return True
    return False


# ---------------------------------------------------------------------------
# full generation evaluation
# ---------------------------------------------------------------------------

def evaluate_generation(cfg, params: dict, tokenizer, training_text: str,
                        gcfg: GenerationConfig | None = None,
                        prompts: list[dict] | None = None) -> dict:
    """Run every fixed prompt and aggregate the measurements.

    `training_text` is the concatenated training split, used only for the
    memorisation check. It must be the *training* data: comparing generation to
    held-out data would measure nothing.
    """
    gcfg = gcfg or GenerationConfig()
    prompts = prompts or FIXED_PROMPTS
    results = []
    for p in prompts:
        gen = generate(cfg, params, tokenizer, p["prompt"], gcfg)
        mem = memorization_metrics(gen["text"], training_text)
        item = {
            "prompt_id": p["id"],
            "kind": p["kind"],
            **{k: gen[k] for k in ("prompt", "text", "n_tokens",
                                   "elapsed_seconds", "tokens_per_second",
                                   "mean_token_probability")},
            "repetition_2": repetition_metrics(gen["token_ids"], 2),
            "repetition_3": repetition_metrics(gen["token_ids"], 3),
            "diversity": diversity_metrics(gen["token_ids"]),
            "integrity": text_integrity(gen["text"], gen["n_tokens"]),
            "structure": structure_metrics(gen["text"], p["kind"]),
            "memorization": mem,
        }
        results.append(item)

    return {
        "settings": gcfg.__dict__,
        "settings_fingerprint": gcfg.fingerprint(),
        "results": results,
        "summary": summarize_generation(results),
    }


def summarize_generation(results: list[dict]) -> dict:
    """Aggregate across prompts. Averages only; no composite score."""
    n = len(results)
    if not n:
        return {"n_prompts": 0}
    return {
        "n_prompts": n,
        "mean_distinct_3gram_ratio": sum(r["repetition_3"]["distinct_ratio"]
                                         for r in results) / n,
        "mean_entropy_bits": sum(r["diversity"]["entropy_bits"] for r in results) / n,
        "mean_max_token_share": sum(r["diversity"]["max_token_share"]
                                    for r in results) / n,
        "broken_text_count": sum(1 for r in results if r["integrity"]["looks_broken"]),
        "broken_structure_count": sum(1 for r in results if r["structure"]["broken"]),
        "memorized_count": sum(1 for r in results if r["memorization"]["exceeds_threshold"]),
        "mean_token_probability": sum(r["mean_token_probability"]
                                      for r in results) / n,
        "max_longest_repeat_run": max(r["repetition_2"]["longest_repeat_run"]
                                      for r in results),
        "note": ("Lexical statistics only. These do not measure coherence, "
                 "reasoning, or general intelligence and must not be reported "
                 "as if they did."),
    }


# ---------------------------------------------------------------------------
# human review protocol (defined, not executed)
# ---------------------------------------------------------------------------

HUMAN_REVIEW_PROTOCOL = {
    "status": "defined, not executed",
    "why_not_executed": (
        "No human raters were available. Reporting ratings without raters "
        "would be fabrication, so this section records the protocol only."
    ),
    "blinding": (
        "Outputs from each model are presented in random order with model "
        "identity removed and labelled A/B/C. The mapping is held by the "
        "session organiser and revealed only after all ratings are recorded."
    ),
    "sample_size": "All 5 fixed prompts x every model under comparison.",
    "rubric": [
        {"dimension": "syntactic validity",
         "question": "Is the output valid in the format the prompt implied?",
         "scale": "1 = broken, 2 = partly valid, 3 = valid"},
        {"dimension": "local coherence",
         "question": "Do adjacent sentences or clauses relate to each other?",
         "scale": "1 = unrelated, 2 = loosely related, 3 = coherent"},
        {"dimension": "prompt relevance",
         "question": "Does the continuation follow from the prompt's topic?",
         "scale": "1 = unrelated, 2 = tangential, 3 = on topic"},
        {"dimension": "memorisation",
         "question": "Is this verbatim text from the training corpus?",
         "scale": "1 = clearly copied, 2 = partly, 3 = novel"},
    ],
    "limitations": [
        "At 112k parameters the expected rating is near the floor on every "
        "dimension, so the rubric will not discriminate between good models; it "
        "is calibrated for models worth comparing later.",
        "A single rater cannot establish inter-rater reliability.",
        "Prompts come from the training register, which favours the model.",
        "Three-point scales are coarse and prone to central tendency.",
    ],
}

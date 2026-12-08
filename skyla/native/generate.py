"""Inference: autoregressive generation from a saved checkpoint.

Scope, stated up front because it bounds what any output means: this model was
trained on 3.6 MB of text for a few hours on two CPU cores from random
initialisation. It learns local statistical structure -- which bytes follow which,
which words co-occur, some formatting conventions of the corpus. It does **not**
possess general knowledge, reasoning, factual recall, or code competence. Samples
in the report are shown unedited, good and bad, including ones that degenerate.

Interface
---------
``temperature``   scales logits before softmax. 0 means greedy.
``top_k``         truncates to the k highest-probability tokens; ``None`` disables.
                  Included because the justification is measurable: at 512
                  vocabulary and 224K parameters the tail of the distribution is
                  mostly noise, and top-k is the cheapest way to show that.
``seed``          seeds the sampler. Greedy is fully deterministic regardless.

Diagnostics
-----------
Generation can fail in ways that a pretty sample hides: it can loop, it can fall
into whitespace, it can emit bytes that decode to replacement characters. Rather
than trust the reader to spot this, ``generate`` returns a report with
distinct-token ratio, longest repeated n-gram, and the count of U+FFFD, and the
report shows those alongside every sample.
"""
from __future__ import annotations

import math
import random
from collections import Counter

from .model import NativeModel, softmax
from .tokenizer import BOS, EOS, PAD, NativeTokenizer


def generate(model: NativeModel, tokenizer: NativeTokenizer, prompt: str,
             *, max_new_tokens: int = 120, temperature: float = 0.8,
             top_k: int | None = 40, seed: int = 0,
             stop_at_eos: bool = True) -> dict:
    """Generate a continuation of ``prompt``.

    Returns ``{"text", "new_ids", "stopped_on_eos", "diagnostics"}``.

    The prompt is tokenised without a BOS and the first predicted token is the
    token after the last prompt token, which is what the model was trained to
    predict.
    """
    if temperature < 0:
        raise ValueError("temperature must be >= 0")
    if max_new_tokens <= 0:
        raise ValueError("max_new_tokens must be positive")
    if top_k is not None and top_k < 1:
        raise ValueError("top_k must be >= 1 or None")

    ids = tokenizer.encode(prompt)
    rng = random.Random(seed)
    new_ids: list[int] = []
    stopped = False
    ctx = model.ctx

    for _ in range(max_new_tokens):
        window = ids[-ctx:] if len(ids) > ctx else ids
        if not window:
            window = [32]                              # a single space byte
        logits, _cache = model.forward(window)
        z = logits[-1]

        if temperature == 0.0:
            nxt = max(range(len(z)), key=lambda i: z[i])
        else:
            scaled = [zi / temperature for zi in z]
            if top_k is not None and top_k < len(scaled):
                order = sorted(range(len(scaled)), key=lambda i: scaled[i],
                               reverse=True)
                keep = set(order[:top_k])
                floor = min(scaled[i] for i in keep)
                scaled = [v if i in keep else floor - 1e9
                          for i, v in enumerate(scaled)]
            probs = softmax(scaled)
            nxt = _sample(probs, rng)

        # Never emit a structural token: the model may assign it mass because it
        # appears in the data pipeline as a separator, but emitting it mid-stream
        # is a decoding error rather than a prediction.
        if nxt >= tokenizer.vocab_size:
            nxt %= tokenizer.vocab_size
        if nxt == EOS:
            if stop_at_eos:
                stopped = True
                break
            continue
        if nxt in (PAD, BOS):
            continue
        ids.append(nxt)
        new_ids.append(nxt)

    text = tokenizer.decode(new_ids)
    return {
        "text": text,
        "new_ids": new_ids,
        "stopped_on_eos": stopped,
        "diagnostics": diagnose(new_ids, text),
    }


def _sample(probs: list[float], rng: random.Random) -> int:
    r = rng.random()
    acc = 0.0
    for i, p in enumerate(probs):
        acc += p
        if r <= acc:
            return i
    return len(probs) - 1


def diagnose(new_ids: list[int], text: str) -> dict:
    """Quantify the ways a short sample can be degenerate.

    ``distinct_ratio``     unique tokens / total tokens. A model that loops has a
                           low one; a model producing noise has a high one.
    ``longest_repeat``     length of the longest n-gram (n >= 3) that occurs more
                           than once, in tokens. Looping shows up here first.
    ``replacement_chars``  count of U+FFFD, which indicates the model emitted byte
                           sequences that are not valid UTF-8.
    ``whitespace_ratio``   fraction of characters that are whitespace. High values
                           mean the model fell into a blank-run mode.
    """
    n = len(new_ids)
    if n == 0:
        return {"tokens": 0, "distinct_ratio": 0.0, "longest_repeat": 0,
                "replacement_chars": text.count("\ufffd"),
                "whitespace_ratio": 0.0}
    counts = Counter(new_ids)
    longest = 0
    for size in range(3, min(n, 12) + 1):
        seen = set()
        found = False
        for i in range(n - size + 1):
            gram = tuple(new_ids[i:i + size])
            if gram in seen:
                found = True
                break
            seen.add(gram)
        if found:
            longest = size
        else:
            break
    return {
        "tokens": n,
        "distinct_ratio": len(counts) / n,
        "longest_repeat": longest,
        "replacement_chars": text.count("\ufffd"),
        "whitespace_ratio": (sum(ch.isspace() for ch in text) / len(text)
                             if text else 0.0),
    }


def generate_greedy(model, tokenizer, prompt: str, max_new_tokens: int = 120) -> dict:
    """Deterministic greedy decode. Same input, same output, always."""
    return generate(model, tokenizer, prompt, max_new_tokens=max_new_tokens,
                    temperature=0.0, top_k=None)


def perplexity(loss_per_token: float) -> float:
    """exp(cross-entropy). Reported per token, so it carries the tokenizer's
    denominator and is **not** comparable across tokenizers."""
    return math.exp(loss_per_token)

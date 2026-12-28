"""Reference baselines, evaluated on the same splits as the model.

Why these exist
---------------
A language model's loss means nothing on its own. ``ln(V)`` is what a uniform
guess scores; a unigram scores the entropy of the corpus; a bigram scores the
entropy of the corpus given one previous symbol. If the transformer does not beat
the bigram, it has not learned conditional structure beyond adjacent symbols, and
the honest report says so rather than quoting a loss in isolation.

Why bits per byte
-----------------
Each baseline has a different natural denominator: a byte model predicts bytes, a
BPE model predicts tokens of 1.76 bytes. Dividing everything by bytes makes them
comparable *and* makes the uniform baseline a fixed, checkable number:
``log2(256) = 8.0`` bits/byte for a byte-uniform predictor.

Two conversion routes, both implemented because they disagree slightly and the
disagreement is informative:

``empirical``  total negative log-likelihood over the held-out text, divided by
               the number of UTF-8 bytes in that text. Exact for whatever the
               model actually assigned.
``analytic``   ``bits_per_token / bytes_per_token`` using the split's measured
               bytes-per-token under the model's own tokenizer. This is what
               almost every paper reports, and it silently assumes the
               tokenizer's average is the right one for the text being scored.

The report uses ``empirical`` for cross-model comparison and notes where
``analytic`` differs.

Smoothing
---------
Both n-gram baselines use add-k smoothing with ``k = 0.1``. Without smoothing an
unseen context has zero probability and the loss is infinite, which is not a
number a reader can compare against. ``k`` is fixed before looking at any test
result. Smoothing costs a little on seen contexts and saves the whole comparison
on unseen ones.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict

LN2 = math.log(2.0)


class UniformBaseline:
    """Predicts every token with equal probability.

    Loss per token is ``ln(V)``; bits per byte is ``log2(V) / bytes_per_token``.
    This is the floor any real model must clear, and it is the only baseline whose
    score can be computed without looking at the data at all.
    """

    def __init__(self, vocab_size: int):
        self.vocab_size = vocab_size

    def evaluate(self, ids: list[int], bytes_per_token: float) -> dict:
        loss = math.log(self.vocab_size)
        bpb = (loss / LN2) / bytes_per_token
        return {"name": "uniform", "loss_per_token": loss,
                "bits_per_token": loss / LN2, "bits_per_byte": bpb,
                "tokens": len(ids) - 1}


class UnigramBaseline:
    """Predicts symbols by their frequency in the training text.

    ``k`` is the add-k smoothing constant. Applied per symbol, so the smoothed
    distribution is ``(count + k) / (total + k * n_symbols)``.
    """

    def __init__(self, k: float = 0.1):
        self.k = k
        self.counts: Counter = Counter()
        self.total = 0

    def fit(self, data: list[int]) -> "UnigramBaseline":
        self.counts = Counter(data)
        self.total = len(data)
        return self

    def nll(self, data: list[int], vocab_size: int) -> float:
        k = self.k
        denom = self.total + k * vocab_size
        total = 0.0
        for sym in data:
            p = (self.counts.get(sym, 0) + k) / denom
            total += -math.log(p)
        return total


class BigramBaseline:
    """Conditional distribution of the next symbol given the previous one."""

    def __init__(self, k: float = 0.1):
        self.k = k
        self.counts: dict[int, Counter] = defaultdict(Counter)
        self.context_total: Counter = Counter()

    def fit(self, data: list[int]) -> "BigramBaseline":
        for a, b in zip(data, data[1:]):
            self.counts[a][b] += 1
            self.context_total[a] += 1
        return self

    def nll(self, data: list[int], vocab_size: int) -> float:
        k = self.k
        total = 0.0
        for a, b in zip(data, data[1:]):
            ctx = self.counts.get(a)
            denom = self.context_total.get(a, 0) + k * vocab_size
            p = ((ctx.get(b, 0) if ctx else 0) + k) / denom
            total += -math.log(p)
        return total


def score_by_bytes(nll_nats: float, n_bytes: int) -> dict:
    """Convert a total negative log-likelihood into per-byte metrics."""
    if n_bytes <= 0:
        raise ValueError("n_bytes must be positive")
    bpb = (nll_nats / LN2) / n_bytes
    return {"nll_nats": nll_nats, "n_bytes": n_bytes, "bits_per_byte": bpb,
            "nats_per_byte": nll_nats / n_bytes}


def evaluate_baselines(train_text: str, eval_text: str,
                       tokenizer=None) -> dict:
    """Score every baseline on the same held-out text.

    Two families, because they answer different questions:

    * **byte-level** -- no tokenizer at all. The denominator is the byte, so these
      numbers are directly comparable to each other and to the transformer's
      empirical bits/byte.
    * **token-level** -- using the model's own tokenizer, to show how much of the
      transformer's apparent advantage is just BPE compression rather than
      modelling.

    ``train_text`` fits every baseline. ``eval_text`` is scored. Neither is
    modified.
    """
    out: dict[str, dict] = {}
    eval_bytes = len(eval_text.encode("utf-8"))
    train_bytes = train_text.encode("utf-8")
    eval_bytes_seq = eval_text.encode("utf-8")

    # --- uniform over bytes
    uni = UniformBaseline(256)
    out["uniform_byte"] = {**score_by_bytes(math.log(256) * (len(eval_bytes_seq) - 1),
                                            eval_bytes),
                           "note": "log2(256)=8.0 bits/byte by construction"}

    # --- byte unigram
    buni = UnigramBaseline().fit(list(train_bytes))
    out["unigram_byte"] = score_by_bytes(buni.nll(list(eval_bytes_seq), 256),
                                         eval_bytes)

    # --- byte bigram
    bbi = BigramBaseline().fit(list(train_bytes))
    out["bigram_byte"] = score_by_bytes(bbi.nll(list(eval_bytes_seq), 256),
                                        eval_bytes)

    if tokenizer is not None:
        train_ids = tokenizer.encode(train_text)
        eval_ids = tokenizer.encode(eval_text)
        V = tokenizer.vocab_size
        bpt = eval_bytes / len(eval_ids) if eval_ids else 0.0
        out["_tokenizer"] = {"vocab_size": V, "bytes_per_token": bpt,
                             "train_tokens": len(train_ids),
                             "eval_tokens": len(eval_ids)}

        t_uni = UnigramBaseline().fit(train_ids)
        nll = t_uni.nll(eval_ids, V)
        out["unigram_token"] = {
            **score_by_bytes(nll, eval_bytes),
            "loss_per_token": nll / len(eval_ids),
            "bits_per_token": (nll / len(eval_ids)) / LN2,
        }

        t_bi = BigramBaseline().fit(train_ids)
        nll = t_bi.nll(eval_ids, V)
        out["bigram_token"] = {
            **score_by_bytes(nll, eval_bytes),
            "loss_per_token": nll / len(eval_ids),
            "bits_per_token": (nll / len(eval_ids)) / LN2,
        }

    return out


def random_baseline_bits_per_byte(vocab_size: int, bytes_per_token: float) -> float:
    """Bits/byte for a uniformly random predictor over ``vocab_size`` symbols.

    Stated explicitly because "better than random" is sometimes claimed without
    saying which random. Here random over tokens is ``log2(V)/bpt``, which is
    *worse* than random over bytes for a compressed tokenizer -- a useful reminder
    that a model can beat token-random while still losing to byte-uniform.
    """
    return (math.log(vocab_size) / LN2) / bytes_per_token

"""Independent statistical baselines for PRIME EVAL.

Every baseline here satisfies four constraints, and each is enforced by
construction rather than by convention:

  1. Fitted exclusively on a training split passed in by the caller. Nothing in
     this module reads a file or reaches for a corpus on its own, so a caller
     cannot accidentally fit on validation or test data.
  2. Scored on exactly the same held-out text as every other model, through the
     same `score_text` entry point.
  3. Smoothing and unknown handling documented on the class, not buried in code.
  4. Reproducible: fitting is a pure function of the training tokens.

Why a bigram is the bar that matters: on a corpus as repetitive as this one, an
n-gram model is genuinely strong. In the Stage 1/2 run the transformer lost to
it. Scoring against a uniform distribution alone would have made almost any
model look adequate, so these baselines are the honesty mechanism.

All models work in *byte space* by default. That is deliberate: the transformer
uses a 512-token BPE vocabulary while the n-gram baselines would naturally use
characters or bytes. Comparing bits/token across those vocabularies is
meaningless, but bits/byte is well defined for both. Each model reports the
number of raw bytes its scored region covers, so `bits_per_byte` is computed
against a real denominator rather than an assumed one.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

LN2 = math.log(2.0)


# ---------------------------------------------------------------------------
# shared protocol
# ---------------------------------------------------------------------------

class Baseline:
    """Interface every baseline implements.

    `score` returns raw sums, not averages, so that a caller combining several
    documents gets the correctly weighted total. Returning a mean would silently
    weight a 10-token document equally with a 10,000-token one.
    """
    name: str = "baseline"

    def fit(self, train_text: str) -> "Baseline":
        raise NotImplementedError

    def score(self, text: str) -> tuple[float, int, int]:
        """Return (nll_nats, n_scored_tokens, n_scored_bytes)."""
        raise NotImplementedError

    def describe(self) -> dict:
        return {"name": self.name}

    def _empty(self) -> tuple[float, int, int]:
        return 0.0, 0, 0


def _safe_log(p: float) -> float:
    """Clamp before log so one impossible token cannot produce inf.

    A floor at 1e-12 caps a single-surprise token at about 27.6 nats. Without a
    floor, one unseen symbol would make the whole corpus score infinite and the
    comparison useless. The floor is documented rather than hidden because it
    does bias the result for heavy-tailed distributions.
    """
    return -math.log(p if p > 1e-12 else 1e-12)


# ---------------------------------------------------------------------------
# uniform
# ---------------------------------------------------------------------------

@dataclass
class UniformBaseline(Baseline):
    """Assigns equal probability to every symbol in the alphabet.

    The alphabet is established from the training text only. At byte level that
    is at most 256 symbols, so the uniform byte model scores exactly 8 bits/byte
    -- which is a useful anchor: any model above 8 bits/byte is worse than
    storing the raw bytes.
    """
    alphabet_size: int = 256
    name: str = "uniform-byte"

    def fit(self, train_text: str) -> "UniformBaseline":
        self.alphabet_size = max(2, len(set(train_text.encode())))
        return self

    def score(self, text: str) -> tuple[float, int, int]:
        raw = text.encode()
        if not raw:
            return self._empty()
        p = 1.0 / self.alphabet_size
        return -len(raw) * math.log(p), len(raw), len(raw)

    def describe(self) -> dict:
        return {"name": self.name, "alphabet_size": self.alphabet_size,
                "smoothing": "none; fixed uniform over the training alphabet",
                "unk_handling": "all bytes are in the alphabet by construction"}


# ---------------------------------------------------------------------------
# n-gram family
# ---------------------------------------------------------------------------

@dataclass
class NGramBaseline(Baseline):
    """Add-k smoothed n-gram over bytes.

    Smoothing: add-k with k = `smoothing`. The estimate for context c and next
    symbol x is

        P(x | c) = (count(c, x) + k) / (count(c) + k * V)

    where V is the alphabet size observed in training. k = 1 is Laplace; the
    default is 0.1 because with a 256-symbol alphabet Laplace over-smooths badly
    on small counts.

    Context backoff: contexts seen fewer than `min_context_count` times fall
    back to the longest suffix that is well attested. This is a stub, not
    Kneser-Ney. It is documented as weak on purpose -- claiming a sophisticated
    interpolated model would be a claim we have not verified.

    Unknown handling: a symbol not in the training alphabet gets probability
    k / (count(c) + k*V). It is never given probability zero, so a test document
    containing a byte absent from training cannot make the score infinite.
    """
    order: int = 2
    smoothing: float = 0.1
    min_context_count: int = 1
    alphabet_size: int = 256
    # counts[length] maps a context tuple of that length to {symbol: count}.
    # Storing every length from 0 to order-1 is what makes backoff correct: for
    # a unigram the only context is the empty tuple, and an implementation that
    # treats "length 0" as "no context" silently degrades the unigram to a
    # uniform model. That bug produced a unigram score identical to uniform on
    # the first run of this module.
    by_length: dict = field(default_factory=dict)
    alphabet_size: int = 256
    name: str = "ngram"

    def fit(self, train_text: str) -> "NGramBaseline":
        raw = train_text.encode()
        self.alphabet_size = max(2, len(set(raw)))
        V = self.alphabet_size
        self.by_length = {}
        for length in range(self.order):
            self.by_length[length] = defaultdict(lambda: defaultdict(int))
        for i, nxt in enumerate(raw):
            for length in range(self.order):
                if i < length:
                    continue
                ctx = tuple(raw[i - length:i])
                self.by_length[length][ctx][nxt] += 1
        # plain dicts so the model is comparable and JSON-serialisable
        self.by_length = {L: {k: dict(v) for k, v in tbl.items()}
                          for L, tbl in self.by_length.items()}
        self._totals = {L: {k: sum(v.values()) for k, v in tbl.items()}
                        for L, tbl in self.by_length.items()}
        self.name = f"{self.order}-gram-byte"
        return self

    def _pick_length(self, raw: bytes, i: int) -> int:
        """Longest attested context length ending just before position i."""
        for length in range(self.order - 1, -1, -1):
            if i < length:
                continue
            total = self._totals[length].get(tuple(raw[i - length:i]), 0)
            if total >= self.min_context_count:
                return length
        return -1  # nothing attested at all

    def score(self, text: str) -> tuple[float, int, int]:
        raw = text.encode()
        if not raw:
            return self._empty()
        V = self.alphabet_size
        k = self.smoothing
        floor_p = 1.0 / V
        nll = 0.0
        for i, x in enumerate(raw):
            length = self._pick_length(raw, i)
            if length < 0:
                nll += _safe_log(floor_p)
                continue
            ctx = tuple(raw[i - length:i])
            c = self.by_length[length].get(ctx, {})
            total = self._totals[length].get(ctx, 0)
            nll += _safe_log((c.get(x, 0) + k) / (total + k * V))
        return nll, len(raw), len(raw)

    def scored_region_note(self) -> str:
        return ("scores every byte from position 0; positions with no attested "
                "context use a uniform-over-alphabet estimate, and byte and "
                "token denominators therefore cover the whole document")

    def describe(self) -> dict:
        return {"name": self.name, "order": self.order,
                "smoothing": f"add-k with k={self.smoothing}",
                "backoff": f"longest attested suffix of length 0..{self.order - 1}, "
                           f"min_context_count={self.min_context_count}",
                "unk_handling": f"add-k mass k/(count+kV) with V={self.alphabet_size}",
                "contexts": {L: len(t) for L, t in self.by_length.items()},
                "note": self.scored_region_note()}


def fit_ngram(train_text: str, order: int, smoothing: float = 0.1,
              min_context_count: int = 1) -> NGramBaseline:
    return NGramBaseline(order=order, smoothing=smoothing,
                         min_context_count=min_context_count).fit(train_text)


# ---------------------------------------------------------------------------
# concrete baselines named in the milestone
# ---------------------------------------------------------------------------

def uniform_baseline(train_text: str) -> UniformBaseline:
    return UniformBaseline().fit(train_text)


def unigram_baseline(train_text: str, smoothing: float = 0.1) -> NGramBaseline:
    """Order-1: P(x) = (count(x) + k) / (N + kV)."""
    return fit_ngram(train_text, order=1, smoothing=smoothing)


def bigram_baseline(train_text: str, smoothing: float = 0.1) -> NGramBaseline:
    return fit_ngram(train_text, order=2, smoothing=smoothing)


def trigram_baseline(train_text: str, smoothing: float = 0.1,
                     ) -> NGramBaseline:
    """Order-3. Feasible here: ~1.5 MB of training text gives ~500k contexts.

    Memory is the constraint, not time. Storing a dict per context costs roughly
    200 bytes for the key plus the inner dict, so a trigram over 1.5 MB is on the
    order of 100-200 MB. That fits in 3 GB but is the reason order 4 is not
    offered by default.
    """
    return fit_ngram(train_text, order=3, smoothing=smoothing)


# ---------------------------------------------------------------------------
# scoring harness
# ---------------------------------------------------------------------------

def score_documents(model: Baseline, texts: list[str]) -> dict:
    """Score a list of documents and return correctly weighted totals.

    Sums are accumulated across documents, so a 10-token document does not carry
    the same weight as a 10,000-token one. Per-document results are also
    returned so a single pathological document can be identified rather than
    hidden inside an average.
    """
    total_nll = 0.0
    total_tokens = 0
    total_bytes = 0
    per_doc = []
    for text in texts:
        nll, n_tok, n_bytes = model.score(text)
        total_nll += nll
        total_tokens += n_tok
        total_bytes += n_bytes
        per_doc.append({
            "chars": len(text),
            "nll_nats": nll,
            "n_tokens": n_tok,
            "n_bytes": n_bytes,
            "bits_per_byte": (nll / (n_bytes * LN2)) if n_bytes else float("nan"),
        })
    return {"nll_nats": total_nll, "n_tokens": total_tokens,
            "n_bytes": total_bytes, "documents": per_doc}

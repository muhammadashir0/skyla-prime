"""Evaluation runner for PRIME EVAL.

Orchestrates: dataset → (baselines | SKYLA model) → metrics → reproducible
report. Designed for 2 vCPUs, 3 GB RAM, pure Python, and bounded runtime.

Three evaluation regimes are distinguished, and the distinction is the whole
point of this module's design:

  `no_leakage`   A fresh model trained on the dataset module's train split. No
                 document in test was ever seen. This is the only regime that
                 supports a clean generalisation claim.

  `partial_leak` The v0.1 model, evaluated on the dataset module's test split.
                 v0.1 was trained on a *token-offset* split of an older corpus,
                 so some of these documents were partly in its training data.
                 Reported for continuity with the published figure, labelled.

  `provably_unseen` The v0.1 model, evaluated only on documents that start
                 entirely after its training boundary. This is the strongest
                 honest claim available for v0.1: no byte of these documents was
                 in its training data.

Reporting only the third would be flattering; reporting only the second would
conflate a leaked score with a clean one. Both are produced, labelled, and
carried into the report.
"""

from __future__ import annotations

import json
import math
import resource
import time
from pathlib import Path

from skyla.evaluation.baselines import (
    bigram_baseline,
    score_documents,
    trigram_baseline,
    uniform_baseline,
    unigram_baseline,
)
from skyla.evaluation.datasets import (
    Dataset,
    build_dataset,
    documents_unseen_by_token_split,
)
from skyla.evaluation.metrics import LN2, MetricSet, generalization_gap

# ---------------------------------------------------------------------------
# resource accounting
# ---------------------------------------------------------------------------

def peak_rss_mb() -> float:
    """Process peak resident set size in MB. ru_maxrss is KiB on Linux."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


class Bounded:
    """Refuse work that would exceed a declared budget.

    Long-running background processes are explicitly disallowed for this
    milestone, so every entry point checks its estimated cost before starting.
    An evaluation that silently runs for an hour is a failed experiment even if
    it eventually succeeds.
    """

    def __init__(self, max_seconds: float = 600.0, label: str = "job"):
        self.max_seconds = max_seconds
        self.label = label
        self.started = time.perf_counter()

    def check(self, estimated_remaining: float = 0.0) -> None:
        elapsed = time.perf_counter() - self.started
        if elapsed + estimated_remaining > self.max_seconds:
            raise TimeoutError(
                f"{self.label}: would exceed {self.max_seconds:.0f}s budget "
                f"(elapsed {elapsed:.1f}s, estimated remaining "
                f"{estimated_remaining:.1f}s)"
            )

    @property
    def elapsed(self) -> float:
        return time.perf_counter() - self.started


# ---------------------------------------------------------------------------
# SKYLA model scoring
# ---------------------------------------------------------------------------

def load_skyla(path: str | Path, *, purpose: str = "evaluation",
               model_registry=None, admit: bool = True):
    """Load a checkpoint, rejecting anything that is not a valid SKYLA model.

    A checkpoint is a JSON file of floats with a declared config. Loading an
    arbitrary JSON as if it were weights would produce a model that runs and
    scores nonsense, so the shape and format are validated here rather than
    trusted.

    Two governance checks run before any weight is read:

    1. **Model quarantine.** If a `skyla.data.guardian.ModelRegistry` is
       supplied, the file's SHA-256 must resolve to a record whose state
       permits this purpose. The repository registry marks v0.1 CONTAMINATED,
       so scoring it for a report is refused -- the numbers are still on disk
       and in the evaluation records, but recomputing them is not a routine
       operation. Pass `purpose="inspection"` to read a contaminated artifact
       deliberately; that is an audit action, not a measurement.

    2. **Checkpoint provenance.** A checkpoint written by a manifested training
       run embeds its dataset version, split id and manifest fingerprint. Those
       are returned in `meta` so a result can cite them. A checkpoint with
       `manifested: False` is reported as unmanifested rather than assumed
       clean.

    Set `admit=False` only in tests that construct synthetic checkpoints and
    never persist them.
    """
    from skyla.prime.model import PrimeConfig, count_params, load_params

    if admit:
        registry = model_registry
        if registry is None:
            from skyla.data.guardian import repository_registry
            registry = repository_registry(Path(__file__).resolve().parents[2])
        registry.admit(path, purpose=purpose)

    try:
        cfg, params, meta = load_params(path)
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid checkpoint {path}: {exc}") from exc

    # Structural validation: every declared tensor must exist and match.
    required = {"wte", "wpe", "lnf_g", "lnf_b", "layers"}
    missing = required - set(params)
    if missing:
        raise ValueError(f"invalid checkpoint {path}: missing {sorted(missing)}")
    if len(params["wte"]) != cfg.vocab_size:
        raise ValueError(
            f"invalid checkpoint {path}: embedding rows {len(params['wte'])} "
            f"!= vocab_size {cfg.vocab_size}"
        )
    if len(params["wpe"]) != cfg.block_size:
        raise ValueError(
            f"invalid checkpoint {path}: position rows {len(params['wpe'])} "
            f"!= block_size {cfg.block_size}"
        )
    if len(params["layers"]) != cfg.n_layer:
        raise ValueError(
            f"invalid checkpoint {path}: {len(params['layers'])} layers "
            f"!= n_layer {cfg.n_layer}"
        )
    declared = meta.get("params")
    actual = count_params(cfg)
    if declared is not None and declared != actual:
        raise ValueError(
            f"invalid checkpoint {path}: metadata claims {declared} params, "
            f"config implies {actual}"
        )
    from skyla.prime.model import params_fingerprint
    recomputed = params_fingerprint(cfg, params, meta.get("seed", 1337))
    if meta.get("fingerprint") and meta["fingerprint"] != recomputed:
        raise ValueError(
            f"invalid checkpoint {path}: fingerprint mismatch "
            f"(metadata {meta['fingerprint'][:12]}, recomputed {recomputed[:12]})"
        )
    return cfg, params, meta, recomputed


def score_skyla_documents(cfg, params: dict, tokenizer, texts: list[str]
                          ) -> dict:
    """Score documents under the model, returning byte-normalised sums.

    The byte denominator is measured by encoding exactly the tokens that were
    scored, never by using the document's own byte length. Those two are equal
    only when every token in the document is scored, which is false whenever a
    trailing partial window is dropped. Using the document length would inflate
    the denominator, lower bits/byte, and look like an improvement.
    """
    from skyla.prime.model import cross_entropy, forward

    total_nll = 0.0
    total_tokens = 0
    total_bytes = 0
    per_doc = []
    for text in texts:
        ids = tokenizer.encode(text)
        doc_nll = 0.0
        doc_tokens = 0
        doc_bytes = 0
        # Each scored token's bytes must be counted exactly once. Adjacent
        # windows share one token (the target of the previous window is the
        # first input of the next), so summing bytes per window double-counts
        # the boundary token and inflates the denominator -- which lowers
        # bits/byte and flatters the model. Track covered positions instead.
        scored_positions: set[int] = set()
        # Windows are contiguous within this document only; because each call
        # covers one document, no window can span a document boundary.
        for start in range(0, len(ids) - 1, cfg.block_size):
            win = ids[start:start + cfg.block_size]
            tgt = ids[start + 1:start + cfg.block_size + 1]
            if not win or not tgt:
                break
            logits, _ = forward(cfg, params, win)
            nll, _ = cross_entropy(logits, tgt)
            doc_nll += nll * len(win)
            doc_tokens += len(win)
            scored_positions.update(
                range(start + 1, start + 1 + len(tgt)))
        doc_bytes = sum(len(tokenizer._table[ids[p]]) for p in scored_positions)
        total_nll += doc_nll
        total_tokens += doc_tokens
        total_bytes += doc_bytes
        per_doc.append({"chars": len(text), "tokens": len(ids),
                        "scored_tokens": doc_tokens, "scored_bytes": doc_bytes,
                        "nll_nats": doc_nll})
    return {"nll_nats": total_nll, "n_tokens": total_tokens,
            "n_bytes": total_bytes, "documents": per_doc}


def measure_inference_throughput(cfg, params: dict, tokens: list[int],
                                 repeats: int = 3) -> float:
    """Tokens per second for a forward pass, measured not assumed."""
    from skyla.prime.model import forward

    if not tokens:
        return 0.0
    t0 = time.perf_counter()
    for _ in range(repeats):
        forward(cfg, params, tokens)
    dt = time.perf_counter() - t0
    return (len(tokens) * repeats) / dt if dt > 0 else 0.0


# ---------------------------------------------------------------------------
# baselines via the shared protocol
# ---------------------------------------------------------------------------

BASELINE_FACTORIES = {
    "uniform": uniform_baseline,
    "unigram": unigram_baseline,
    "bigram": bigram_baseline,
    "trigram": trigram_baseline,
}


def run_baselines(dataset: Dataset, split: str, *, names: list[str] | None = None,
                  budget: Bounded | None = None) -> dict[str, dict]:
    """Fit each baseline on the train split and score the requested split."""
    names = names or list(BASELINE_FACTORIES)
    train_text = dataset.concat("train")
    texts = dataset.texts(split)
    out = {}
    for name in names:
        if budget:
            budget.check()
        factory = BASELINE_FACTORIES[name]
        t0 = time.perf_counter()
        model = factory(train_text)
        fit_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        scored = score_documents(model, texts)
        score_s = time.perf_counter() - t0
        out[name] = {
            "scored": scored,
            "fit_seconds": fit_s,
            "score_seconds": score_s,
            "describe": model.describe(),
            "n_params": _ngram_param_count(model),
        }
    return out


def _ngram_param_count(model) -> int:
    """Count stored statistics, so an n-gram has a comparable size figure."""
    if hasattr(model, "by_length"):
        return sum(len(v) for tbl in model.by_length.values() for v in tbl.values())
    if hasattr(model, "alphabet_size"):
        return model.alphabet_size
    return 0


# ---------------------------------------------------------------------------
# assembling MetricSets
# ---------------------------------------------------------------------------

def metric_set_from_scored(model_name: str, scored: dict, dataset: Dataset,
                           split: str, *, dataset_fingerprint: str,
                           vocab_size: int, **kwargs) -> MetricSet:
    return MetricSet(
        model=model_name,
        dataset=f"{split}",
        dataset_fingerprint=dataset_fingerprint,
        vocab_size=vocab_size,
        nll_nats=scored["nll_nats"],
        n_tokens=scored["n_tokens"],
        n_bytes=scored["n_bytes"],
        **kwargs,
    )


# ---------------------------------------------------------------------------
# comparisons
# ---------------------------------------------------------------------------

def compare(results: dict[str, MetricSet], reference: str) -> list[dict]:
    """Tabulate each result against a reference, with comparability checks.

    Every row states whether a direct comparison is valid. bits/byte is always
    comparable when the dataset matches; bits/token is not, across
    vocabularies, so a caller that wants that number must supply models sharing
    a tokenizer.
    """
    if reference not in results:
        raise KeyError(f"reference {reference!r} not among results")
    ref = results[reference]
    rows = []
    for name, m in results.items():
        ok, why = m.comparable_to(ref)
        rows.append({
            "model": name,
            "bits_per_byte": m.bits_per_byte,
            "bits_per_byte_delta": m.bits_per_byte - ref.bits_per_byte,
            "bits_per_byte_rel": ((m.bits_per_byte - ref.bits_per_byte)
                                  / ref.bits_per_byte),
            "bits_per_token": m.bits_per_token,
            "bits_per_token_comparable": ok,
            "perplexity": m.perplexity,
            "n_params": m.n_params,
            "vocab_size": m.vocab_size,
            "comparability_note": why,
        })
    return rows


def generalization_report(train_scored: dict, test_scored: dict) -> dict:
    """Train-versus-held-out gap from raw sums, correctly weighted."""
    tr = train_scored["nll_nats"] / max(1, train_scored["n_tokens"])
    te = test_scored["nll_nats"] / max(1, test_scored["n_tokens"])
    gap = generalization_gap(tr, te)
    return {"train_nll_per_token": tr, "heldout_nll_per_token": te, **gap}


# ---------------------------------------------------------------------------
# top-level experiment
# ---------------------------------------------------------------------------

def evaluate_skyla_on_dataset(cfg, params: dict, tokenizer, dataset: Dataset,
                              *, split: str = "test",
                              fingerprint: str = "",
                              budget: Bounded | None = None) -> dict:
    """Score the SKYLA model on one dataset split."""
    texts = dataset.texts(split)
    if budget:
        budget.check()
    t0 = time.perf_counter()
    scored = score_skyla_documents(cfg, params, tokenizer, texts)
    score_s = time.perf_counter() - t0
    return {"scored": scored, "score_seconds": score_s,
            "n_docs": len(texts), "fingerprint": fingerprint}

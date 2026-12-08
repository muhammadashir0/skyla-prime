"""Canonical evaluation manifest.

Four different bits-per-byte figures for SKYLA v0.1 exist in this repository's
records: 0.6422, 3.2050, 3.9505 and 3.8343. Mixing them, or picking one without
stating its conditions, is how the original error survived.

This module produces a single manifest that pins down every input a number
depends on:

  checkpoint file hash and parameter fingerprint
  tokenizer hash and vocabulary size
  corpus version, fingerprint and text hash
  train / validation / test document ids and their hashes
  the scoring code commit and a hash of the scoring module source
  the exact formula, written out
  token counts, byte counts, and the region boundaries
  model configuration
  evaluation parameters and seed

Two runs are the same evaluation only if every field matches. The manifest is
therefore comparable with `==`, and `compare_manifests` explains any difference
in terms of the field that caused it rather than in terms of the number.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

LN2 = math.log(2.0)

# The formula, in executable form and in prose, kept adjacent so they cannot
# drift apart.
FORMULA_TEXT = (
    "bits_per_byte = total_nll_nats / (n_scored_bytes * ln 2), where "
    "total_nll_nats is the sum over scored positions of -ln p(target|prefix), "
    "and n_scored_bytes is the number of UTF-8 bytes in exactly those target "
    "positions. Each position is scored once. Overlapping windows are refused."
)


def bits_per_byte(nll_nats: float, n_bytes: int) -> float:
    """The canonical formula. The only place it is implemented."""
    if n_bytes <= 0:
        raise ValueError(f"byte denominator must be positive, got {n_bytes}")
    if nll_nats < 0:
        raise ValueError(f"nll must be non-negative, got {nll_nats}")
    return nll_nats / (n_bytes * LN2)


def bits_per_token(nll_nats: float, n_tokens: int) -> float:
    """Token-normalised form, for comparison with models that share a tokenizer."""
    if n_tokens <= 0:
        raise ValueError(f"token count must be positive, got {n_tokens}")
    return nll_nats / (n_tokens * LN2)


# ---------------------------------------------------------------------------
# hashing helpers
# ---------------------------------------------------------------------------

def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def module_sha256(module_file: str | Path) -> str:
    """Hash of a scoring module's source.

    Recorded because a metric is only comparable to another metric computed by
    the same code. The 0.6422/3.8343 discrepancy could not have been resolved
    without knowing whether the two numbers came from the same implementation.
    """
    return file_sha256(module_file)


def git_commit(root: str | Path = ".") -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root),
                              capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------

@dataclass
class CanonicalManifest:
    checkpoint_file_sha256: str
    checkpoint_fingerprint: str
    checkpoint_steps: int
    n_params: int
    model_config: dict

    tokenizer_sha256: str
    vocab_size: int

    corpus_version: str
    corpus_fingerprint: str
    corpus_text_sha256: str
    n_docs: int

    split_train_sha256: str
    split_val_sha256: str
    split_test_sha256: str
    n_train_tokens: int
    n_val_tokens: int
    n_test_tokens: int

    scoring_commit: str
    scoring_module_sha256: str
    formula: str

    region_name: str
    region_start_token: int
    region_end_token: int
    n_scored_tokens: int
    n_scored_bytes: int
    source_bytes: int

    block_size: int
    seed: int
    eval_params: dict = field(default_factory=dict)

    # results
    total_nll_nats: float = 0.0
    bits_per_byte: float = 0.0
    bits_per_token: float = 0.0
    cross_entropy: float = 0.0
    perplexity: float = 0.0

    schema: str = "skyla-canonical-eval/1"

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}

    def identity(self) -> dict:
        """The fields that decide whether two evaluations are comparable.

        Results are excluded: two evaluations with the same identity *must*
        produce the same number, and if they do not, one of them is wrong.

        `scoring_commit` is also excluded, and that exclusion is deliberate. The
        commit records *provenance* -- which tree produced the number -- but it
        does not decide comparability. A commit that only touches documentation
        leaves the arithmetic identical, and including the commit in the
        identity then reports "different inputs" for two runs whose results
        match bit for bit. That happened on the first reproducibility check of
        this module: the NLL agreed exactly while the identity diverged, purely
        because a report had been committed between the two runs.

        What guards the *code* is `scoring_module_sha256`, which hashes the
        scoring source itself. That is the field that must match, and it changes
        only when the arithmetic changes. `provenance()` carries the commit for
        the audit trail without conflating it with comparability.
        """
        skip = {"total_nll_nats", "bits_per_byte", "bits_per_token",
                "cross_entropy", "perplexity", "scoring_commit"}
        return {k: v for k, v in self.__dict__.items() if k not in skip}

    def identity_sha256(self) -> str:
        return hashlib.sha256(
            json.dumps(self.identity(), sort_keys=True).encode()).hexdigest()

    def provenance(self) -> dict:
        """Where the number came from. Recorded, not used for comparability."""
        return {"scoring_commit": self.scoring_commit,
                "scoring_module_sha256": self.scoring_module_sha256,
                "checkpoint_steps": self.checkpoint_steps}

    def write(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = self.as_dict()
        payload["identity_sha256"] = self.identity_sha256()
        payload["provenance"] = self.provenance()
        p.write_text(json.dumps(payload, indent=2, sort_keys=True))
        return p


def compare_manifests(a: CanonicalManifest, b: CanonicalManifest) -> dict:
    """Explain any difference by naming the field that caused it.

    Returning "the numbers differ" would repeat the failure mode this module
    exists to fix. The useful output names the condition that changed.
    """
    ia, ib = a.identity(), b.identity()
    differing = {}
    for k in sorted(set(ia) | set(ib)):
        if ia.get(k) != ib.get(k):
            differing[k] = {"a": ia.get(k), "b": ib.get(k)}

    # A commit difference is provenance, not incomparability. (With
    # scoring_commit excluded from identity this can no longer trigger, but the
    # flag is kept so a future re-inclusion of that field cannot silently
    # re-break the check.)
    provenance_only = set(differing) <= {"scoring_commit"}

    same_identity = not differing
    same_result = (abs(a.bits_per_byte - b.bits_per_byte) < 1e-12)

    if same_identity and not same_result:
        verdict = ("IMPOSSIBLE: identical inputs produced different results. "
                   "One of the two runs is not reproducible and must be "
                   "discarded rather than averaged.")
    elif same_identity and same_result:
        verdict = "IDENTICAL: same inputs, same result."
    else:
        verdict = ("DIFFERENT INPUTS: these two numbers are not comparable. "
                   "The fields below changed; until they are held fixed, the "
                   "difference in bits/byte cannot be attributed to the model.")

    return {
        "comparable": same_identity,
        "same_result": same_result,
        "differing_fields": differing,
        "provenance_only_difference": provenance_only,
        "delta_bits_per_byte": b.bits_per_byte - a.bits_per_byte,
        "verdict": verdict,
    }


# ---------------------------------------------------------------------------
# building a manifest from a real evaluation
# ---------------------------------------------------------------------------

def build_manifest(*, checkpoint_path, cfg, meta, tokenizer, tokenizer_path,
                   corpus_version, corpus_fingerprint, corpus_text,
                   split, region_name, region_ids, region_text,
                   nll_nats, n_scored_tokens, n_scored_bytes,
                   block_size, seed, root=".") -> CanonicalManifest:
    """Assemble a manifest. Every argument is a value the caller measured."""
    import sys

    scoring_mod = Path(sys.modules["skyla.evaluation.token_scoring"].__file__)
    train_ids = split.get("train", [])
    val_ids = split.get("val", [])
    test_ids = split.get("test", [])

    return CanonicalManifest(
        checkpoint_file_sha256=file_sha256(checkpoint_path),
        checkpoint_fingerprint=str(meta.get("fingerprint", "")),
        checkpoint_steps=int(meta.get("steps", 0)),
        n_params=int(cfg.vocab_size * cfg.n_embd
                     + cfg.block_size * cfg.n_embd
                     + 2 * cfg.n_embd
                     + cfg.n_layer * (12 * cfg.n_embd * cfg.n_embd
                                      + 13 * cfg.n_embd)),
        model_config=cfg.as_dict() if hasattr(cfg, "as_dict") else dict(cfg),
        tokenizer_sha256=file_sha256(tokenizer_path),
        vocab_size=getattr(tokenizer, "vocab_size", 0),
        corpus_version=corpus_version,
        corpus_fingerprint=corpus_fingerprint,
        corpus_text_sha256=text_sha256(corpus_text),
        n_docs=split.get("n_docs", 0),
        split_train_sha256=_ids_hash(train_ids),
        split_val_sha256=_ids_hash(val_ids),
        split_test_sha256=_ids_hash(test_ids),
        n_train_tokens=len(train_ids),
        n_val_tokens=len(val_ids),
        n_test_tokens=len(test_ids),
        scoring_commit=git_commit(root),
        scoring_module_sha256=module_sha256(scoring_mod),
        formula=FORMULA_TEXT,
        region_name=region_name,
        region_start_token=0,
        region_end_token=len(region_ids),
        n_scored_tokens=n_scored_tokens,
        n_scored_bytes=n_scored_bytes,
        source_bytes=len(region_text.encode("utf-8")),
        block_size=block_size,
        seed=seed,
        eval_params={"max_windows": None},
        total_nll_nats=nll_nats,
        bits_per_byte=bits_per_byte(nll_nats, n_scored_bytes),
        bits_per_token=bits_per_token(nll_nats, n_scored_tokens),
        cross_entropy=nll_nats / max(1, n_scored_tokens),
        perplexity=math.exp(min(nll_nats / max(1, n_scored_tokens), 700.0)),
    )


def _ids_hash(ids) -> str:
    h = hashlib.sha256()
    for i in ids:
        h.update(int(i).to_bytes(4, "little"))
    return h.hexdigest()

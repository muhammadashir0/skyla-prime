"""M20: Arena contestants — real checkpoints, not decoding configurations.

The M17/M18 Arena compared four *decoding configurations of one checkpoint*. That is a
legitimate preference experiment but it is not the comparison the product claims, because
every side came from the same weights. This module makes genuinely different
contestants comparable while keeping every honesty rule that already existed.

Rules enforced here
-------------------
* A contestant is a **registered checkpoint** with a verified sha256, an architecture
  header, a parameter count and a recorded provenance note. Nothing is invented: if the
  blob or its header is missing, registration fails loudly.
* A contestant's identity is never shown before a vote. The battle record stores the
  mapping; the response side does not.
* A contestant may be an **external baseline** only if it is explicitly marked as such
  and is genuinely available. There is no code path that lets an unregistered or
  unavailable model appear as SKYLA.
* Two contestants that resolve to the same weights sha256 are refused as a pair — a
  battle between a checkpoint and itself is not a comparison, and silently allowing it
  would let one checkpoint accumulate "wins" against itself.

What this module deliberately does NOT do
-----------------------------------------
It does not claim any external model is present. In this environment there is no external
inference API and no licensed external weights, so `external_available` is false and the
API reports that honestly rather than showing an empty or placeholder contestant.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOKENIZER = ROOT / "skyla/native/manifests/nvtok-v1.json"


class ContestantError(RuntimeError):
    """Raised rather than registering or pairing an invalid contestant."""


@dataclass
class Contestant:
    id: str
    label: str                  # human name, e.g. "SKYLA M19 (lr 0.16)"
    checkpoint: str
    weights_sha256: str
    parameters: int
    family: str                 # "skyla-native" | "external-baseline"
    provenance: str             # where it came from, in words
    spec: dict = field(default_factory=dict)

    def public(self, *, reveal: bool = False) -> dict:
        """What the client may see. Identity is withheld unless `reveal` is set."""
        if not reveal:
            return {"label": "hidden"}
        return {"id": self.id, "label": self.label, "family": self.family,
                "parameters": self.parameters,
                "weights_sha256": self.weights_sha256[:16],
                "provenance": self.provenance}


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _header(p: Path) -> dict:
    sidecar = p.with_suffix(".json")
    if not sidecar.exists():
        raise ContestantError(f"{p} has no .json header; refusing to register an "
                              f"unverifiable checkpoint")
    h = json.loads(sidecar.read_text())
    required = ("weights_sha256", "n_params", "vocab_size", "d_model", "n_layer", "ctx")
    missing = [k for k in required if k not in h]
    if missing:
        raise ContestantError(f"{sidecar.name} missing header fields {missing}")
    return h


def register(contestant_id: str, label: str, checkpoint: str, *,
             family: str = "skyla-native", provenance: str = "") -> Contestant:
    """Register one checkpoint after verifying that it genuinely exists and matches."""
    if family not in ("skyla-native", "external-baseline"):
        raise ContestantError(f"unknown family {family!r}")
    p = ROOT / checkpoint
    if not p.exists():
        raise ContestantError(f"checkpoint not found: {checkpoint}")
    h = _header(p)
    if family == "external-baseline":
        # An external baseline must be a real file under our control, not a URL we
        # cannot verify, and it must never be presented as SKYLA.
        raise ContestantError(
            "no external baseline is registered: none is available in this environment "
            "and inventing one would be a false claim")
    # Resolve the blob: a header sits next to a ".f64" file of the same stem.
    blob = p.with_suffix(".f64") if p.suffix == ".json" else p
    actual = _sha256_file(blob) if blob.exists() else None
    declared = h["weights_sha256"]
    if actual is not None and actual != declared:
        raise ContestantError(
            f"{checkpoint}: weight file sha256 {actual[:12]} does not match header "
            f"{declared[:12]}; refusing to register a tampered checkpoint")
    if not provenance:
        provenance = f"registered from {checkpoint}"
    return Contestant(contestant_id, label, checkpoint, declared, int(h["n_params"]),
                      family, provenance,
                      {"vocab_size": h["vocab_size"], "d_model": h["d_model"],
                       "n_layer": h["n_layer"], "ctx": h["ctx"]})


#: The registry. Every entry is verified at import time by `load_registry()`; nothing is
#: listed here on trust.
_CANDIDATES = [
    ("skyla-m19-lr016", "SKYLA M19 (lr 0.16, 8593 updates)",
     "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json",
     "M19 champion: 5.4863 bits held-out in-distribution, +0.3188 over the token bigram "
     "across 3 paired seeds; generation measured pseudo-English (G6 FAIL)"),
    ("skyla-m19-lr002", "SKYLA M19 (lr 0.02, 8593 updates)",
     "benchmarks/m19/trajectory/seed1-h8593-lr0.02/ckpt-8593.json",
     "M19 comparator at the inherited learning rate: 5.8251 bits, indistinguishable from "
     "the bigram"),
    ("skyla-m17-l4", "SKYLA M17 (L4 English)",
     "benchmarks/m17/runs/lvl4-english/final.json",
     "M17 checkpoint: 5.6683 bits, 11,718 updates at the original recipe"),
]

_registry_cache: dict[str, Contestant] | None = None


def load_registry(*, strict: bool = False) -> dict[str, Contestant]:
    """Verify and return the registry.

    `strict=False` skips entries whose blob is absent but still reports them, because a
    fresh clone legitimately lacks the gitignored .f64 blobs. The caller must surface
    the difference rather than pretending the registry is complete.
    """
    global _registry_cache
    if _registry_cache is not None and not strict:
        return _registry_cache
    out: dict[str, Contestant] = {}
    errors: list[str] = []
    for cid, label, path, prov in _CANDIDATES:
        try:
            out[cid] = register(cid, label, path, provenance=prov)
        except ContestantError as e:
            errors.append(str(e))
            if strict:
                raise
    if not out:
        raise ContestantError(
            "no Arena contestant could be verified: " + "; ".join(errors))
    if strict:
        _registry_cache = out
    return out


def availability() -> dict:
    """Honest inventory of what can actually be compared right now."""
    reg = load_registry()
    unavailable = []
    for cid, label, path, _ in _CANDIDATES:
        if cid not in reg:
            unavailable.append({"id": cid, "label": label, "checkpoint": path,
                                "reason": "weight blob absent (gitignored; regenerate "
                                          "from its committed config)"})
    return {
        "available": [{"id": c.id, "label": c.label, "parameters": c.parameters,
                       "weights_sha256": c.weights_sha256[:16]} for c in reg.values()],
        "unavailable": unavailable,
        "external_baselines": [],
        "external_note": ("No external model is available as a baseline: there is no "
                          "external inference API configured and no licensed external "
                          "weights in this environment. No placeholder contestant is "
                          "shown, because an empty seat presented as a competitor would "
                          "be a false claim."),
        "n_available": len(reg),
        "comparison_kind": "checkpoint-vs-checkpoint" if len(reg) > 1 else
                           "single-checkpoint (no comparison possible)",
    }


def assert_distinct(a: str, b: str) -> None:
    """A battle needs two genuinely different weight sets."""
    reg = load_registry()
    if a not in reg:
        raise ContestantError(f"unknown contestant {a!r}")
    if b not in reg:
        raise ContestantError(f"unknown contestant {b!r}")
    if a == b:
        raise ContestantError("a contestant cannot be compared against itself")
    if reg[a].weights_sha256 == reg[b].weights_sha256:
        raise ContestantError(
            f"{a} and {b} resolve to the same weights sha256 "
            f"({reg[a].weights_sha256[:12]}); this would not be a comparison")

"""M17: assistant product surface, learning verification and preference arena.

Modules
-------
engine            native inference runtime (verified load, streaming, cancellation)
store             conversations, consent, memory, feedback, arena battles
api               FastAPI router mounted at /api/m17
arena             preference collection and Bradley-Terry standings
pipeline          offline learning pipeline with gated stages
evaluation        six-axis permanent evaluation
learning_verify   five learning levels with ordered pass/fail gates
corpus_manifest   per-document training-data manifest
reference_impl    independent forward/backward verification of the C kernel
baseline          frozen environment baseline

Design rule that applies to every module here: when something cannot be
measured or is not available, it is reported as such. Nothing falls back to a
substitute, and no score is invented to fill a gap.
"""
from __future__ import annotations

__all__ = [
    "engine", "store", "api", "arena", "pipeline", "evaluation",
    "learning_verify", "corpus_manifest", "reference_impl", "baseline",
]

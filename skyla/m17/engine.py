"""Native SKYLA inference runtime for the M17 product surface.

This is the only path by which the chat UI produces text. There is no fallback
and no external provider: if the checkpoint is missing, corrupt, or the wrong
architecture, generation raises :class:`ModelUnavailable` and the interface says
so. The M17 contract forbids silently substituting anything else, so the failure
has to be a visible one.

What this module adds over ``skyla/native/generate.py``
-----------------------------------------------------
* **Fingerprint verification.** A checkpoint is loaded only if the SHA-256 of its
  weight blob matches the hash in its header. A truncated file that still parses
  is the exact failure mode that destroyed twelve M16 checkpoints; a load that
  reports "ok" without checking bytes would reproduce it.
* **Token-by-token iteration** (``stream``), so the HTTP layer can emit real
  partial output rather than a prewritten string.
* **Cancellation** through a token the caller can set, checked between tokens.
* **Serialised execution.** The kernel handle is not thread-safe (it owns
  scratch buffers), so calls are serialised behind a lock; concurrency at the
  HTTP layer therefore queues rather than corrupts.
* **Context management with an explicit, reported policy**: the window is
  truncated from the left and the number of dropped tokens is reported, instead
  of silently pretending the whole conversation fit.
* **Telemetry** per request: prompt tokens, generated tokens, dropped tokens,
  tokens/second, stop reason, and whether the output was mechanically clean.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from skyla.native.kernel import KernelUnavailable, NativeKernel
from skyla.native.train_kernel import init_kernel_weights, load_weights
from skyla.native.tokenizer import NativeTokenizer

#: Special ids in nvtok-v1 that must never be emitted as text.
SPECIAL_IDS = (256, 257, 258)


class ModelUnavailable(RuntimeError):
    """Raised when no usable native checkpoint exists. Never caught to fall back."""


@dataclass
class GenerationConfig:
    max_new_tokens: int = 120
    temperature: float = 0.8
    top_k: int | None = 40
    seed: int = 0
    stop_at_eos: bool = True
    repeat_penalty: float = 1.0

    def validate(self) -> None:
        if self.temperature < 0:
            raise ValueError("temperature must be >= 0")
        if self.max_new_tokens < 1:
            raise ValueError("max_new_tokens must be >= 1")
        if self.top_k is not None and self.top_k < 1:
            raise ValueError("top_k must be >= 1 or None")
        if not (0.5 <= self.repeat_penalty <= 4.0):
            raise ValueError("repeat_penalty must be within [0.5, 4.0]")


@dataclass
class GenerationRecord:
    """Per-request telemetry. Reported to the UI so limits are visible."""
    prompt_tokens: int = 0
    generated_tokens: int = 0
    dropped_context_tokens: int = 0
    duration_s: float = 0.0
    stop_reason: str = "unknown"
    distinct_2: float = 0.0
    replacement_chars: int = 0
    max_ngram_repeat: int = 0

    @property
    def tokens_per_second(self) -> float:
        return self.generated_tokens / self.duration_s if self.duration_s else 0.0

    def as_dict(self) -> dict:
        d = dict(self.__dict__)
        d["tokens_per_second"] = round(self.tokens_per_second, 2)
        return d


@dataclass
class CancellationToken:
    _flag: threading.Event = field(default_factory=threading.Event)

    def cancel(self) -> None:
        self._flag.set()

    @property
    def cancelled(self) -> bool:
        return self._flag.is_set()


def verify_checkpoint(header_path: Path) -> dict:
    """Verify a checkpoint's weight blob against the hash in its header.

    Raises ModelUnavailable on any mismatch. This is the guard for the failure
    mode that cost twelve M16 checkpoints: a header that looks valid sitting next
    to a blob that is not the one it describes.
    """
    header_path = Path(header_path)
    if not header_path.exists():
        raise ModelUnavailable(f"checkpoint header not found: {header_path}")
    try:
        header = json.loads(header_path.read_text())
    except json.JSONDecodeError as exc:
        raise ModelUnavailable(f"checkpoint header is not valid JSON: {exc}") from exc

    blob = header_path.with_suffix(".f64")
    if not blob.exists():
        raise ModelUnavailable(f"weight blob missing for {header_path.name}")
    digest = hashlib.sha256(blob.read_bytes()).hexdigest()
    recorded = header.get("weights_sha256") or header.get("sha256")
    if not recorded:
        raise ModelUnavailable("checkpoint header carries no weight hash; refusing "
                               "to load an unverifiable checkpoint")
    if digest != recorded:
        raise ModelUnavailable(
            f"weight blob hash mismatch for {header_path.name}: "
            f"file {digest[:16]} != header {recorded[:16]}")
    size = blob.stat().st_size
    expect = 8 * int(header.get("n_params", 0))
    if expect and size != expect:
        raise ModelUnavailable(
            f"weight blob size {size} != 8 x n_params ({expect})")
    return {"header": header, "blob": str(blob), "sha256": digest, "bytes": size}


class NativeEngine:
    """Single-process inference engine over one verified checkpoint."""

    def __init__(self, checkpoint: Path | str, tokenizer: Path | str):
        self.checkpoint = Path(checkpoint)
        self.tokenizer_path = Path(tokenizer)
        self._lock = threading.Lock()
        self._model: NativeKernel | None = None
        self._tok: NativeTokenizer | None = None
        self._verify: dict | None = None
        self._loaded_at: float | None = None

    # ------------------------------------------------------------------ loading
    def load(self) -> dict:
        """Load and verify. Idempotent; safe to call before each request."""
        with self._lock:
            if self._model is not None:
                return self.status()
            self._verify = verify_checkpoint(self.checkpoint)
            header = self._verify["header"]
            try:
                self._model = load_weights(self.checkpoint)
            except KernelUnavailable as exc:
                raise ModelUnavailable(str(exc)) from exc
            for key, attr in (("vocab_size", "V"), ("d_model", "d"),
                              ("n_layer", "L"), ("ctx", "T")):
                if key in header and getattr(self._model, attr) != header[key]:
                    raise ModelUnavailable(
                        f"checkpoint {key}={header[key]} but kernel built "
                        f"{getattr(self._model, attr)}; refusing to reinterpret "
                        f"weights against a different architecture")
            self._tok = NativeTokenizer.load(self.tokenizer_path)
            if self._tok.vocab_size != self._model.V:
                raise ModelUnavailable(
                    f"tokenizer vocab {self._tok.vocab_size} != model vocab "
                    f"{self._model.V}")
            self._loaded_at = time.time()
            return self.status()

    def status(self) -> dict:
        if self._model is None:
            return {"loaded": False, "checkpoint": str(self.checkpoint)}
        h = (self._verify or {}).get("header", {})
        return {
            "loaded": True,
            "checkpoint": str(self.checkpoint),
            "weights_sha256": (self._verify or {}).get("sha256"),
            "vocab_size": self._model.V,
            "d_model": self._model.d,
            "n_layer": self._model.L,
            "ctx": self._model.T,
            "parameters": self._model.n_params,
            "tokenizer": "nvtok-v1",
            "run": {k: h.get(k) for k in
                    ("run", "seed", "tokens", "epochs", "final_val_loss")
                    if k in h},
            "loaded_at": self._loaded_at,
            "verification": "sha256-verified",
            "limitations": (
                "SKYLA native model. Trained from random initialisation on a "
                "small English corpus on CPU. Expect locally plausible word "
                "sequences, not reliable facts or reasoning."
            ),
        }

    @property
    def ready(self) -> bool:
        return self._model is not None

    def _require(self) -> tuple[NativeKernel, NativeTokenizer]:
        if self._model is None:
            raise ModelUnavailable("native model is not loaded")
        return self._model, self._tok  # type: ignore[return-value]

    # -------------------------------------------------------------- generation
    def _logits(self, m: NativeKernel, ids: list[int]) -> list[float]:
        return m.forward(ids, want_logits=True)[-1]

    def _pick(self, logits: list[float], cfg: GenerationConfig,
              rng: random.Random, recent: list[int]) -> int:
        z = list(logits)
        if cfg.repeat_penalty != 1.0 and recent:
            for tid in set(recent[-32:]):
                if z[tid] < 0:
                    z[tid] *= cfg.repeat_penalty
                else:
                    z[tid] /= cfg.repeat_penalty
        if cfg.temperature == 0:
            return max(range(len(z)), key=lambda i: z[i])
        cand = list(range(len(z)))
        if cfg.top_k is not None:
            cand.sort(key=lambda i: z[i], reverse=True)
            cand = cand[:cfg.top_k]
        mx = max(z[i] for i in cand)
        w = [math.exp((z[i] - mx) / cfg.temperature) for i in cand]
        total = sum(w)
        r = rng.random() * total
        acc = 0.0
        for i, wi in zip(cand, w):
            acc += wi
            if r <= acc:
                return i
        return cand[-1]

    def stream(self, prompt: str, cfg: GenerationConfig | None = None,
               cancel: CancellationToken | None = None):
        """Yield ``(delta_text, record)`` per token; record is final on the last.

        The caller can stop iterating at any point without corrupting the engine:
        the lock is released when the generator is closed.
        """
        cfg = cfg or GenerationConfig()
        cfg.validate()
        m, tok = self._require()
        with self._lock:
            rec = GenerationRecord()
            t0 = time.time()
            ids = tok.encode(prompt)
            rec.prompt_tokens = len(ids)
            if len(ids) > m.T:
                rec.dropped_context_tokens = len(ids) - m.T
                ids = ids[-m.T:]
            rng = random.Random(cfg.seed)
            emitted: list[int] = []
            stop = "max_tokens"
            for _ in range(cfg.max_new_tokens):
                if cancel is not None and cancel.cancelled:
                    stop = "cancelled"
                    break
                logits = self._logits(m, ids)
                nxt = self._pick(logits, cfg, rng, ids[-48:])
                if nxt in SPECIAL_IDS:
                    stop = "special_token"
                    break
                if cfg.stop_at_eos and nxt == 257:
                    stop = "eos"
                    break
                ids.append(nxt)
                emitted.append(nxt)
                rec.generated_tokens += 1
                delta = tok.decode([nxt])
                rec.duration_s = time.time() - t0
                yield delta, rec
            rec.duration_s = time.time() - t0
            rec.stop_reason = stop
            rec.distinct_2 = _distinct_n(emitted, 2)
            text = tok.decode(emitted)
            rec.replacement_chars = text.count("\ufffd")
            rec.max_ngram_repeat = _max_ngram_repeat(emitted)
            yield "", rec

    def generate(self, prompt: str, cfg: GenerationConfig | None = None,
                 cancel: CancellationToken | None = None) -> tuple[str, GenerationRecord]:
        """Non-streaming convenience wrapper; returns the full text and record."""
        parts: list[str] = []
        rec = GenerationRecord()
        for delta, record in self.stream(prompt, cfg, cancel):
            if delta:
                parts.append(delta)
            rec = record
        return "".join(parts), rec


def _distinct_n(ids: list[int], n: int) -> float:
    if len(ids) < n:
        return 0.0
    grams = [tuple(ids[i:i + n]) for i in range(len(ids) - n + 1)]
    return len(set(grams)) / len(grams)


def _max_ngram_repeat(ids: list[int], n: int = 4) -> int:
    if len(ids) < n:
        return 0
    seen: dict[tuple, int] = {}
    for i in range(len(ids) - n + 1):
        g = tuple(ids[i:i + n])
        seen[g] = seen.get(g, 0) + 1
    return max(seen.values())


#: Process-wide engine, constructed lazily so importing the API never requires a
#: checkpoint to exist. The path can be overridden by SKYLA_M17_CHECKPOINT.
_ENGINE: NativeEngine | None = None
_ENGINE_LOCK = threading.Lock()


def get_engine(checkpoint: str | None = None,
               tokenizer: str | None = None) -> NativeEngine:
    global _ENGINE
    import os
    ck = checkpoint or os.environ.get(
        "SKYLA_M17_CHECKPOINT", "benchmarks/m17/runs/lvl4-english/final.json")
    tk = tokenizer or os.environ.get(
        "SKYLA_M17_TOKENIZER", "skyla/native/manifests/nvtok-v1.json")
    with _ENGINE_LOCK:
        if _ENGINE is None or str(_ENGINE.checkpoint) != str(ck):
            _ENGINE = NativeEngine(ck, tk)
        return _ENGINE

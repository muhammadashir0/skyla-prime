"""Independent reference implementation of the native kernel's forward pass.

Purpose: independent verification (M17 §4). The M16 round concluded that the
generation failure is not explained by capacity (M15) and not explained by
representation (M16). Before spending compute on a longer training run, the
forward arithmetic must be shown to be what the architecture says it is. This
module recomputes it in pure Python from the documented architecture and
compares against the C kernel through the ctypes binding, number by number.

This is deliberately *not* a wrapper around the kernel. If it called into the
same code, agreement would be trivially true and would prove nothing.

Architecture as implemented in ``skyla/native/kernels/skyla_native.c``
-----------------------------------------------------------------------
token embedding + learned positional embedding
per layer:  x += Wout(attn(LayerNorm(x)))          (pre-norm, single head)
            x += W2(relu(W1(LayerNorm(x))))        (hidden width 4d, ReLU)
then:       logits = Whead(LayerNorm(x))

Note the differences from a Llama-style block that a reader might assume: the
normaliser is LayerNorm with a bias (eps 1e-5), the MLP activation is ReLU, the
MLP has biases, and the projection is fused ``Wqkv``. Each of those is a place a
reference implementation goes wrong if written from assumption instead of from
the code, and a wrong reference produces a false "the kernel is broken" claim.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from skyla.native.kernel import NativeKernel, param_spec

LN_EPS = 1e-5


# ------------------------------------------------------------------ primitives
def _matvec(W: list[float], b: list[float] | None, x: list[float],
            rows: int, cols: int) -> list[float]:
    """Row-major W of shape (rows, cols); matches C ``matvec`` indexing."""
    out = []
    for o in range(rows):
        base = o * cols
        s = 0.0
        for i in range(cols):
            s += W[base + i] * x[i]
        out.append(s + b[o] if b else s)
    return out


def _layer_norm(x: list[float], g: list[float], b: list[float]) -> tuple[list[float], list[float], float]:
    n = len(x)
    mean = sum(x) / n
    var = sum((v - mean) ** 2 for v in x) / n
    invs = 1.0 / math.sqrt(var + LN_EPS)
    xhat = [(v - mean) * invs for v in x]
    return [xhat[i] * g[i] + b[i] for i in range(n)], xhat, invs


def _softmax(z: list[float]) -> list[float]:
    mx = max(z)
    ex = [math.exp(v - mx) for v in z]
    s = sum(ex)
    return [v / s for v in ex]


# ------------------------------------------------------------------- parameter
def param_dict(k: NativeKernel) -> dict[str, list[float]]:
    """Slice the flat parameter vector using the kernel's own declared layout.

    Using ``param_spec`` rather than re-deriving offsets means this module never
    guesses at a tensor's location; the layout itself is already covered by the
    existing ``verify_layout`` test against the C offsets. What is independent
    here is the *arithmetic*, which is what the M16 round left unverified.
    """
    flat = list(k.params)
    out: dict[str, list[float]] = {}
    for name, off, shape in param_spec(k.V, k.d, k.L, k.T):
        n = 1
        for s in shape:
            n *= s
        out[name] = flat[off:off + n]
    return out


# ---------------------------------------------------------------- forward pass
def reference_logits(k: NativeKernel, tokens: list[int]) -> list[list[float]]:
    P = param_dict(k)
    V, d, L, T = k.V, k.d, k.L, k.T
    if len(tokens) > T:
        raise ValueError(f"sequence length {len(tokens)} exceeds context {T}")
    inv_sqrt_d = 1.0 / math.sqrt(d)

    tok_emb, pos_emb = P["tok_emb"], P["pos_emb"]
    x = [[tok_emb[tokens[t] * d + i] + pos_emb[t * d + i] for i in range(d)]
         for t in range(len(tokens))]

    for l in range(L):
        pre = f"l{l}."
        Wqkv, bqkv = P[pre + "Wqkv"], P[pre + "bqkv"]
        Wout, bout = P[pre + "Wout"], P[pre + "bout"]
        W1, b1 = P[pre + "W1"], P[pre + "b1"]
        W2, b2 = P[pre + "W2"], P[pre + "b2"]

        # ---- attention branch (pre-norm)
        h = [_layer_norm(x[t], P[pre + "ln1_g"], P[pre + "ln1_b"])[0]
             for t in range(len(x))]
        qkv = [_matvec(Wqkv, bqkv, h[t], 3 * d, d) for t in range(len(x))]
        q = [v[:d] for v in qkv]
        kk = [v[d:2 * d] for v in qkv]
        vv = [v[2 * d:] for v in qkv]

        attn = []
        for t in range(len(x)):
            scores = [sum(q[t][i] * kk[s][i] for i in range(d)) * inv_sqrt_d
                      for s in range(t + 1)]
            a = _softmax(scores)
            ctx = [sum(a[s] * vv[s][i] for s in range(t + 1)) for i in range(d)]
            attn.append(_matvec(Wout, bout, ctx, d, d))
        x = [[x[t][i] + attn[t][i] for i in range(d)] for t in range(len(x))]

        # ---- MLP branch (pre-norm, ReLU, width 4d)
        h2 = [_layer_norm(x[t], P[pre + "ln2_g"], P[pre + "ln2_b"])[0]
              for t in range(len(x))]
        new = []
        for t in range(len(x)):
            f1 = _matvec(W1, b1, h2[t], 4 * d, d)
            act = [v if v > 0.0 else 0.0 for v in f1]
            out = _matvec(W2, b2, act, d, 4 * d)
            new.append([x[t][i] + out[i] for i in range(d)])
        x = new

    hf = [_layer_norm(x[t], P["lnf_g"], P["lnf_b"])[0] for t in range(len(x))]
    return [_matvec(P["Whead"], P["bhead"], hf[t], V, d) for t in range(len(x))]


def reference_loss(k: NativeKernel, tokens: list[int], targets: list[int]) -> float:
    """Mean cross-entropy, same convention as ``nlp_forward`` with targets."""
    logits = reference_logits(k, tokens)
    total = 0.0
    for t, tgt in enumerate(targets):
        p = _softmax(logits[t])
        total += -math.log(max(p[tgt], 1e-12))
    return total / len(targets)


# ------------------------------------------------------------------ comparison
@dataclass
class CompareResult:
    max_abs_diff: float
    mean_abs_diff: float
    worst_position: int
    worst_token: int
    n_compared: int
    tolerance: float
    passed: bool

    def as_dict(self) -> dict:
        return dict(self.__dict__)

    def summary(self) -> str:
        return (f"max|diff|={self.max_abs_diff:.3e} "
                f"mean|diff|={self.mean_abs_diff:.3e} "
                f"at (pos {self.worst_position}, tok {self.worst_token}) "
                f"over {self.n_compared} logits "
                f"-> {'PASS' if self.passed else 'FAIL'}")


def compare_forward(k: NativeKernel, tokens: list[int],
                    tolerance: float = 1e-9) -> CompareResult:
    """Compare kernel logits to the reference on identical weights and inputs."""
    kern = k.forward(tokens, want_logits=True)
    ref = reference_logits(k, tokens)
    worst, total, count, wp, wt = 0.0, 0.0, 0, 0, 0
    for p in range(len(ref)):
        for j in range(len(ref[p])):
            dv = abs(kern[p][j] - ref[p][j])
            total += dv
            count += 1
            if dv > worst:
                worst, wp, wt = dv, p, j
    return CompareResult(worst, total / max(1, count), wp, wt, count,
                         tolerance, worst <= tolerance)


def compare_loss(k: NativeKernel, tokens: list[int], targets: list[int],
                 tolerance: float = 1e-9) -> tuple[float, float, bool]:
    kern = k.forward(tokens, targets=targets, want_logits=False)
    ref = reference_loss(k, tokens, targets)
    return kern, ref, abs(kern - ref) <= tolerance


# ------------------------------------------------------- gradient verification
def numeric_gradient_check(k: NativeKernel, tokens: list[int],
                           targets: list[int], param_name: str,
                           n_indices: int = 4, eps: float = 1e-6,
                           seed: int = 0) -> dict:
    """Finite-difference check of the C kernel's analytic gradient.

    The reference forward pass has already been shown to match the C forward, so
    a central difference on *the kernel's own* loss isolates the backward pass.
    If the analytic gradient disagrees here, the defect is in ``nlp_backward``
    and every training run to date was following a wrong direction -- which
    would be the single most consequential possible finding and must be checked
    before any capacity conclusion.

    Only a handful of entries are probed: each probe costs two forward passes
    over the full sequence, and a systematic sign/scale error shows up in every
    entry, so four well-spread indices are enough to detect it.
    """
    import random
    rng = random.Random(seed)
    off, shape = k.block(param_name)
    n = 1
    for s in shape:
        n *= s
    idxs = sorted({rng.randrange(n) for _ in range(n_indices)})

    # analytic gradient at the current weights
    k.zero_grad()
    k.forward(tokens, targets=targets, want_logits=False)
    k.backward(tokens, targets, scale=1.0)
    flat_grad = k.grad_block(param_name)
    analytic = [flat_grad[i] for i in idxs]

    numeric = []
    base = [k.params[off + i] for i in idxs]
    for i in idxs:
        p0 = k.params[off + i]
        k.params[off + i] = p0 + eps
        lp = k.forward(tokens, targets=targets, want_logits=False)
        k.params[off + i] = p0 - eps
        lm = k.forward(tokens, targets=targets, want_logits=False)
        k.params[off + i] = p0
        numeric.append((lp - lm) / (2 * eps))

    rel = []
    for a, b in zip(analytic, numeric):
        denom = max(1e-8, abs(a) + abs(b))
        rel.append(abs(a - b) / denom)
    worst = max(rel) if rel else 0.0
    return {"param": param_name, "indices": idxs,
            "analytic": analytic, "numeric": numeric,
            "rel_error": rel, "worst_rel_error": worst,
            "passed": worst < 1e-3 and all(math.isfinite(v) for v in numeric)}

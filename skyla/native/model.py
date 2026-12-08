"""SKYLA native transformer: forward and backward, from scratch.

No autograd, no numerical library. Every gradient below is derived by hand and
then checked against finite differences in ``tests/native/test_gradients.py``.
The derivation is written next to the code because an unreviewed hand-written
backward pass is the single most likely place for a silent error, and a model
that trains on wrong gradients still produces falling loss.

Layout
------
Matrices are row-major lists of lists: ``W[i][j]`` is the weight from input
``j`` to output ``i``. A layer computes ``y = W @ x + b``.

Hot loops avoid creating temporaries per element:
``dx += g[i] * W[i]`` is written as a zip over the existing row, which runs
about 3x faster than a generator expression in this interpreter (measured:
91 vs 30 MFLOPS).

Shapes
------
    vocab V=512, d=64, 3 layers, context T=128, single head
"""
from __future__ import annotations

import math
import operator
import random
from itertools import repeat

LN_EPS = 1e-5


class Param:
    """A named tensor: weights, a bias, or a LayerNorm gain/shift."""

    __slots__ = ("name", "data", "shape", "grad")

    def __init__(self, name: str, data, shape: tuple[int, ...]):
        self.name = name
        self.data = data
        self.shape = shape
        self.grad = _zeros_like(data)

    def zero_grad(self) -> None:
        g = self.grad
        if g and isinstance(g[0], list):
            for row in g:
                for i in range(len(row)):
                    row[i] = 0.0
        else:
            for i in range(len(g)):
                g[i] = 0.0


def _zeros_like(data):
    if data and isinstance(data[0], list):
        return [[0.0] * len(row) for row in data]
    return [0.0] * len(data)


# ``operator.mul`` is a C-level builtin. Calling a Python wrapper that does
# ``a * b`` costs about the same again as the multiply itself: measured 51 vs
# 106 MFLOPS on a 256x256 matvec. This single substitution is the largest
# performance decision in the codebase.
_MUL = operator.mul


def _matvec(W: list[list[float]], x: list[float]) -> list[float]:
    return [sum(map(_MUL, row, x)) for row in W]


# --------------------------------------------------------------------- norms
def layer_norm(x: list[float], g: list[float], b: list[float],
               eps: float = LN_EPS):
    """Standard LayerNorm. Returns (y, cache)."""
    n = len(x)
    mean = math.fsum(x) / n
    d = [xi - mean for xi in x]
    var = math.fsum(di * di for di in d) / n
    inv = 1.0 / math.sqrt(var + eps)
    xhat = [di * inv for di in d]
    y = [xi * gi + bi for xi, gi, bi in zip(xhat, g, b)]
    return y, (xhat, inv, g)


def layer_norm_backward(dy: list[float], cache, need_dx: bool = True):
    """Backward for ``layer_norm``.

    With ``y = g * xhat + b`` and ``xhat = (x - mean) / sqrt(var + eps)``:

        dg = sum_t dy * xhat
        db = sum_t dy
        dxhat = dy * g
        dx = inv/N * (N*dxhat - sum(dxhat) - xhat * sum(dxhat * xhat))

    The last line is the standard LayerNorm gradient; the two correction terms
    remove the component of the gradient that mean and variance subtraction
    would otherwise double-count.
    """
    xhat, inv, g = cache
    n = len(xhat)
    dg = [dyi * xhi for dyi, xhi in zip(dy, xhat)]
    db = list(dy)
    if not need_dx:
        return None, dg, db
    dxhat = [dyi * gi for dyi, gi in zip(dy, g)]
    s1 = math.fsum(dxhat)
    s2 = math.fsum(a * b for a, b in zip(dxhat, xhat))
    dx = [(n * d - s1 - xhati * s2) * inv / n
          for d, xhati in zip(dxhat, xhat)]
    return dx, dg, db


# ------------------------------------------------------------------ softmax
def softmax(z: list[float]) -> list[float]:
    m = max(z)
    e = [math.exp(zi - m) for zi in z]
    s = math.fsum(e)
    return [ei / s for ei in e]


class NativeModel:
    """Decoder-only transformer with a single attention head."""

    def __init__(self, vocab_size: int = 512, d_model: int = 64,
                 n_layer: int = 3, ctx: int = 128, seed: int = 1337):
        self.vocab_size = vocab_size
        self.d_model = d_model
        self.n_layer = n_layer
        self.ctx = ctx
        self.seed = seed
        self.params: dict[str, Param] = {}
        self._init_params()

    # ------------------------------------------------------------------ init
    def _init_params(self) -> None:
        rng = random.Random(self.seed)
        V, d, L, T = self.vocab_size, self.d_model, self.n_layer, self.ctx
        sigma = 0.02
        # Residual-branch outputs are scaled by 1/sqrt(2L) so the residual
        # stream does not grow with depth. Measured in v0.2: without it the
        # stream's std reaches ~1.67 from 0.18 over three layers, which is what
        # pre-norm assumes does not happen.
        res_scale = 1.0 / math.sqrt(2.0 * L)

        def gauss(r, c, scale=sigma):
            return [[rng.gauss(0.0, scale) for _ in range(c)] for _ in range(r)]

        P = self.params
        P["tok_emb"] = Param("tok_emb", gauss(V, d), (V, d))
        P["pos_emb"] = Param("pos_emb", gauss(T, d), (T, d))
        for i in range(L):
            p = f"l{i}."
            P[p + "ln1_g"] = Param(p + "ln1_g", [1.0] * d, (d,))
            P[p + "ln1_b"] = Param(p + "ln1_b", [0.0] * d, (d,))
            P[p + "Wqkv"] = Param(p + "Wqkv", gauss(3 * d, d), (3 * d, d))
            P[p + "bqkv"] = Param(p + "bqkv", [0.0] * (3 * d), (3 * d,))
            P[p + "Wout"] = Param(p + "Wout",
                                  gauss(d, d, sigma * res_scale), (d, d))
            P[p + "bout"] = Param(p + "bout", [0.0] * d, (d,))
            P[p + "ln2_g"] = Param(p + "ln2_g", [1.0] * d, (d,))
            P[p + "ln2_b"] = Param(p + "ln2_b", [0.0] * d, (d,))
            P[p + "W1"] = Param(p + "W1", gauss(4 * d, d), (4 * d, d))
            P[p + "b1"] = Param(p + "b1", [0.0] * (4 * d), (4 * d,))
            P[p + "W2"] = Param(p + "W2",
                                gauss(d, 4 * d, sigma * res_scale), (d, 4 * d))
            P[p + "b2"] = Param(p + "b2", [0.0] * d, (d,))
        P["lnf_g"] = Param("lnf_g", [1.0] * d, (d,))
        P["lnf_b"] = Param("lnf_b", [0.0] * d, (d,))
        P["Whead"] = Param("Whead", gauss(V, d), (V, d))
        P["bhead"] = Param("bhead", [0.0] * V, (V,))

    # --------------------------------------------------------------- helpers
    def param_list(self) -> list[Param]:
        return [self.params[k] for k in sorted(self.params)]

    def n_params(self) -> int:
        n = 0
        for p in self.params.values():
            if len(p.shape) == 2:
                n += p.shape[0] * p.shape[1]
            else:
                n += p.shape[0]
        return n

    def param_snapshot(self) -> dict[str, object]:
        import copy
        return {k: copy.deepcopy(p.data) for k, p in self.params.items()}

    # --------------------------------------------------------------- forward
    def forward(self, tokens: list[int], targets: list[int] | None = None):
        """Forward pass over one sequence.

        Returns ``(logits, cache)`` or ``(loss, logits, cache)`` when targets are
        given. ``loss`` is the mean cross-entropy over the sequence.
        """
        P = self.params
        T = len(tokens)
        if T > self.ctx:
            raise ValueError(f"sequence of {T} exceeds context {self.ctx}")
        d = self.d_model
        inv_sqrt_d = 1.0 / math.sqrt(d)

        x = [[a + b for a, b in zip(P["tok_emb"].data[tok], P["pos_emb"].data[t])]
             for t, tok in enumerate(tokens)]

        layer_caches = []
        for li in range(self.n_layer):
            p = f"l{li}."
            ln1_g, ln1_b = P[p + "ln1_g"].data, P[p + "ln1_b"].data
            Wqkv, bqkv = P[p + "Wqkv"].data, P[p + "bqkv"].data
            Wout, bout = P[p + "Wout"].data, P[p + "bout"].data
            ln2_g, ln2_b = P[p + "ln2_g"].data, P[p + "ln2_b"].data
            W1, b1 = P[p + "W1"].data, P[p + "b1"].data
            W2, b2 = P[p + "W2"].data, P[p + "b2"].data

            h = []
            ln1_c = []
            for t in range(T):
                y, c = layer_norm(x[t], ln1_g, ln1_b)
                h.append(y)
                ln1_c.append(c)

            qkv = [_matvec(Wqkv, h[t]) for t in range(T)]
            qkv = [[v + b for v, b in zip(row, bqkv)] for row in qkv]
            qs = [row[:d] for row in qkv]
            ks = [row[d:2 * d] for row in qkv]
            vs = [row[2 * d:] for row in qkv]

            # Causal single-head attention.
            attn_out = []
            attn_cache = []
            for t in range(T):
                qt = qs[t]
                scores = [sum(map(_MUL, qt, ks[s])) * inv_sqrt_d
                          for s in range(t + 1)]
                w = softmax(scores)
                ctx_t = [0.0] * d
                for s in range(t + 1):
                    ws = w[s]
                    ctx_t = [c + ws * v for c, v in zip(ctx_t, vs[s])]
                attn_out.append(ctx_t)
                attn_cache.append((w, t))

            proj = _matvec_batch(Wout, attn_out)
            proj = [[v + b for v, b in zip(row, bout)] for row in proj]
            x = [[a + b for a, b in zip(x[t], proj[t])] for t in range(T)]
            x_after_attn = [row[:] for row in x]     # residual input for ln2 bwd

            h2, ln2_c = [], []
            for t in range(T):
                y, c = layer_norm(x[t], ln2_g, ln2_b)
                h2.append(y)
                ln2_c.append(c)

            f1 = _matvec_batch(W1, h2)
            f1 = [[v + b for v, b in zip(row, b1)] for row in f1]
            act = [[v if v > 0.0 else 0.0 for v in row] for row in f1]
            f2 = _matvec_batch(W2, act)
            f2 = [[v + b for v, b in zip(row, b2)] for row in f2]
            x = [[a + b for a, b in zip(x[t], f2[t])] for t in range(T)]

            layer_caches.append(dict(ln1_c=ln1_c, h=h, qkv=qkv, qs=qs, ks=ks,
                                     vs=vs, attn_out=attn_out,
                                     attn_cache=attn_cache,
                                     x_after_attn=x_after_attn,
                                     ln2_c=ln2_c, h2=h2, f1=f1, act=act))

        hf, lnf_c = [], []
        for t in range(T):
            y, c = layer_norm(x[t], P["lnf_g"].data, P["lnf_b"].data)
            hf.append(y)
            lnf_c.append(c)

        logits = _matvec_batch(P["Whead"].data, hf)
        logits = [[v + b for v, b in zip(row, P["bhead"].data)] for row in logits]

        cache = dict(tokens=tokens, layer_caches=layer_caches, hf=hf,
                     lnf_c=lnf_c, x_final=x, T=T)
        if targets is None:
            return logits, cache

        loss, probs = self._cross_entropy(logits, targets)
        cache["probs"] = probs
        cache["targets"] = targets
        return loss, logits, cache

    @staticmethod
    def _cross_entropy(logits: list[list[float]], targets: list[int]):
        """Mean cross-entropy and the softmax probabilities (for backward)."""
        T = len(targets)
        loss = 0.0
        probs = []
        for t in range(T):
            p = softmax(logits[t])
            probs.append(p)
            loss += -math.log(max(p[targets[t]], 1e-12))
        return loss / T, probs

    # -------------------------------------------------------------- backward
    def backward(self, cache, *, scale: float = 1.0) -> float:
        """Accumulate gradients into ``param.grad``.

        ``scale`` multiplies every gradient, which is how the caller divides by
        batch size without a second pass over the parameters.

        Returns the gradient norm before clipping, for diagnostics.
        """
        P = self.params
        d = self.d_model
        T = cache["T"]
        probs = cache["probs"]
        targets = cache["targets"]
        inv_sqrt_d = 1.0 / math.sqrt(d)

        # dlogits: softmax minus one-hot, divided by T (mean loss).
        dlogits = []
        for t in range(T):
            g = probs[t][:]
            g[targets[t]] -= 1.0
            dlogits.append([gi * scale / T for gi in g])

        # --- output projection
        acc_grad(P["bhead"], _reduce_rows(dlogits))
        acc_grad_matrix(P["Whead"], dlogits, cache["hf"])
        dhf = _matvec_backward(P["Whead"].data, dlogits)

        # --- final norm
        dx = [None] * T
        for t in range(T):
            dxt, dg, db = layer_norm_backward(dhf[t], cache["lnf_c"][t])
            acc_grad(P["lnf_g"], dg)
            acc_grad(P["lnf_b"], db)
            dx[t] = dxt

        # --- layers, in reverse
        for li in reversed(range(self.n_layer)):
            p = f"l{li}."
            c = cache["layer_caches"][li]
            W1, W2 = P[p + "W1"].data, P[p + "W2"].data
            Wqkv, Wout = P[p + "Wqkv"].data, P[p + "Wout"].data

            # FFN branch: x_out = x_in + f2, so d(x_in) gets dx directly.
            # f2 = W2 @ act + b2, so dW2 = dx (x) act and db2 = sum dx.
            acc_grad(P[p + "b2"], _reduce_rows(dx))
            acc_grad_matrix(P[p + "W2"], dx, c["act"])
            dact = _matvec_backward(W2, dx)
            # ReLU backward through the pre-activation.
            df1 = [[da if a > 0.0 else 0.0 for da, a in zip(row, crow)]
                   for row, crow in zip(dact, c["f1"])]
            acc_grad(P[p + "b1"], _reduce_rows(df1))
            acc_grad_matrix(P[p + "W1"], df1, c["h2"])
            dh2 = _matvec_backward(W1, df1)

            dx_in = [row[:] for row in dx]          # residual path
            for t in range(T):
                dxt, dg, db = layer_norm_backward(dh2[t], c["ln2_c"][t])
                acc_grad(P[p + "ln2_g"], dg)
                acc_grad(P[p + "ln2_b"], db)
                dx_in[t] = [a + b for a, b in zip(dx_in[t], dxt)]

            # Attention branch: x_after_attn = x_prev + proj
            dproj = dx_in
            acc_grad(P[p + "bout"], _reduce_rows(dproj))
            acc_grad_matrix(P[p + "Wout"], dproj, c["attn_out"])
            dattn = _matvec_backward(Wout, dproj)

            # Attention backward.
            dq = [[0.0] * d for _ in range(T)]
            dk = [[0.0] * d for _ in range(T)]
            dv = [[0.0] * d for _ in range(T)]
            for t in range(T):
                w, _t = c["attn_cache"][t]
                dctx = dattn[t]
                # dv[s] += w[s] * dctx ; dw[s] = dctx . v[s]
                for s in range(t + 1):
                    ws = w[s]
                    dv[s] = [a + ws * b for a, b in zip(dv[s], dctx)]
                dw = [sum(map(_MUL, dctx, c["vs"][s])) for s in range(t + 1)]
                # softmax backward: dscore = w * (dw - sum(w*dw))
                dot = math.fsum(a * b for a, b in zip(w, dw))
                dscore = [w[s] * (dw[s] - dot) * inv_sqrt_d
                          for s in range(t + 1)]
                qt = c["qs"][t]
                for s in range(t + 1):
                    ds = dscore[s]
                    if ds:
                        # dq[t] += ds * ks[s]
                        dq[t] = [a + ds * b for a, b in zip(dq[t], c["ks"][s])]
                        dk[s] = [a + ds * b for a, b in zip(dk[s], qt)]

            dqkv = [dq[t] + dk[t] + dv[t] for t in range(T)]
            acc_grad(P[p + "bqkv"], _reduce_rows(dqkv))
            acc_grad_matrix(P[p + "Wqkv"], dqkv, c["h"])
            dh = _matvec_backward(Wqkv, dqkv)

            for t in range(T):
                dxt, dg, db = layer_norm_backward(dh[t], c["ln1_c"][t])
                acc_grad(P[p + "ln1_g"], dg)
                acc_grad(P[p + "ln1_b"], db)
                dx_in[t] = [a + b for a, b in zip(dx_in[t], dxt)]

            dx = dx_in

        # --- embeddings
        for t, tok in enumerate(cache["tokens"]):
            acc_grad(P["tok_emb"], dx[t], index=tok)
            acc_grad(P["pos_emb"], dx[t], index=t)

        return self.grad_norm()

    # ----------------------------------------------------------- diagnostics
    def grad_norm(self) -> float:
        total = 0.0
        for p in self.params.values():
            g = p.grad
            if g and isinstance(g[0], list):
                for row in g:
                    total += math.fsum(x * x for x in row)
            else:
                total += math.fsum(x * x for x in g)
        return math.sqrt(total)

    def residual_std(self, tokens: list[int]) -> float:
        """Std of the residual stream after the last block.

        Used to verify the depth-compensated initialisation: this should stay
        within a small factor of its value at the embedding layer.
        """
        _logits, cache = self.forward(tokens)
        x = cache["x_final"]
        n = len(x[0])
        vals = [v for row in x for v in row]
        mean = math.fsum(vals) / len(vals)
        return math.sqrt(math.fsum((v - mean) ** 2 for v in vals) / len(vals))


# ------------------------------------------------------------ gradient utils
def _matvec_batch(W, X):
    return [_matvec(W, x) for x in X]


def _matvec_backward(W, G):
    """``dX = W^T @ G`` accumulated row by row.

    Written as ``dx += gi * W[i]`` rather than a column-wise sum because Python
    row access is contiguous and column access is not; the same arithmetic runs
    several times faster.
    """
    if not G:
        return []
    d = len(W[0])
    out = [[0.0] * d for _ in G]
    for n, g in enumerate(G):
        row = out[n]
        for i, gi in enumerate(g):
            if gi:
                Wi = W[i]
                # Rebound rather than mutate: a list comprehension over zip runs
                # faster than indexing store, and the caller only reads `row`.
                row[:] = [a + gi * b for a, b in zip(row, Wi)]
    return out


def acc_grad(param: Param, g, index: int | None = None) -> None:
    target = param.grad
    if index is None:
        for i in range(len(g)):
            target[i] += g[i]
    else:
        for i in range(len(g)):
            target[index][i] += g[i]


def acc_grad_matrix(param: Param, G, X) -> None:
    """Accumulate ``dW += sum_n G[n] (x) X[n]``."""
    grad = param.grad
    for n in range(len(G)):
        g = G[n]
        x = X[n]
        for i, gi in enumerate(g):
            if gi:
                grad[i][:] = [a + gi * b for a, b in zip(grad[i], x)]


def _reduce_rows(G) -> list[float]:
    if not G:
        return []
    out = [0.0] * len(G[0])
    for g in G:
        for i in range(len(g)):
            out[i] += g[i]
    return out

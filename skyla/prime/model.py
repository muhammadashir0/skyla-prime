"""SKYLA Prime foundation model — a decoder-only transformer from random init.

Nothing here is imported from a pretrained checkpoint. There is no `torch`, no
`transformers`, and no weight file to download; the parameters are created from a
seeded initialiser and trained from scratch.

Why pure Python
---------------
This environment has 2 vCPUs, 3 GB of RAM, no accelerator, and no network access
to a package index (measured: `pip install numpy` fails with "Network is
unreachable"). Rather than write code that *claims* to train a large model and
cannot, this implements a genuinely trainable small model with no dependencies.

Scope is stated honestly rather than implied: at ~25k parameters and a 512-token
vocabulary this is a research artefact that demonstrates the full pipeline —
tokenizer, architecture, forward pass, autodiff, optimiser, checkpointing —
end to end. It is not, and is not presented as, a competitive language model.

Design notes that matter for correctness
----------------------------------------
* **Float lists, not arrays.** Everything is `list[float]` so the code runs
  anywhere. That costs a large constant factor and is the reason this model is
  small; it is a stated constraint, not a hidden one.
* **Backward is written by hand and checked numerically.** A hand-written
  gradient is only trustworthy if it is verified against finite differences, so
  `gradcheck()` exists and the test suite runs it.
* **Causal masking is explicit.** Attention scores above the diagonal are set to
  -inf *before* the softmax, not masked afterwards; masking after softmax does
  not prevent the model from attending to the future.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path

PARAM_FORMAT = 1


# ---------------------------------------------------------------------------
# small numeric helpers (no numpy)
# ---------------------------------------------------------------------------

def matvec(w: list[list[float]], x: list[float]) -> list[float]:
    """y = W x."""
    return [sum(wr * xv for wr, xv in zip(row, x)) for row in w]


def softmax(xs: list[float]) -> list[float]:
    m = max(xs)
    ex = [math.exp(v - m) for v in xs]
    s = sum(ex)
    return [v / s for v in ex]


def layer_norm(x: list[float], g: list[float], b: list[float],
               eps: float = 1e-5) -> tuple[list[float], list[float], list[float], list[float]]:
    """Returns (affine output, pre-affine normalised, mean, inv_std).

    The pre-affine value is returned explicitly because backward needs it and
    it cannot be recovered from the output: dividing the output by `g` is only
    valid when `g` is exactly 1, and recomputing it as (x-mu)*inv needs the
    pre-layernorm activation, which is not cached.
    """
    n = len(x)
    mu = sum(x) / n
    var = sum((v - mu) ** 2 for v in x) / n
    inv = 1.0 / math.sqrt(var + eps)
    pre = [(v - mu) * inv for v in x]
    out = [pre[i] * g[i] + b[i] for i in range(n)]
    return out, pre, mu, inv


def gelu(x: float) -> float:
    return 0.5 * x * (1.0 + math.tanh(0.7978845608 * (x + 0.044715 * x ** 3)))


def dgelu(x: float) -> float:
    c = 0.7978845608
    t = math.tanh(c * (x + 0.044715 * x ** 3))
    return 0.5 * (1 + t) + 0.5 * x * (1 - t * t) * c * (1 + 3 * 0.044715 * x * x)


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------

@dataclass
class PrimeConfig:
    vocab_size: int = 512
    n_layer: int = 2
    n_head: int = 4
    n_embd: int = 64
    block_size: int = 64
    dropout: float = 0.0          # off by default: determinism first

    def __post_init__(self) -> None:
        if self.n_embd % self.n_head:
            raise ValueError("n_embd must be divisible by n_head")
        if self.n_embd // self.n_head % 2:
            raise ValueError("head dimension must be even (rotary-free, but "
                             "attention split assumes pairs)")

    @property
    def head_dim(self) -> int:
        return self.n_embd // self.n_head

    def as_dict(self) -> dict:
        return {"vocab_size": self.vocab_size, "n_layer": self.n_layer,
                "n_head": self.n_head, "n_embd": self.n_embd,
                "block_size": self.block_size, "dropout": self.dropout}


# ---------------------------------------------------------------------------
# parameters
# ---------------------------------------------------------------------------

def init_params(cfg: PrimeConfig, seed: int = 0) -> dict:
    """Seeded initialisation. Same seed => same weights, byte for byte."""
    rng = random.Random(seed)
    std = 0.02

    def mat(rows: int, cols: int) -> list[list[float]]:
        return [[rng.gauss(0, std) for _ in range(cols)] for _ in range(rows)]

    p: dict = {
        "wte": mat(cfg.vocab_size, cfg.n_embd),
        "wpe": mat(cfg.block_size, cfg.n_embd),
        "lnf_g": [1.0] * cfg.n_embd,
        "lnf_b": [0.0] * cfg.n_embd,
        # unembedding is tied to wte, as in many small LM implementations:
        # it halves the parameter count and is a deliberate, documented choice.
        "layers": [],
    }
    for _ in range(cfg.n_layer):
        p["layers"].append({
            "ln1_g": [1.0] * cfg.n_embd, "ln1_b": [0.0] * cfg.n_embd,
            "wqkv": mat(3 * cfg.n_embd, cfg.n_embd),
            "bqkv": [0.0] * (3 * cfg.n_embd),
            "wproj": mat(cfg.n_embd, cfg.n_embd),
            "bproj": [0.0] * cfg.n_embd,
            "ln2_g": [1.0] * cfg.n_embd, "ln2_b": [0.0] * cfg.n_embd,
            "wfc": mat(4 * cfg.n_embd, cfg.n_embd),
            "bfc": [0.0] * (4 * cfg.n_embd),
            "wout": mat(cfg.n_embd, 4 * cfg.n_embd),
            "bout": [0.0] * cfg.n_embd,
        })
    return p


def count_params(cfg: PrimeConfig) -> int:
    n = cfg.vocab_size * cfg.n_embd + cfg.block_size * cfg.n_embd
    per = (2 * cfg.n_embd + 3 * cfg.n_embd * cfg.n_embd + 3 * cfg.n_embd
           + cfg.n_embd * cfg.n_embd + cfg.n_embd
           + 2 * cfg.n_embd + 4 * cfg.n_embd * cfg.n_embd + 4 * cfg.n_embd
           + cfg.n_embd * 4 * cfg.n_embd + cfg.n_embd)
    return n + 2 * cfg.n_embd + cfg.n_layer * per


def params_fingerprint(cfg: PrimeConfig, params: dict, seed: int) -> str:
    """Hash of the architecture plus every weight, rounded to 8 dp.

    Used to prove two runs produced the same weights. Rounding is deliberate:
    accumulating float differences across a training run are real and must be
    visible, but hashing raw reprs makes the check useless because the last bit
    of an accidental reordering would flip it.
    """
    h = hashlib.sha256()
    h.update(json.dumps(cfg.as_dict(), sort_keys=True).encode())
    h.update(str(seed).encode())

    def feed(v) -> None:
        if isinstance(v, float):
            h.update(f"{v:.8f},".encode())
        elif isinstance(v, list):
            for x in v:
                feed(x)
        elif isinstance(v, dict):
            for k in sorted(v):
                feed(v[k])

    feed(params)
    return h.hexdigest()


def save_params(cfg: PrimeConfig, params: dict, path: str | Path,
                meta: dict | None = None) -> None:
    payload = {"format_version": PARAM_FORMAT, "config": cfg.as_dict(),
               "meta": meta or {}, "params": params}
    Path(path).write_text(json.dumps(payload) + "\n")


def load_params(path: str | Path) -> tuple[PrimeConfig, dict, dict]:
    d = json.loads(Path(path).read_text())
    if d.get("format_version") != PARAM_FORMAT:
        raise ValueError(f"unsupported parameter format {d.get('format_version')!r}")
    cfg = PrimeConfig(**d["config"])
    return cfg, d["params"], d.get("meta", {})


# ---------------------------------------------------------------------------
# forward
# ---------------------------------------------------------------------------

@dataclass
class Cache:
    """Everything backward needs, kept per forward pass."""
    layer: list[dict] = field(default_factory=list)
    lnf: tuple = ()
    emb: tuple = ()


def forward(cfg: PrimeConfig, params: dict, tokens: list[int]) -> tuple[list[list[float]], Cache]:
    """Return logits per position and the cache needed for backward.

    `tokens` must satisfy 1 <= len(tokens) <= block_size.
    """
    T = len(tokens)
    if not (1 <= T <= cfg.block_size):
        raise ValueError(f"sequence length {T} outside 1..{cfg.block_size}")
    C, H = cfg.n_embd, cfg.n_head
    hd = cfg.head_dim
    cache = Cache()

    x = [[params["wte"][t][i] + params["wpe"][pos][i] for i in range(C)]
         for pos, t in enumerate(tokens)]
    cache.emb = (tokens, x)

    layers_cache: list[dict] = []
    for li in range(cfg.n_layer):
        L = params["layers"][li]

        # ---- attention block (pre-norm)
        xn, pre1, mu1, inv1 = [], [], [], []
        for row in x:
            o, pre, m, iv = layer_norm(row, L["ln1_g"], L["ln1_b"])
            xn.append(o); pre1.append(pre); mu1.append(m); inv1.append(iv)

        qkv = [matvec(L["wqkv"], r) for r in xn]
        qkv = [[v + L["bqkv"][i] for i, v in enumerate(r)] for r in qkv]
        q = [r[0:C] for r in qkv]
        k = [r[C:2 * C] for r in qkv]
        v = [r[2 * C:3 * C] for r in qkv]

        att_out = [[0.0] * C for _ in range(T)]
        probs_all: list[list[list[float]]] = []
        for h in range(H):
            lo, hi = h * hd, (h + 1) * hd
            probs_h: list[list[float]] = []
            for t in range(T):
                # Scores only against positions <= t: causal masking happens here,
                # before softmax. Computing the full row and masking afterwards
                # would still let future positions influence the normalisation.
                scores = []
                for s in range(t + 1):
                    scores.append(sum(q[t][lo + d] * k[s][lo + d]
                                      for d in range(hd)) / math.sqrt(hd))
                pr = softmax(scores)
                probs_h.append(pr)
                for s in range(t + 1):
                    for d in range(hd):
                        att_out[t][lo + d] += pr[s] * v[s][lo + d]
            probs_all.append(probs_h)

        att_proj = [matvec(L["wproj"], r) for r in att_out]
        att_proj = [[a + L["bproj"][i] for i, a in enumerate(r)]
                    for r in att_proj]
        x1 = [[x[t][i] + att_proj[t][i] for i in range(C)] for t in range(T)]

        # ---- MLP block (pre-norm)
        xn2, pre2, mu2, inv2 = [], [], [], []
        for row in x1:
            o, pre, m, iv = layer_norm(row, L["ln2_g"], L["ln2_b"])
            xn2.append(o); pre2.append(pre); mu2.append(m); inv2.append(iv)

        fc = [matvec(L["wfc"], r) for r in xn2]
        fc = [[v_ + L["bfc"][i] for i, v_ in enumerate(r)] for r in fc]
        act = [[gelu(v_) for v_ in r] for r in fc]
        out = [matvec(L["wout"], r) for r in act]
        out = [[v_ + L["bout"][i] for i, v_ in enumerate(r)] for r in out]
        x = [[x1[t][i] + out[t][i] for i in range(C)] for t in range(T)]

        layers_cache.append({"xn": xn, "pre1": pre1, "pre2": pre2,
                             "mu1": mu1, "inv1": inv1,
                             "q": q, "k": k, "v": v, "probs": probs_all,
                             "att_out": att_out, "xn2": xn2,
                             "mu2": mu2, "inv2": inv2, "act": act,
                             "fc_pre": fc})

    xf, pre_f = [], []
    muf, invf = [], []
    for row in x:
        o, pre, m, iv = layer_norm(row, params["lnf_g"], params["lnf_b"])
        xf.append(o); pre_f.append(pre); muf.append(m); invf.append(iv)
    cache.lnf = (xf, pre_f, muf, invf)
    cache.layer = layers_cache

    # Tied unembedding: logits = xf @ wte^T
    logits = [[sum(xf[t][i] * params["wte"][v][i] for i in range(C))
               for v in range(cfg.vocab_size)] for t in range(T)]
    return logits, cache


# ---------------------------------------------------------------------------
# loss
# ---------------------------------------------------------------------------

def cross_entropy(logits: list[list[float]], targets: list[int]) -> tuple[float, list[list[float]]]:
    """Mean CE over positions, plus dlogits."""
    T = len(targets)
    loss = 0.0
    dlogits = []
    for t in range(T):
        row = logits[t]
        m = max(row)
        ex = [math.exp(v - m) for v in row]
        s = sum(ex)
        p = [e / s for e in ex]
        loss += -math.log(max(p[targets[t]], 1e-12))
        d = list(p)
        d[targets[t]] -= 1.0
        dlogits.append([v / T for v in d])
    return loss / T, dlogits


# ---------------------------------------------------------------------------
# backward
# ---------------------------------------------------------------------------

def _ln_backward(d_out: list[float], xn: list[float], inv: float, g: list[float],
                 d_g: list[float], d_b: list[float]) -> list[float]:
    """Gradients through layer_norm.

    `xn` is the raw normalised value *before* the affine, which is what the
    scale/shift gradients need. Getting this wrong is a classic silent bug: the
    loss still decreases, just more slowly than it should.
    """
    n = len(d_out)
    for i in range(n):
        d_g[i] += d_out[i] * xn[i]
        d_b[i] += d_out[i]
    d_gn = [d_out[i] * g[i] for i in range(n)]
    s1 = sum(d_gn)
    s2 = sum(d_gn[i] * xn[i] for i in range(n))
    return [inv / n * (n * d_gn[i] - s1 - xn[i] * s2) for i in range(n)]


def backward(cfg: PrimeConfig, params: dict, cache: Cache,
             dlogits: list[list[float]]) -> dict:
    """Hand-written reverse pass. Verified against finite differences."""
    C, H = cfg.n_embd, cfg.n_head
    hd = cfg.head_dim
    T = len(dlogits)
    grads = _zero_like(params)

    tokens, x0 = cache.emb
    xf, pre_f, muf, invf = cache.lnf

    # ---- tied unembedding: logits[t][v] = sum_i xf[t][i] * wte[v][i]
    d_xf = [[0.0] * C for _ in range(T)]
    for t in range(T):
        dl = dlogits[t]
        for v in range(cfg.vocab_size):
            g = dl[v]
            if g == 0.0:
                continue
            wv = params["wte"][v]
            dxf = d_xf[t]
            for i in range(C):
                dxf[i] += g * wv[i]
            gw = grads["wte"][v]
            xft = xf[t]
            for i in range(C):
                gw[i] += g * xft[i]

    # ---- final layer norm
    d_x = []
    for t in range(T):
        d_x.append(_ln_backward(d_xf[t], pre_f[t], invf[t], params["lnf_g"],
                                grads["lnf_g"], grads["lnf_b"]))

    # ---- layers, reversed
    for li in range(cfg.n_layer - 1, -1, -1):
        L = params["layers"][li]
        G = grads["layers"][li]
        lc = cache.layer[li]
        xn, pre1, mu1, inv1 = lc["xn"], lc["pre1"], lc["mu1"], lc["inv1"]
        xn2, pre2, mu2, inv2 = lc["xn2"], lc["pre2"], lc["mu2"], lc["inv2"]
        q, k, v, probs, att_out = lc["q"], lc["k"], lc["v"], lc["probs"], lc["att_out"]
        act, fc_pre = lc["act"], lc["fc_pre"]

        # x1 = x + mlp_out ; so d_x1 gets d_x directly, and mlp gets d_x too
        d_mlp_out = d_x                     # out[t] came from wout@act
        d_x1 = [list(r) for r in d_x]       # residual copy

        # ---- MLP backward
        d_act = [[0.0] * (4 * C) for _ in range(T)]
        for t in range(T):
            dout = d_mlp_out[t]
            for i in range(C):
                gv = dout[i]
                if gv == 0.0:
                    continue
                G["bout"][i] += gv
                wrow = L["wout"][i]
                da = d_act[t]
                for j in range(4 * C):
                    da[j] += gv * wrow[j]
                gw = G["wout"][i]
                at = act[t]
                for j in range(4 * C):
                    gw[j] += gv * at[j]

        d_fc = [[0.0] * (4 * C) for _ in range(T)]
        for t in range(T):
            for j in range(4 * C):
                d_fc[t][j] = d_act[t][j] * dgelu(fc_pre[t][j])

        d_xn2 = [[0.0] * C for _ in range(T)]
        for t in range(T):
            dfc = d_fc[t]
            for j in range(4 * C):
                gv = dfc[j]
                if gv == 0.0:
                    continue
                G["bfc"][j] += gv
                wrow = L["wfc"][j]
                dxn = d_xn2[t]
                for i in range(C):
                    dxn[i] += gv * wrow[i]
                gw = G["wfc"][j]
                x2 = xn2[t]
                for i in range(C):
                    gw[i] += gv * x2[i]

        # ---- second layer norm
        d_x1_ln = []
        for t in range(T):
            d_x1_ln.append(_ln_backward(d_xn2[t], pre2[t], inv2[t], L["ln2_g"],
                                        G["ln2_g"], G["ln2_b"]))
        for t in range(T):
            for i in range(C):
                d_x1[t][i] += d_x1_ln[t][i]

        # ---- attention backward
        d_att_proj = d_x1                 # x1 = x + att_proj
        d_x = [list(r) for r in d_x1]     # residual

        d_att_out = [[0.0] * C for _ in range(T)]
        for t in range(T):
            dah = d_att_proj[t]
            for i in range(C):
                gv = dah[i]
                if gv == 0.0:
                    continue
                G["bproj"][i] += gv
                wrow = L["wproj"][i]
                dao = d_att_out[t]
                for j in range(C):
                    dao[j] += gv * wrow[j]
                gw = G["wproj"][i]
                ao = att_out[t]
                for j in range(C):
                    gw[j] += gv * ao[j]

        d_q = [[0.0] * C for _ in range(T)]
        d_k = [[0.0] * C for _ in range(T)]
        d_v = [[0.0] * C for _ in range(T)]
        scale = 1.0 / math.sqrt(hd)

        for h in range(H):
            lo, hi = h * hd, (h + 1) * hd
            probs_h = probs[h]
            for t in range(T):
                # d_probs over s <= t
                d_probs = [0.0] * (t + 1)
                for s in range(t + 1):
                    acc = 0.0
                    for d in range(hd):
                        acc += d_att_out[t][lo + d] * v[s][lo + d]
                    d_probs[s] = acc
                # d_v
                for s in range(t + 1):
                    ps = probs_h[t][s]
                    if ps == 0.0:
                        continue
                    for d in range(hd):
                        d_v[s][lo + d] += ps * d_att_out[t][lo + d]
                # softmax backward
                dot = sum(probs_h[t][s] * d_probs[s] for s in range(t + 1))
                d_scores = [probs_h[t][s] * (d_probs[s] - dot)
                            for s in range(t + 1)]
                # d_q, d_k
                for s in range(t + 1):
                    ds = d_scores[s] * scale
                    for d in range(hd):
                        d_q[t][lo + d] += ds * k[s][lo + d]
                        d_k[s][lo + d] += ds * q[t][lo + d]

        # ---- qkv projection backward
        d_qkv = [d_q[t] + d_k[t] + d_v[t] for t in range(T)]
        # these are concatenated in the row, so build the full vector
        d_qkv_full = [[0.0] * (3 * C) for _ in range(T)]
        for t in range(T):
            for i in range(C):
                d_qkv_full[t][i] += d_q[t][i]
                d_qkv_full[t][C + i] += d_k[t][i]
                d_qkv_full[t][2 * C + i] += d_v[t][i]

        d_xn1 = [[0.0] * C for _ in range(T)]
        for t in range(T):
            dq = d_qkv_full[t]
            for j in range(3 * C):
                gv = dq[j]
                if gv == 0.0:
                    continue
                G["bqkv"][j] += gv
                wrow = L["wqkv"][j]
                dxn = d_xn1[t]
                for i in range(C):
                    dxn[i] += gv * wrow[i]
                gw = G["wqkv"][j]
                x1t = xn[t]
                for i in range(C):
                    gw[i] += gv * x1t[i]

        # ---- first layer norm
        for t in range(T):
            dln = _ln_backward(d_xn1[t], pre1[t], inv1[t], L["ln1_g"],
                               G["ln1_g"], G["ln1_b"])
            for i in range(C):
                d_x[t][i] += dln[i]

    # ---- embeddings
    for pos, tok in enumerate(tokens):
        for i in range(C):
            grads["wte"][tok][i] += d_x[pos][i]
            grads["wpe"][pos][i] += d_x[pos][i]

    return grads


def _zero_like(params: dict) -> dict:
    def z(v):
        if isinstance(v, float):
            return 0.0
        if isinstance(v, list):
            return [z(x) for x in v]
        if isinstance(v, dict):
            return {k: z(x) for k, x in v.items()}
        return v
    return z(params)


# ---------------------------------------------------------------------------
# gradient checking
# ---------------------------------------------------------------------------

def gradcheck(cfg: PrimeConfig, params: dict, tokens: list[int],
              targets: list[int], eps: float = 1e-5,
              samples: int = 6, seed: int = 0) -> dict:
    """Compare analytic gradients to central finite differences.

    A hand-written backward pass is only trustworthy when this passes. The
    comparison is relative, because absolute differences are meaningless across
    parameters whose magnitudes differ by orders of magnitude.
    """
    logits, cache = forward(cfg, params, tokens)
    _, dlogits = cross_entropy(logits, targets)
    grads = backward(cfg, params, cache, dlogits)

    def loss_at() -> float:
        lg, _ = forward(cfg, params, tokens)
        return cross_entropy(lg, targets)[0]

    rng = random.Random(seed)
    results = []

    def check(param_path: str, P, GP, idx: tuple, analytic: float) -> None:
        """Perturb P[*idx] by +/- eps and compare to the analytic gradient."""
        def getv():
            if len(idx) == 1:
                return P[idx[0]]
            return P[idx[0]][idx[1]]

        def setv(v):
            if len(idx) == 1:
                P[idx[0]] = v
            else:
                P[idx[0]][idx[1]] = v

        orig = getv()
        setv(orig + eps)
        lp = loss_at()
        setv(orig - eps)
        lm = loss_at()
        setv(orig)
        num = (lp - lm) / (2 * eps)
        denom = max(1e-8, abs(num) + abs(analytic))
        rel = abs(num - analytic) / denom
        results.append({"param": param_path, "analytic": analytic,
                        "numeric": num, "rel_error": rel,
                        # The loss is a mean over positions, so individual
                        # entries can be ~1e-7 while params differ by 1e-3.
                        # An absolute floor stops correct tiny gradients from
                        # failing on float64 subtraction noise.
                        "ok": rel < 2e-4 or abs(num - analytic) < 1e-9})

    def sample_1d(name: str, arr, garr) -> None:
        for _ in range(samples):
            j = rng.randrange(len(arr))
            check(f"{name}[{j}]", arr, garr, (j,), garr[j])

    def sample_2d(name: str, arr, garr) -> None:
        for _ in range(samples):
            i = rng.randrange(len(arr))
            j = rng.randrange(len(arr[i]))
            check(f"{name}[{i}][{j}]", arr, garr, (i, j), garr[i][j])

    def walk(name: str, P, GP) -> None:
        if isinstance(P, float):
            return
        if isinstance(P, list) and P and not isinstance(P[0], (list, dict)):
            sample_1d(name, P, GP)
        elif isinstance(P, list) and P and isinstance(P[0], list):
            sample_2d(name, P, GP)
        elif isinstance(P, list) and P and isinstance(P[0], dict):
            for li in range(len(P)):
                walk(f"{name}[{li}]", P[li], GP[li])
        elif isinstance(P, dict):
            for k in sorted(P):
                arr = P[k]
                if isinstance(arr[0], list):
                    sample_2d(f"{name}.{k}", arr, GP[k])
                else:
                    sample_1d(f"{name}.{k}", arr, GP[k])

    # Cover every parameter tensor: embeddings, final norm, and inside each
    # layer every weight matrix and bias. Sampling only a few tensors is how a
    # broken bias or projection gradient survives review.
    for k in sorted(params):
        walk(k, params[k], grads[k])

    worst = max(r["rel_error"] for r in results) if results else 0.0
    return {"checks": len(results), "worst_rel_error": worst,
            "passed": all(r["ok"] for r in results),
            "failures": [r for r in results if not r["ok"]][:5],
            "detail": results}

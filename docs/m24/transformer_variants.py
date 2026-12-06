"""Minimal, independently-verified transformer variants for the M24 positional comparison.

Each variant is a COMPLETE, self-checked implementation with its own backward. Rather than
patching four positional schemes into the repo model at once (and untangling a backward bug
across all four), this builds one small clean model whose positional module is swappable,
and which is validated by finite differences before any claim is made with it.

Variants (one principal variable: where/how position enters attention):
  A  absolute   : pos_emb[t] added to the input token embedding   (the repo's scheme)
  B  none       : no position information at all
  C  relative   : learned bias b[s-t] added to the attention score
  D  rope       : query/key rotated by an angle proportional to absolute position

Everything else is identical: 2 layers, d=64, ReLU FFN 4d, pre-norm, no biases on
attention outputs, SGD+momentum, same data, same seeds, same steps.
"""
from __future__ import annotations
import math
import random


class Var:
    def __init__(self, kind: str, V: int = 512, d: int = 64, L: int = 2, ctx: int = 6,
                 seed: int = 1, n_rel: int | None = None):
        assert kind in ("absolute", "none", "relative", "rope")
        self.kind, self.V, self.d, self.L, self.ctx = kind, V, d, L, ctx
        rng = random.Random(seed)
        s = 0.02
        rs = 1.0 / math.sqrt(2 * L)
        ag = lambda r, c, sc=s: [[rng.gauss(0, sc) for _ in range(c)] for _ in range(r)]
        P: dict[str, object] = {}
        P["tok"] = ag(V, d)
        if kind == "absolute":
            P["pos"] = ag(ctx, d)
        if kind == "relative":
            n_rel = n_rel or (2 * ctx - 1)
            P["rel"] = [0.0] * n_rel
            self.n_rel = n_rel
        P["lnf_g"] = [1.0] * d
        P["lnf_b"] = [0.0] * d
        P["Wh"] = ag(V, d)
        P["bh"] = [0.0] * V
        for l in range(L):
            q = f"l{l}."
            P[q + "ln1_g"] = [1.0] * d
            P[q + "ln1_b"] = [0.0] * d
            P[q + "Wq"] = ag(d, d)
            P[q + "Wk"] = ag(d, d)
            P[q + "Wv"] = ag(d, d)
            P[q + "Wo"] = ag(d, d, s * rs)
            P[q + "ln2_g"] = [1.0] * d
            P[q + "ln2_b"] = [0.0] * d
            P[q + "W1"] = ag(4 * d, d)
            P[q + "b1"] = [0.0] * (4 * d)
            P[q + "W2"] = ag(d, 4 * d, s * rs)
            P[q + "b2"] = [0.0] * d
        self.P = P
        self.G = {k: self._zeros(v) for k, v in P.items()}

    @staticmethod
    def _zeros(x):
        if x and isinstance(x[0], list):
            return [[0.0] * len(r) for r in x]
        return [0.0] * len(x)

    def zero_grad(self):
        for k in self.P:
            self.G[k] = self._zeros(self.P[k])

    def n_params(self):
        n = 0
        for v in self.P.values():
            n += len(v) if not (v and isinstance(v[0], list)) else len(v) * len(v[0])
        return n

    @staticmethod
    def mv(W, x):
        return [sum(w * v for w, v in zip(row, x)) for row in W]

    @staticmethod
    def mv_bwd(W, dy):
        """dW and dx for y = W x."""
        dW = [[dy[i] * 1.0 for _ in range(len(W[0]))] for i in range(len(dy))]
        dx = [sum(W[i][j] * dy[i] for i in range(len(dy))) for j in range(len(W[0]))]
        return dW, dx

    def _mv_bwd_full(self, W, x, dy):
        dW = [[dy[i] * x[j] for j in range(len(x))] for i in range(len(dy))]
        dx = [sum(W[i][j] * dy[i] for i in range(len(dy))) for j in range(len(x))]
        return dW, dx

    def ln(self, x, g, b):
        n = len(x)
        mu = sum(x) / n
        var = sum((v - mu) ** 2 for v in x) / n
        inv = 1.0 / math.sqrt(var + 1e-5)
        xh = [(v - mu) * inv for v in x]
        return [a * g[i] + b[i] for i, a in enumerate(xh)], (xh, inv, g)

    def ln_bwd(self, dy, cache):
        xh, inv, g = cache
        n = len(dy)
        dg = [dy[i] * xh[i] for i in range(n)]
        db = list(dy)
        dxh = [dy[i] * g[i] for i in range(n)]
        s1 = sum(dxh)
        s2 = sum(dxh[i] * xh[i] for i in range(n))
        dx = [(n * dxh[i] - s1 - xh[i] * s2) * inv / n for i in range(n)]
        return dx, dg, db

    # ------------------------------------------------------------------ rope
    @staticmethod
    def _rope_angles(d, pos):
        # half the dims rotate by pos*theta_i, theta_i = 1/10000^(2i/d)
        out = []
        for i in range(d // 2):
            out.append(pos * (10000.0 ** (-2.0 * i / d)))
        return out

    def _apply_rope(self, vec, pos):
        """Rotate pairs (2i, 2i+1) by pos*theta_i."""
        d = len(vec)
        out = [0.0] * d
        for i in range(d // 2):
            th = pos * (10000.0 ** (-2.0 * i / d))
            c, s = math.cos(th), math.sin(th)
            a, b = vec[2 * i], vec[2 * i + 1]
            out[2 * i] = a * c - b * s
            out[2 * i + 1] = a * s + b * c
        return out

    def _apply_rope_bwd(self, dvec, pos):
        """Transpose of the rotation."""
        d = len(dvec)
        out = [0.0] * d
        for i in range(d // 2):
            th = pos * (10000.0 ** (-2.0 * i / d))
            c, s = math.cos(th), math.sin(th)
            a, b = dvec[2 * i], dvec[2 * i + 1]
            out[2 * i] = a * c + b * s
            out[2 * i + 1] = -a * s + b * c
        return out

    # --------------------------------------------------------------- forward
    def forward(self, toks):
        P, T, d = self.P, len(toks), self.d
        inv_sq = 1.0 / math.sqrt(d)
        x = []
        for t, tk in enumerate(toks):
            if self.kind == "absolute":
                x.append([a + b for a, b in zip(P["tok"][tk], P["pos"][t])])
            else:
                x.append(list(P["tok"][tk]))
        caches = []
        for l in range(self.L):
            q = f"l{l}."
            h, ln1c = [], []
            for t in range(T):
                y, c = self.ln(x[t], P[q + "ln1_g"], P[q + "ln1_b"])
                h.append(y); ln1c.append(c)
            Q = [self.mv(P[q + "Wq"], h[t]) for t in range(T)]
            K = [self.mv(P[q + "Wk"], h[t]) for t in range(T)]
            Vv = [self.mv(P[q + "Wv"], h[t]) for t in range(T)]
            if self.kind == "rope":
                Q = [self._apply_rope(Q[t], t) for t in range(T)]
                K = [self._apply_rope(K[t], t) for t in range(T)]
            ws, attn = [], []
            for t in range(T):
                sc = []
                for s in range(t + 1):
                    dot = sum(a * b for a, b in zip(Q[t], K[s]))
                    v = dot * inv_sq
                    if self.kind == "relative":
                        v += P["rel"][(s - t) + (self.ctx - 1)]
                    sc.append(v)
                mx = max(sc)
                e = [math.exp(v - mx) for v in sc]
                sm = sum(e)
                w = [v / sm for v in e]
                ws.append(w)
                out = [0.0] * d
                for s in range(t + 1):
                    for i in range(d):
                        out[i] += w[s] * Vv[s][i]
                attn.append(out)
            proj = [self.mv(P[q + "Wo"], attn[t]) for t in range(T)]
            x = [[a + b for a, b in zip(x[t], proj[t])] for t in range(T)]
            h2, ln2c = [], []
            for t in range(T):
                y, c = self.ln(x[t], P[q + "ln2_g"], P[q + "ln2_b"])
                h2.append(y); ln2c.append(c)
            f1 = []
            for t in range(T):
                z = [a + b for a, b in zip(self.mv(P[q + "W1"], h2[t]), P[q + "b1"])]
                f1.append(z)
            act = [[v if v > 0 else 0.0 for v in z] for z in f1]
            f2 = []
            for t in range(T):
                f2.append([a + b for a, b in zip(self.mv(P[q + "W2"], act[t]), P[q + "b2"])])
            x = [[a + b for a, b in zip(x[t], f2[t])] for t in range(T)]
            caches.append(dict(h=h, ln1c=ln1c, Q=Q, K=K, V=Vv, ws=ws, attn=attn,
                               h2=h2, ln2c=ln2c, f1=f1, act=act))
        hf, lnfc = [], []
        for t in range(T):
            y, c = self.ln(x[t], P["lnf_g"], P["lnf_b"])
            hf.append(y); lnfc.append(c)
        logits = [[a + b for a, b in zip(self.mv(P["Wh"], hf[t]), P["bh"])] for t in range(T)]
        return logits, dict(caches=caches, hf=hf, lnfc=lnfc, T=T, toks=toks)

    # -------------------------------------------------------------- backward
    def loss_and_backward(self, toks, tgts, weights=None, scale=1.0):
        logits, cache = self.forward(toks)
        T, d = len(toks), self.d
        w = weights or [1.0] * T
        wsum = sum(w) or 1.0
        loss = 0.0
        dlogits = [[0.0] * self.V for _ in range(T)]
        for t in range(T):
            lg = logits[t]
            mx = max(lg)
            e = [math.exp(v - mx) for v in lg]
            sm = sum(e)
            p = [v / sm for v in e]
            if w[t] == 0.0:
                continue
            loss += -math.log(max(p[tgts[t]], 1e-12)) * w[t]
            k = scale * w[t] / wsum
            for i in range(self.V):
                dlogits[t][i] = p[i] * k
            dlogits[t][tgts[t]] -= k
        loss /= wsum
        P, G = self.P, self.G
        dhf = []
        for t in range(T):
            dW, dx = self._mv_bwd_full(P["Wh"], cache["hf"][t], dlogits[t])
            for i in range(len(dW)):
                for j in range(len(dW[0])):
                    G["Wh"][i][j] += dW[i][j]
            for j in range(self.V):
                G["bh"][j] += dlogits[t][j]
            dhf.append(dx)
        dx = [[0.0] * d for _ in range(T)]
        for t in range(T):
            g_, dg, db = self.ln_bwd(dhf[t], cache["lnfc"][t])
            for i in range(d):
                dx[t][i] += g_[i]
                G["lnf_g"][i] += dg[i]; G["lnf_b"][i] += db[i]
        inv_sq = 1.0 / math.sqrt(d)
        for l in reversed(range(self.L)):
            q = f"l{l}."; c = cache["caches"][l]
            g_after = [dx[t][:] for t in range(T)]
            # FFN branch
            dact = []
            for t in range(T):
                dW2, dact_t = self._mv_bwd_full(P[q + "W2"], c["act"][t], g_after[t])
                for i in range(len(dW2)):
                    for j in range(len(dW2[0])):
                        G[q + "W2"][i][j] += dW2[i][j]
                for j in range(d):
                    G[q + "b2"][j] += g_after[t][j]
                dact.append(dact_t)
            dh2 = []
            for t in range(T):
                dz = [dact[t][i] if c["f1"][t][i] > 0 else 0.0 for i in range(4 * d)]
                dW1, dh2t = self._mv_bwd_full(P[q + "W1"], c["h2"][t], dz)
                for i in range(len(dW1)):
                    for j in range(len(dW1[0])):
                        G[q + "W1"][i][j] += dW1[i][j]
                for j in range(4 * d):
                    G[q + "b1"][j] += dz[j]
                dh2.append(dh2t)
            for t in range(T):
                g_, dg, db = self.ln_bwd(dh2[t], c["ln2c"][t])
                for i in range(d):
                    g_after[t][i] += g_[i]
                    G[q + "ln2_g"][i] += dg[i]; G[q + "ln2_b"][i] += db[i]
            # attention branch
            dattn = []
            for t in range(T):
                dWo, datt = self._mv_bwd_full(P[q + "Wo"], c["attn"][t], g_after[t])
                for i in range(len(dWo)):
                    for j in range(len(dWo[0])):
                        G[q + "Wo"][i][j] += dWo[i][j]
                dattn.append(datt)
            dQ = [[0.0] * d for _ in range(T)]
            dK = [[0.0] * d for _ in range(T)]
            dV = [[0.0] * d for _ in range(T)]
            drel = [0.0] * (self.n_rel if self.kind == "relative" else 0)
            for t in range(T):
                w_t = c["ws"][t]
                dw = [sum(dattn[t][i] * c["V"][s][i] for i in range(d)) for s in range(t + 1)]
                for s in range(t + 1):
                    for i in range(d):
                        dV[s][i] += w_t[s] * dattn[t][i]
                sdot = sum(w_t[s] * dw[s] for s in range(t + 1))
                for s in range(t + 1):
                    ds = w_t[s] * (dw[s] - sdot) * inv_sq
                    if self.kind == "relative":
                        drel[(s - t) + (self.ctx - 1)] += w_t[s] * (dw[s] - sdot)
                    if ds:
                        for i in range(d):
                            dQ[t][i] += ds * c["K"][s][i]
                            dK[s][i] += ds * c["Q"][t][i]
            if self.kind == "relative":
                for i in range(self.n_rel):
                    G["rel"][i] += drel[i]
            if self.kind == "rope":
                dQ = [self._apply_rope_bwd(dQ[t], t) for t in range(T)]
                dK = [self._apply_rope_bwd(dK[t], t) for t in range(T)]
            dhid = [[0.0] * d for _ in range(T)]
            for t in range(T):
                for nm, dproj in (("Wq", dQ), ("Wk", dK), ("Wv", dV)):
                    dW, dhh = self._mv_bwd_full(P[q + nm], c["h"][t], dproj[t])
                    for i in range(len(dW)):
                        for j in range(len(dW[0])):
                            G[q + nm][i][j] += dW[i][j]
                    for j in range(d):
                        dhid[t][j] += dhh[j]
            for t in range(T):
                g_, dg, db = self.ln_bwd(dhid[t], c["ln1c"][t])
                for i in range(d):
                    dx[t][i] = g_after[t][i] + g_[i]
                    G[q + "ln1_g"][i] += dg[i]; G[q + "ln1_b"][i] += db[i]
        for t in range(T):
            tk = cache["toks"][t]
            for i in range(d):
                G["tok"][tk][i] += dx[t][i]
                if self.kind == "absolute":
                    G["pos"][t][i] += dx[t][i]
        return loss

    def predict(self, toks):
        logits, _ = self.forward(toks)
        return logits[-1]


def train(model, data, steps, lr, seed, mask="answer", batch=32, clip=1.0):
    rng = random.Random(seed)
    mom = {k: Var._zeros(v) for k, v in model.P.items()}
    for _ in range(steps):
        model.zero_grad()
        for _ in range(batch):
            seq, tgt = data[rng.randrange(len(data))]
            tg = seq[1:] + [tgt]
            T = len(seq)
            w = [0.0] * (T - 1) + [float(T)] if mask == "answer" else [1.0] * T
            model.loss_and_backward(seq, tg, weights=w, scale=1.0 / batch)
        # global-norm clip
        tot = 0.0
        for k in model.G:
            gv = model.G[k]
            if gv and isinstance(gv[0], list):
                for row in gv:
                    for v in row:
                        tot += v * v
            else:
                for v in gv:
                    tot += v * v
        gn = math.sqrt(tot)
        gs = min(1.0, clip / gn) if gn > 0 else 1.0
        for k in model.P:
            pv, gv, mv = model.P[k], model.G[k], mom[k]
            if pv and isinstance(pv[0], list):
                for i in range(len(pv)):
                    for j in range(len(pv[0])):
                        mv[i][j] = 0.9 * mv[i][j] + gv[i][j] * gs
                        pv[i][j] -= lr * mv[i][j]
            else:
                for i in range(len(pv)):
                    mv[i] = 0.9 * mv[i] + gv[i] * gs
                    pv[i] -= lr * mv[i]
    return model


def accuracy(model, data):
    ok = 0
    for seq, tgt in data:
        lg = model.predict(seq)
        ok += (max(range(len(lg)), key=lambda j: lg[j]) == tgt)
    return ok / len(data)

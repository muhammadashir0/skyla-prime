"""M23 §7: does head count unlock retrieval?

A self-contained multi-head decoder written only for this experiment (no repo change yet).
Everything else is held identical to the repo model: pre-norm, GELU-free ReLU FFN, learned
positional embeddings added at the input, single Wqkv, SGD+momentum, same lr, same data,
same number of parameters to within 1.5% so the comparison is not a capacity comparison.

If multi-head reaches high accuracy while single-head stays at chance on the SAME task,
head count is a demonstrated structural limitation and the minimal correction is known.
If it does not, head count is not the blocker and the recommendation must say so.
"""
import sys, math, json, random, statistics, time
sys.path.insert(0, "/home/user/skyla-prime")

V, SEP = 512, 259
KEYS, VALS = list(range(100, 104)), list(range(200, 204))

def gen(n, seed):
    rng = random.Random(seed); out = []
    for _ in range(n):
        ks = rng.sample(KEYS, 2); vs = [rng.choice(VALS) for _ in range(2)]
        pr = list(zip(ks, vs)); rng.shuffle(pr)
        seq = [t for p in pr for t in p] + [SEP]
        qi = rng.randrange(2); out.append((seq + [pr[qi][0]], pr[qi][1]))
    return out

class MH:
    """Minimal multi-head decoder with explicit backward."""
    def __init__(self, d=64, L=2, H=4, ctx=6, V=512, seed=1, res_scale=None):
        self.d, self.L, self.H, self.ctx, self.V = d, L, H, ctx, V
        self.dh = d // H
        rng = random.Random(seed)
        s = 0.02
        rs = 1.0 / math.sqrt(2 * L) if res_scale is None else res_scale
        def g(r, c, sc=s): return [[rng.gauss(0, sc) for _ in range(c)] for _ in range(r)]
        self.p = {
            "tok": g(V, d), "pos": g(ctx, d),
            "lnf_g": [1.0]*d, "lnf_b": [0.0]*d,
            "Wh": g(V, d), "bh": [0.0]*V,
        }
        for l in range(L):
            q = f"l{l}."
            self.p[q+"ln1_g"] = [1.0]*d; self.p[q+"ln1_b"] = [0.0]*d
            self.p[q+"Wq"] = g(d, d); self.p[q+"bq"] = [0.0]*d
            self.p[q+"Wk"] = g(d, d); self.p[q+"bk"] = [0.0]*d
            self.p[q+"Wv"] = g(d, d); self.p[q+"bv"] = [0.0]*d
            self.p[q+"Wo"] = g(d, d, s*rs); self.p[q+"bo"] = [0.0]*d
            self.p[q+"ln2_g"] = [1.0]*d; self.p[q+"ln2_b"] = [0.0]*d
            self.p[q+"W1"] = g(4*d, d); self.p[q+"b1"] = [0.0]*(4*d)
            self.p[q+"W2"] = g(d, 4*d, s*rs); self.p[q+"b2"] = [0.0]*d
        self.g = {k: self._zeros(v) for k, v in self.p.items()}
        self.mom = {k: self._zeros(v) for k, v in self.p.items()}

    @staticmethod
    def _zeros(x):
        if x and isinstance(x[0], list): return [[0.0]*len(r) for r in x]
        return [0.0]*len(x)

    def zero_grad(self):
        for k in self.g: self.g[k] = self._zeros(self.p[k])

    def n_params(self):
        n = 0
        for v in self.p.values():
            n += len(v) if not (v and isinstance(v[0], list)) else len(v)*len(v[0])
        return n

    @staticmethod
    def mv(W, x):
        return [sum(w*v for w, v in zip(row, x)) for row in W]

    @staticmethod
    def mv_bwd(W, x, dy):
        """Returns (dW, dx)."""
        dW = [[dy[i]*x[j] for j in range(len(x))] for i in range(len(dy))]
        dx = [sum(W[i][j]*dy[i] for i in range(len(dy))) for j in range(len(x))]
        return dW, dx

    def ln(self, x, g, b):
        n = len(x); mu = sum(x)/n
        var = sum((v-mu)**2 for v in x)/n
        inv = 1.0/math.sqrt(var+1e-5)
        xh = [(v-mu)*inv for v in x]
        return [a*g[i]+b[i] for i, a in enumerate(xh)], (xh, inv, g)

    @staticmethod
    def ln_bwd(dy, cache):
        xh, inv, g = cache
        n = len(dy)
        dg = [dy[i]*xh[i] for i in range(n)]
        db = list(dy)
        dxh = [dy[i]*g[i] for i in range(n)]
        s1 = sum(dxh); s2 = sum(dxh[i]*xh[i] for i in range(n))
        dx = [(n*dxh[i]-s1-xh[i]*s2)*inv/n for i in range(n)]
        return dx, dg, db

    def forward(self, toks):
        P, T, d, H, dh = self.p, len(toks), self.d, self.H, self.dh
        inv_sq = 1.0/math.sqrt(dh)
        x = [[a+b for a, b in zip(P["tok"][toks[t]], P["pos"][t])] for t in range(T)]
        caches = []
        for l in range(self.L):
            q = f"l{l}."
            h = []; ln1c = []
            for t in range(T):
                y, c = self.ln(x[t], P[q+"ln1_g"], P[q+"ln1_b"]); h.append(y); ln1c.append(c)
            Q = []; K = []; Vv = []
            for t in range(T):
                Q.append([a+b for a, b in zip(self.mv(P[q+"Wq"], h[t]), P[q+"bq"])])
                K.append([a+b for a, b in zip(self.mv(P[q+"Wk"], h[t]), P[q+"bk"])])
                Vv.append([a+b for a, b in zip(self.mv(P[q+"Wv"], h[t]), P[q+"bv"])])
            # per head attention
            attn = []; ws = []
            for t in range(T):
                rowsT = []
                for hh in range(H):
                    sl = slice(hh*dh, (hh+1)*dh)
                    sc = [sum(a*b for a, b in zip(Q[t][sl], K[s][sl]))*inv_sq for s in range(t+1)]
                    mx = max(sc); e = [math.exp(v-mx) for v in sc]; sm = sum(e)
                    rowsT.append([v/sm for v in e])
                ws.append(rowsT)
                out = [0.0]*d
                for hh in range(H):
                    sl = slice(hh*dh, (hh+1)*dh)
                    w = rowsT[hh]
                    for s in range(t+1):
                        for i in range(dh):
                            out[hh*dh+i] += w[s]*Vv[s][hh*dh+i]
                attn.append(out)
            proj = []
            for t in range(T):
                o = [a+b for a, b in zip(self.mv(P[q+"Wo"], attn[t]), P[q+"bo"])]
                proj.append(o)
            x = [[a+b for a, b in zip(x[t], proj[t])] for t in range(T)]
            x_after = [r[:] for r in x]
            h2 = []; ln2c = []
            for t in range(T):
                y, c = self.ln(x[t], P[q+"ln2_g"], P[q+"ln2_b"]); h2.append(y); ln2c.append(c)
            f1 = []; act = []
            for t in range(T):
                z = [a+b for a, b in zip(self.mv(P[q+"W1"], h2[t]), P[q+"b1"])]
                f1.append(z); act.append([v if v > 0 else 0.0 for v in z])
            f2 = []
            for t in range(T):
                f2.append([a+b for a, b in zip(self.mv(P[q+"W2"], act[t]), P[q+"b2"])])
            x = [[a+b for a, b in zip(x[t], f2[t])] for t in range(T)]
            caches.append(dict(h=h, ln1c=ln1c, Q=Q, K=K, V=Vv, ws=ws, attn=attn,
                               x_after=x_after, h2=h2, ln2c=ln2c, f1=f1, act=act, f2=f2))
        hf = []; lnfc = []
        for t in range(T):
            y, c = self.ln(x[t], P["lnf_g"], P["lnf_b"]); hf.append(y); lnfc.append(c)
        logits = []
        for t in range(T):
            lg = [a+b for a, b in zip(self.mv(P["Wh"], hf[t]), P["bh"])]
            logits.append(lg)
        return logits, dict(caches=caches, hf=hf, lnfc=lnfc, x=x, T=T, toks=toks)

    def loss_and_backward(self, toks, tgts, scale=1.0):
        logits, cache = self.forward(toks)
        T = len(toks); d = self.d; H = self.H; dh = self.dh
        loss = 0.0; dlogits = []
        for t in range(T):
            lg = logits[t]; mx = max(lg)
            e = [math.exp(v-mx) for v in lg]; s = sum(e)
            p = [v/s for v in e]
            loss += -math.log(max(p[tgts[t]], 1e-12))
            row = p[:]; row[tgts[t]] -= 1.0
            dlogits.append([v*scale/T for v in row])
        loss /= T
        P, G = self.p, self.g
        # head
        for t in range(T):
            dW, dx = self.mv_bwd(P["Wh"], cache["hf"][t], dlogits[t])
            for i in range(len(dW)):
                for j in range(len(dW[0])):
                    G["Wh"][i][j] += dW[i][j]
            for j in range(len(dx)): G["bh"][j] += dlogits[t][j]
        dhf = []
        for t in range(T):
            _, dx = self.mv_bwd(P["Wh"], cache["hf"][t], dlogits[t])
            dhf.append(dx)
        dx = [[0.0]*d for _ in range(T)]
        for t in range(T):
            g_, dg, db = self.ln_bwd(dhf[t], cache["lnfc"][t])
            for i in range(d): dx[t][i] += g_[i]; G["lnf_g"][i] += dg[i]; G["lnf_b"][i] += db[i]
        inv_sq = 1.0/math.sqrt(dh)
        for l in reversed(range(self.L)):
            q = f"l{l}."; c = cache["caches"][l]
            # g_after = dL/d(x_after_attn). Starts as the incoming residual gradient,
            # then receives the LayerNorm-2 branch contribution. The identity path and the
            # FFN branch both flow through x_after_attn, so they must be SUMMED here --
            # initialising this accumulator to zero (my first version) silently dropped
            # the shortcut path, which the gradient check caught.
            g_after = [dx[t][:] for t in range(T)]

            # ---- FFN branch: x_out = x_after + W2 relu(W1 ln2(x_after) + b1) + b2
            dact = []
            for t in range(T):
                dW2, dact_t = self.mv_bwd(P[q+"W2"], c["act"][t], g_after[t])
                for i in range(len(dW2)):
                    for j in range(len(dW2[0])): G[q+"W2"][i][j] += dW2[i][j]
                for j in range(len(g_after[t])): G[q+"b2"][j] += g_after[t][j]
                dact.append(dact_t)
            dh2 = []
            for t in range(T):
                dz = [dact[t][i] if c["f1"][t][i] > 0 else 0.0 for i in range(4*d)]
                dW1, dh2t = self.mv_bwd(P[q+"W1"], c["h2"][t], dz)
                for i in range(len(dW1)):
                    for j in range(len(dW1[0])): G[q+"W1"][i][j] += dW1[i][j]
                for j in range(len(dz)): G[q+"b1"][j] += dz[j]
                dh2.append(dh2t)
            for t in range(T):
                g_, dg, db = self.ln_bwd(dh2[t], c["ln2c"][t])
                for i in range(d):
                    g_after[t][i] += g_[i]
                    G[q+"ln2_g"][i] += dg[i]; G[q+"ln2_b"][i] += db[i]

            # ---- attention branch: x_after = x_in + Wo attn(ln1(x_in)) + bo
            dattn = []
            for t in range(T):
                dWo, datt = self.mv_bwd(P[q+"Wo"], c["attn"][t], g_after[t])
                for i in range(len(dWo)):
                    for j in range(len(dWo[0])): G[q+"Wo"][i][j] += dWo[i][j]
                for j in range(len(g_after[t])): G[q+"bo"][j] += g_after[t][j]
                dattn.append(datt)
            dQ = [[0.0]*d for _ in range(T)]; dK = [[0.0]*d for _ in range(T)]
            dV = [[0.0]*d for _ in range(T)]
            for t in range(T):
                for hh in range(H):
                    base = hh*dh
                    w = c["ws"][t][hh]
                    dw = [sum(dattn[t][base+i]*c["V"][s][base+i] for i in range(dh))
                          for s in range(t+1)]
                    for s in range(t+1):
                        for i in range(dh):
                            dV[s][base+i] += w[s]*dattn[t][base+i]
                    sdot = sum(w[s]*dw[s] for s in range(t+1))
                    for s in range(t+1):
                        ds = w[s]*(dw[s]-sdot)*inv_sq
                        if ds:
                            for i in range(dh):
                                dQ[t][base+i] += ds*c["K"][s][base+i]
                                dK[s][base+i] += ds*c["Q"][t][base+i]
            dhid = [[0.0]*d for _ in range(T)]
            for t in range(T):
                for nm, dproj, bname in (("Wq", dQ, "bq"), ("Wk", dK, "bk"), ("Wv", dV, "bv")):
                    dW, dhh = self.mv_bwd(P[q+nm], c["h"][t], dproj[t])
                    for i in range(len(dW)):
                        for j in range(len(dW[0])): G[q+nm][i][j] += dW[i][j]
                    for j in range(len(dproj[t])): G[q+bname][j] += dproj[t][j]
                    for j in range(len(dhh)): dhid[t][j] += dhh[j]
            # x_in grad = identity path (g_after) + LayerNorm-1 branch
            for t in range(T):
                g_, dg, db = self.ln_bwd(dhid[t], c["ln1c"][t])
                for i in range(d):
                    dx[t][i] = g_after[t][i] + g_[i]
                    G[q+"ln1_g"][i] += dg[i]; G[q+"ln1_b"][i] += db[i]
        for t in range(T):
            tok = cache["toks"][t]
            for i in range(d):
                G["tok"][tok][i] += dx[t][i]
                G["pos"][t][i] += dx[t][i]
        return loss

    def step(self, lr):
        for k in self.p:
            pv, gv = self.p[k], self.g[k]
            if pv and isinstance(pv[0], list):
                for i in range(len(pv)):
                    for j in range(len(pv[0])):
                        self.mom[k][i][j] = 0.9*self.mom[k][i][j] + gv[i][j]
                        pv[i][j] -= lr*self.mom[k][i][j]
            else:
                for i in range(len(pv)):
                    self.mom[k][i] = 0.9*self.mom[k][i] + gv[i]
                    pv[i] -= lr*self.mom[k][i]

    def predict(self, toks):
        logits, _ = self.forward(toks)
        return logits[-1]

def train(model, data, steps, lr, seed, batch=32):
    rng = random.Random(seed); t0 = time.perf_counter()
    for _ in range(steps):
        model.zero_grad()
        for _ in range(batch):
            seq, tgt = data[rng.randrange(len(data))]
            model.loss_and_backward(seq, seq[1:] + [tgt], scale=1.0/batch)
        gn = math.sqrt(sum(v*v for k in model.g for row in
                             (model.g[k] if isinstance(model.g[k][0], list) else [model.g[k]])
                             for v in row))
        gs = min(1.0, 1.0/gn) if gn > 0 else 1.0
        # scale gradients by clipping factor, then step
        if gs != 1.0:
            for k in model.g:
                gv = model.g[k]
                if gv and isinstance(gv[0], list):
                    for i in range(len(gv)):
                        for j in range(len(gv[0])): gv[i][j] *= gs
                else:
                    for i in range(len(gv)): gv[i] *= gs
        model.step(lr)
    return time.perf_counter() - t0

if __name__ == "__main__":
    tr, te = gen(1000, 10), gen(300, 777)
    print("retrieval, 4 keys, 2 pairs, chance 0.50")
    print("GUARD: multi-head must first pass the control task, else it proves nothing")
    # control: constant answer
    def gen_ctl(n, seed):
        rng = random.Random(seed); out = []
        for _ in range(n):
            ks = rng.sample(KEYS, 2); vs = [rng.choice(VALS) for _ in range(2)]
            pr = list(zip(ks, vs)); rng.shuffle(pr)
            seq = [t for p in pr for t in p] + [SEP]
            out.append((seq + [pr[0][0]], 300))
        return out
    ctl_tr, ctl_te = gen_ctl(400, 1), gen_ctl(100, 2)
    m = MH(H=4); train(m, ctl_tr, 400, 0.05, 1, batch=16)
    ok = sum(1 for s, t in ctl_te if max(range(V), key=lambda j: m.predict(s)[j]) == t)
    print(f"  control (constant answer): {ok/len(ctl_te):.3f}  <- must be ~1.0")
    out = []
    for H in (1, 2, 4, 8):
        m = MH(H=H); dt = train(m, tr, 2500, 0.05, 1)
        ok = sum(1 for s, t in te if max(range(V), key=lambda j: m.predict(s)[j]) == t)
        out.append({"H": H, "acc": ok/len(te), "params": m.n_params(), "s": round(dt, 1)})
        print(f"  heads={H}: acc {ok/len(te):.3f}  params {m.n_params():,}  ({dt:.0f}s)")
    json.dump(out, open("/tmp/m23/multihead.json", "w"), indent=1)

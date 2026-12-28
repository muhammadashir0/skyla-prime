/* SKYLA native transformer kernel — forward and backward, from scratch.
 *
 * This is SKYLA's own implementation, a direct translation of
 * `skyla/native/model.py`, which remains the reference and the authority on what
 * the mathematics is. No third-party numerical library is used: no BLAS, no
 * LAPACK, no vendor kernels. The only external facility is the C compiler and
 * OpenMP's work-sharing pragma, which are part of the ordinary toolchain rather
 * than code we did not write.
 *
 * Why this exists
 * ---------------
 * The pure-Python model trains at 37 tokens/second. M14 spent 4.6 hours to see
 * 614,400 tokens, which is 0.29 of an epoch. At that rate no experiment can
 * separate "too small" from "too little exposure", because every arm is equally
 * starved. Translating the same arithmetic to C recovers roughly two orders of
 * magnitude without changing the mathematics, which is what makes M15's
 * hypotheses separable at all.
 *
 * Correctness contract
 * --------------------
 * `tests/native/test_native_c_kernel.py` checks this kernel against the Python
 * reference: identical logits, identical loss, and parameter gradients agreeing
 * to ~1e-9 relative. Summation order differs from Python's `math.fsum` (which is
 * exact), so bit-equality is not expected and is not asserted. If that test
 * fails, the kernel is wrong and must not be used to train.
 *
 * Layout
 * ------
 * All tensors are flat row-major `double` arrays. Every parameter lives in one
 * contiguous vector so a checkpoint is a single write. The parameter order is
 * fixed by `setup_offsets()` and mirrored by `PARAM_SPEC` in
 * `skyla/native/kernel.py`; a test asserts the two agree on every offset.
 */
#include <stdlib.h>
#include <string.h>
#include <math.h>

#ifdef _OPENMP
#include <omp.h>
#endif

#define LN_EPS 1e-5
#define MAX_LAYERS 64

enum {
    PL_LN1_G, PL_LN1_B, PL_WQKV, PL_BQKV, PL_WOUT, PL_BOUT,
    PL_LN2_G, PL_LN2_B, PL_W1, PL_B1, PL_W2, PL_B2, PL_NTENSORS
};

/* M24: positional schemes.
 *
 * M23 found the trained model's output does not depend on the query, and that position
 * dominated token identity in key space (same token at two positions: cosine -0.063).
 * These are the four schemes the M24 brief asks to compare, behind one flag so that a
 * paired comparison differs in exactly one thing.
 */
enum { POS_ABSOLUTE = 0, POS_NONE = 1, POS_RELATIVE = 2, POS_ROPE = 3 };

typedef struct {
    int V, d, L, T;
    int pos_kind;      /* POS_* */
    int n_rel;         /* POS_RELATIVE: number of distinct relative offsets */
    int off_rel;       /* POS_RELATIVE: offset of the learned bias vector */
    int n_params;

    int off_tok, off_pos, off_lnf_g, off_lnf_b, off_Whead, off_bhead;
    int off_l[MAX_LAYERS][PL_NTENSORS];

    /* Per-position. */
    double *x;        /* residual stream, live                                  */
    double *hf;       /* final-norm output                                      */
    double *logits;
    double *probs;
    double *dlogits;
    double *dx;       /* dL/d(residual) as it flows backwards                    */
    double *dxres;    /* residual-path copy                                     */
    double *dxn;      /* norm-path contribution                                 */
    double *dhf;
    double *fhat;     /* final LayerNorm xhat cache                             */
    double *finv;     /* final LayerNorm inverse-std cache                      */

    /* Per-layer caches: L blocks each. */
    double *h, *h2, *f1, *act, *attn_out, *q, *k, *v;
    double *xhat1, *inv1, *xhat2, *inv2, *attn_w;

    /* Per-layer gradient buffers: L blocks each. */
    double *dh, *dh2, *dproj, *dact, *df1, *dq, *dk, *dv;
    double *dqkv;     /* L blocks of T*3d: dq | dk | dv concatenated */

    /* Single-sequence scratch. */
    double *sc;

    /* Per-thread scratch, sized exactly. An oversized fixed buffer (4096 doubles
     * = 32 KB, which is what this replaced) is touched once per position and
     * costs cache traffic out of all proportion to the arithmetic it holds. */
    int nthreads;
    double **thr3, **thr4, **thrd;
} Model;

static inline int thr_id(void) {
#ifdef _OPENMP
    return omp_get_thread_num();
#else
    return 0;
#endif
}

static double *zalloc(long n) {
    if (n <= 0) n = 1;
    return (double *)calloc((size_t)n, sizeof(double));
}

static void setup_offsets(Model *m) {
    int V = m->V, d = m->d, L = m->L, T = m->T;
    int c = 0;
#define TAKE(dst, count) do { (dst) = c; c += (count); } while (0)
    TAKE(m->off_tok, V * d);
    if (m->pos_kind == POS_RELATIVE) {
        m->n_rel = 2 * T - 1;
        TAKE(m->off_rel, m->n_rel);
        m->off_pos = m->off_rel;          /* no absolute table at all */
    } else if (m->pos_kind == POS_NONE || m->pos_kind == POS_ROPE) {
        m->off_pos = c;                   /* placeholder, zero params */
        m->n_rel = 0;
    } else {
        TAKE(m->off_pos, T * d);
        m->n_rel = 0;
    }
    TAKE(m->off_lnf_g, d);
    TAKE(m->off_lnf_b, d);
    TAKE(m->off_Whead, V * d);
    TAKE(m->off_bhead, V);
    for (int l = 0; l < L; l++) {
        TAKE(m->off_l[l][PL_LN1_G], d);
        TAKE(m->off_l[l][PL_LN1_B], d);
        TAKE(m->off_l[l][PL_WQKV], 3 * d * d);
        TAKE(m->off_l[l][PL_BQKV], 3 * d);
        TAKE(m->off_l[l][PL_WOUT], d * d);
        TAKE(m->off_l[l][PL_BOUT], d);
        TAKE(m->off_l[l][PL_LN2_G], d);
        TAKE(m->off_l[l][PL_LN2_B], d);
        TAKE(m->off_l[l][PL_W1], 4 * d * d);
        TAKE(m->off_l[l][PL_B1], 4 * d);
        TAKE(m->off_l[l][PL_W2], 4 * d * d);
        TAKE(m->off_l[l][PL_B2], d);
    }
#undef TAKE
    m->n_params = c;
}

Model *nlp_create_pos(int V, int d, int L, int T, int pos_kind) {
    if (V <= 0 || d <= 0 || L <= 0 || T <= 0 || L > MAX_LAYERS) return NULL;
    if (pos_kind < POS_ABSOLUTE || pos_kind > POS_ROPE) return NULL;
    Model *m = (Model *)calloc(1, sizeof(Model));
    if (!m) return NULL;
    m->V = V; m->d = d; m->L = L; m->T = T; m->pos_kind = pos_kind;
    setup_offsets(m);

    long Td = (long)T * d, TV = (long)T * V, LTd = (long)L * T * d;
    long LT4 = (long)L * T * 4 * d;

    m->x = zalloc(Td); m->hf = zalloc(Td);
    m->logits = zalloc(TV); m->probs = zalloc(TV); m->dlogits = zalloc(TV);
    m->dx = zalloc(Td); m->dxres = zalloc(Td); m->dxn = zalloc(Td);
    m->dhf = zalloc(Td); m->fhat = zalloc(Td); m->finv = zalloc(T);

    m->h = zalloc(LTd); m->h2 = zalloc(LTd);
    m->f1 = zalloc(LT4); m->act = zalloc(LT4);
    m->attn_out = zalloc(LTd); m->q = zalloc(LTd); m->k = zalloc(LTd);
    m->v = zalloc(LTd);
    m->xhat1 = zalloc(LTd); m->inv1 = zalloc((long)L * T);
    m->xhat2 = zalloc(LTd); m->inv2 = zalloc((long)L * T);
    m->attn_w = zalloc((long)L * T * T);

    m->dh = zalloc(LTd); m->dh2 = zalloc(LTd); m->dproj = zalloc(LTd);
    m->dact = zalloc(LT4); m->df1 = zalloc(LT4);
    m->dq = zalloc(LTd); m->dk = zalloc(LTd); m->dv = zalloc(LTd);
    m->dqkv = zalloc((long)L * T * 3 * d);

    m->sc = zalloc(T);

    m->nthreads = 1;
#ifdef _OPENMP
    m->nthreads = omp_get_max_threads();
#endif
    if (m->nthreads < 1) m->nthreads = 1;
    m->thr3 = (double **)calloc(m->nthreads, sizeof(double *));
    m->thr4 = (double **)calloc(m->nthreads, sizeof(double *));
    m->thrd = (double **)calloc(m->nthreads, sizeof(double *));
    for (int i = 0; i < m->nthreads; i++) {
        m->thr3[i] = zalloc(3L * d);
        m->thr4[i] = zalloc(4L * d);
        m->thrd[i] = zalloc(d);
    }
    return m;
}

void nlp_destroy(Model *m) {
    if (!m) return;
#define F(x) free(m->x)
    F(x); F(hf); F(logits); F(probs); F(dlogits);
    F(dx); F(dxres); F(dxn); F(dhf); F(fhat); F(finv);
    F(h); F(h2); F(f1); F(act); F(attn_out); F(q); F(k); F(v);
    F(xhat1); F(inv1); F(xhat2); F(inv2); F(attn_w);
    F(dh); F(dh2); F(dproj); F(dact); F(df1); F(dq); F(dk); F(dv); F(dqkv);
    F(sc);
    if (m->thr3) { for (int i = 0; i < m->nthreads; i++) { free(m->thr3[i]); free(m->thr4[i]); free(m->thrd[i]); } free(m->thr3); free(m->thr4); free(m->thrd); }
#undef F
    free(m);
}

int nlp_num_params(Model *m) { return m->n_params; }
int nlp_ctx(Model *m) { return m->T; }
int nlp_d_model(Model *m) { return m->d; }
int nlp_n_layer(Model *m) { return m->L; }

/* which: 0..5 for global tensors, 100+tensor for per-layer. layer: -1 if n/a. */
int nlp_param_offset(Model *m, int which, int layer) {
    switch (which) {
        case 0: return m->off_tok;
        case 1: return m->off_pos;
        case 2: return m->off_lnf_g;
        case 3: return m->off_lnf_b;
        case 4: return m->off_Whead;
        case 5: return m->off_bhead;
        default: break;
    }
    if (which >= 100 && which < 100 + PL_NTENSORS &&
        layer >= 0 && layer < m->L) {
        return m->off_l[layer][which - 100];
    }
    return -1;
}

/* ---------------------------------------------------------------- primitives */
static inline void matvec(const double *W, const double *b, const double *x,
                          double *y, int rows, int cols) {
    for (int o = 0; o < rows; o++) {
        const double *row = W + (long)o * cols;
        double s = 0.0;
        for (int i = 0; i < cols; i++) s += row[i] * x[i];
        y[o] = b ? s + b[o] : s;
    }
}

/* Y[t] = W X[t] + b */
static void matvec_batch(const double *W, const double *b, const double *X,
                         double *Y, int T, int rows, int cols) {
    #pragma omp parallel for schedule(static)
    for (int t = 0; t < T; t++)
        matvec(W, b, X + (long)t * cols, Y + (long)t * rows, rows, cols);
}

/* dX[t] = W^T G[t] */
static void matvec_bwd(const double *W, const double *G, double *dX,
                       int T, int rows, int cols) {
    #pragma omp parallel for schedule(static)
    for (int t = 0; t < T; t++) {
        const double *g = G + (long)t * rows;
        double *dx = dX + (long)t * cols;
        for (int i = 0; i < cols; i++) dx[i] = 0.0;
        for (int o = 0; o < rows; o++) {
            double go = g[o];
            if (go == 0.0) continue;
            const double *row = W + (long)o * cols;
            for (int i = 0; i < cols; i++) dx[i] += go * row[i];
        }
    }
}

/* grad_W[o][i] += sum_t G[t][o] X[t][i];  grad_b[o] += sum_t G[t][o].
 * Parallel over output rows: each (o,i) is written by exactly one thread. */
static void grad_matvec(double *grad_W, double *grad_b, const double *G,
                        const double *X, int T, int rows, int cols) {
    #pragma omp parallel for schedule(static)
    for (int o = 0; o < rows; o++) {
        double *grow = grad_W + (long)o * cols;
        for (int i = 0; i < cols; i++) grow[i] = 0.0;
        double bs = 0.0;
        for (int t = 0; t < T; t++) {
            double g = G[(long)t * rows + o];
            if (g == 0.0) continue;
            bs += g;
            const double *x = X + (long)t * cols;
            for (int i = 0; i < cols; i++) grow[i] += g * x[i];
        }
        grad_b[o] += bs;
    }
}

static void ln_fwd(const double *x, const double *g, const double *b,
                   double *y, double *xhat, double *inv, int n) {
    double mean = 0.0;
    for (int i = 0; i < n; i++) mean += x[i];
    mean /= n;
    double var = 0.0;
    for (int i = 0; i < n; i++) { double dv = x[i] - mean; var += dv * dv; }
    var /= n;
    double invs = 1.0 / sqrt(var + LN_EPS);
    for (int i = 0; i < n; i++) {
        double xh = (x[i] - mean) * invs;
        xhat[i] = xh;
        y[i] = xh * g[i] + b[i];
    }
    *inv = invs;
}

/* dy -> dx (+= into dx), and accumulate dg, db. Mirrors layer_norm_backward. */
static void ln_bwd(const double *dy, const double *xhat, double inv,
                   const double *g, double *dx, double *dg, double *db, int n) {
    double s1 = 0.0, s2 = 0.0;
    for (int i = 0; i < n; i++) {
        dg[i] += dy[i] * xhat[i];
        db[i] += dy[i];
    }
    /* dxhat needs a scratch; recompute on the fly in two passes. */
    for (int i = 0; i < n; i++) {
        double dxh = dy[i] * g[i];
        s1 += dxh;
        s2 += dxh * xhat[i];
    }
    double k = inv / n;
    for (int i = 0; i < n; i++) {
        double dxh = dy[i] * g[i];
        dx[i] += (n * dxh - s1 - xhat[i] * s2) * k;
    }
}

static inline void softmax_inplace(double *z, int n) {
    double mx = z[0];
    for (int i = 1; i < n; i++) if (z[i] > mx) mx = z[i];
    double sum = 0.0;
    for (int i = 0; i < n; i++) { z[i] = exp(z[i] - mx); sum += z[i]; }
    double inv = 1.0 / sum;
    for (int i = 0; i < n; i++) z[i] *= inv;
}

/* M24: rotary position embedding, applied to q and k (not to the residual stream).
 * Rotates each adjacent pair (2i, 2i+1) by pos * theta_i with theta_i = 10000^(-2i/d).
 * exp/cos/sin of small angles are cheap relative to the matvecs, and correctness matters
 * more than the constant here. */
static void rope_apply(double *vec, int d, int pos) {
    for (int i = 0; i < d / 2; i++) {
        double theta = pow(10000.0, -2.0 * i / (double)d);
        double ang = pos * theta;
        double c = cos(ang), s = sin(ang);
        double a = vec[2 * i], b = vec[2 * i + 1];
        vec[2 * i]     = a * c - b * s;
        vec[2 * i + 1] = a * s + b * c;
    }
}

/* Transpose of rope_apply, for the backward pass. */
static void rope_apply_t(double *vec, int d, int pos) {
    for (int i = 0; i < d / 2; i++) {
        double theta = pow(10000.0, -2.0 * i / (double)d);
        double ang = pos * theta;
        double c = cos(ang), s = sin(ang);
        double a = vec[2 * i], b = vec[2 * i + 1];
        vec[2 * i]     = a * c + b * s;
        vec[2 * i + 1] = -a * s + b * c;
    }
}

static double m22_weighted_loss(Model *m, const int *targets, int T, const double *w);
double m22_backward_weighted(Model *m, const double *P, double *grad, const int *toks,
                             int T, const int *targets, double scale, const double *w);

/* ----------------------------------------------------------------- forward */
double nlp_forward(Model *m, const double *P, const int *toks, int T,
                   double *logits_out, const int *targets) {
    const int V = m->V, d = m->d, L = m->L;
    const double inv_sqrt_d = 1.0 / sqrt((double)d);
    if (T > m->T) return -1.0;

    const double *tok_emb = P + m->off_tok;
    const double *pos_emb = P + m->off_pos;

    for (int t = 0; t < T; t++) {
        const double *te = tok_emb + (long)toks[t] * d;
        double *xo = m->x + (long)t * d;
        if (m->pos_kind == POS_ABSOLUTE) {
            const double *pe = pos_emb + (long)t * d;
            for (int i = 0; i < d; i++) xo[i] = te[i] + pe[i];
        } else {
            /* NONE, RELATIVE and ROPE carry no input position vector. */
            for (int i = 0; i < d; i++) xo[i] = te[i];
        }
    }

    for (int l = 0; l < L; l++) {
        const double *ln1_g = P + m->off_l[l][PL_LN1_G];
        const double *ln1_b = P + m->off_l[l][PL_LN1_B];
        const double *Wqkv  = P + m->off_l[l][PL_WQKV];
        const double *bqkv  = P + m->off_l[l][PL_BQKV];
        const double *Wout  = P + m->off_l[l][PL_WOUT];
        const double *bout  = P + m->off_l[l][PL_BOUT];
        const double *ln2_g = P + m->off_l[l][PL_LN2_G];
        const double *ln2_b = P + m->off_l[l][PL_LN2_B];
        const double *W1    = P + m->off_l[l][PL_W1];
        const double *b1    = P + m->off_l[l][PL_B1];
        const double *W2    = P + m->off_l[l][PL_W2];
        const double *b2    = P + m->off_l[l][PL_B2];

        double *h        = m->h        + (long)l * T * d;
        double *xhat1    = m->xhat1    + (long)l * T * d;
        double *inv1     = m->inv1     + (long)l * T;
        double *q        = m->q        + (long)l * T * d;
        double *kk       = m->k        + (long)l * T * d;
        double *vv       = m->v        + (long)l * T * d;
        double *aout     = m->attn_out + (long)l * T * d;
        double *aW       = m->attn_w   + (long)l * T * T;
        double *h2       = m->h2       + (long)l * T * d;
        double *xhat2    = m->xhat2    + (long)l * T * d;
        double *inv2     = m->inv2     + (long)l * T;
        double *f1       = m->f1       + (long)l * T * 4 * d;
        double *act      = m->act      + (long)l * T * 4 * d;
        const double *relb = (m->pos_kind == POS_RELATIVE) ? (P + m->off_rel) : NULL;

        for (int t = 0; t < T; t++)
            ln_fwd(m->x + (long)t * d, ln1_g, ln1_b, h + (long)t * d,
                   xhat1 + (long)t * d, inv1 + t, d);

        #pragma omp parallel
        {
            double *priv = m->thr3[thr_id()];
            #pragma omp for schedule(static)
            for (int t = 0; t < T; t++) {
                matvec(Wqkv, bqkv, h + (long)t * d, priv, 3 * d, d);
                for (int i = 0; i < d; i++) {
                    q[(long)t * d + i]  = priv[i];
                    kk[(long)t * d + i] = priv[d + i];
                    vv[(long)t * d + i] = priv[2 * d + i];
                }
                if (m->pos_kind == POS_ROPE) {
                    rope_apply(q + (long)t * d, d, t);
                    rope_apply(kk + (long)t * d, d, t);
                }
            }
        }

        for (int t = 0; t < T; t++) {
            double *sc = m->sc;
            const double *qt = q + (long)t * d;
            for (int s = 0; s <= t; s++) {
                const double *ks = kk + (long)s * d;
                double dot = 0.0;
                for (int i = 0; i < d; i++) dot += qt[i] * ks[i];
                sc[s] = dot * inv_sqrt_d;
                if (m->pos_kind == POS_RELATIVE)
                    sc[s] += relb[(t - s) + m->T - 1];   /* offset by distance */
            }
            softmax_inplace(sc, t + 1);
            memcpy(aW + (long)t * T, sc, sizeof(double) * (t + 1));
            double *out = aout + (long)t * d;
            for (int i = 0; i < d; i++) out[i] = 0.0;
            for (int s = 0; s <= t; s++) {
                double ws = sc[s];
                const double *vs = vv + (long)s * d;
                for (int i = 0; i < d; i++) out[i] += ws * vs[i];
            }
        }

        #pragma omp parallel
        {
            double *priv = m->thrd[thr_id()];
            #pragma omp for schedule(static)
            for (int t = 0; t < T; t++) {
                matvec(Wout, bout, aout + (long)t * d, priv, d, d);
                double *xo = m->x + (long)t * d;
                for (int i = 0; i < d; i++) xo[i] += priv[i];
            }
        }

        for (int t = 0; t < T; t++)
            ln_fwd(m->x + (long)t * d, ln2_g, ln2_b, h2 + (long)t * d,
                   xhat2 + (long)t * d, inv2 + t, d);

        #pragma omp parallel
        {
            double *p4 = m->thr4[thr_id()];
            double *pd = m->thrd[thr_id()];
            #pragma omp for schedule(static)
            for (int t = 0; t < T; t++) {
                double *f1t = f1 + (long)t * 4 * d;
                double *actt = act + (long)t * 4 * d;
                matvec(W1, b1, h2 + (long)t * d, p4, 4 * d, d);
                for (int i = 0; i < 4 * d; i++) {
                    f1t[i] = p4[i];
                    actt[i] = p4[i] > 0.0 ? p4[i] : 0.0;
                }
                matvec(W2, b2, actt, pd, d, 4 * d);
                double *xo = m->x + (long)t * d;
                for (int i = 0; i < d; i++) xo[i] += pd[i];
            }
        }
    }

    for (int t = 0; t < T; t++)
        ln_fwd(m->x + (long)t * d, P + m->off_lnf_g, P + m->off_lnf_b,
               m->hf + (long)t * d, m->fhat + (long)t * d, m->finv + t, d);

    matvec_batch(P + m->off_Whead, P + m->off_bhead, m->hf, m->logits, T, V, d);

    if (logits_out)
        memcpy(logits_out, m->logits, sizeof(double) * (long)T * V);

    if (!targets) return 0.0;
    return m22_weighted_loss(m, targets, T, NULL);
}

/* M24: loss with a per-position weight vector.
 *
 * The kernel previously had no loss mask at all, which meant every objective had to be a
 * plain mean over the whole sequence. That made "supervise the answer position" literally
 * inexpressible: on a 6-token retrieval example the only informative position is 1/6 of the
 * loss, and at distance 64 it is 1/66. This adds the mask so that hypothesis can be tested
 * instead of assumed either way.
 *
 * `w` may be NULL, which reproduces the original behaviour exactly: the mean over all T
 * positions. With weights, the loss is sum_t w_t * CE_t / sum_t w_t, i.e. still normalised,
 * so learning rates remain comparable between masked and unmasked runs.
 */
static double m22_weighted_loss(Model *m, const int *targets, int T, const double *w) {
    const int V = m->V;
    double loss = 0.0, wsum = 0.0;
    for (int t = 0; t < T; t++) {
        double *p = m->probs + (long)t * V;
        memcpy(p, m->logits + (long)t * V, sizeof(double) * V);
        softmax_inplace(p, V);
        double wt = w ? w[t] : 1.0;
        if (wt == 0.0) continue;           /* masked: contributes neither loss nor grad */
        double pt = p[targets[t]];
        if (pt < 1e-12) pt = 1e-12;
        loss += wt * -log(pt);
        wsum += wt;
    }
    if (wsum <= 0.0) return 0.0;
    return loss / wsum;
}

/* ---------------------------------------------------------------- backward */
double nlp_backward(Model *m, const double *P, double *grad, const int *toks,
                    int T, const int *targets, double scale) {
    return m22_backward_weighted(m, P, grad, toks, T, targets, scale, NULL);
}

/* M24: backward with a per-position loss weight vector (see m22_weighted_loss).
 *
 * With w == NULL this is bit-identical to the original: k = scale / T. With weights,
 * k_t = scale * w_t / sum(w), so the masked positions receive zero gradient exactly. The
 * normalisation matches the forward, which is what makes a masked run and an unmasked run
 * comparable at the same learning rate.
 */
double m22_backward_weighted(Model *m, const double *P, double *grad, const int *toks,
                             int T, const int *targets, double scale, const double *w) {
    const int V = m->V, d = m->d, L = m->L;
    const double inv_sqrt_d = 1.0 / sqrt((double)d);
    double wsum = 0.0;
    for (int t = 0; t < T; t++) wsum += w ? w[t] : 1.0;
    if (wsum <= 0.0) wsum = 1.0;

    #pragma omp parallel for schedule(static)
    for (int t = 0; t < T; t++) {
        double *dl = m->dlogits + (long)t * V;
        const double *p = m->probs + (long)t * V;
        double k = scale * (w ? w[t] : 1.0) / wsum;
        for (int i = 0; i < V; i++) dl[i] = p[i] * k;
        dl[targets[t]] -= k;
    }

    grad_matvec(grad + m->off_Whead, grad + m->off_bhead, m->dlogits, m->hf,
                T, V, d);
    matvec_bwd(P + m->off_Whead, m->dlogits, m->dhf, T, V, d);

    for (long i = 0; i < (long)T * d; i++) m->dx[i] = 0.0;
    for (int t = 0; t < T; t++)
        ln_bwd(m->dhf + (long)t * d, m->fhat + (long)t * d, m->finv[t],
               P + m->off_lnf_g, m->dx + (long)t * d,
               grad + m->off_lnf_g, grad + m->off_lnf_b, d);

    for (int l = L - 1; l >= 0; l--) {
        const double *W1   = P + m->off_l[l][PL_W1];
        const double *W2   = P + m->off_l[l][PL_W2];
        const double *Wqkv = P + m->off_l[l][PL_WQKV];
        const double *Wout = P + m->off_l[l][PL_WOUT];

        double *h     = m->h        + (long)l * T * d;
        double *h2    = m->h2       + (long)l * T * d;
        double *f1    = m->f1       + (long)l * T * 4 * d;
        double *act   = m->act      + (long)l * T * 4 * d;
        double *aout  = m->attn_out + (long)l * T * d;
        double *q     = m->q        + (long)l * T * d;
        double *kk    = m->k        + (long)l * T * d;
        double *vv    = m->v        + (long)l * T * d;
        double *aW    = m->attn_w   + (long)l * T * T;
        double *xhat1 = m->xhat1    + (long)l * T * d;
        double *inv1  = m->inv1     + (long)l * T;
        double *xhat2 = m->xhat2    + (long)l * T * d;
        double *inv2  = m->inv2     + (long)l * T;

        double *dq    = m->dq    + (long)l * T * d;
        double *dk    = m->dk    + (long)l * T * d;
        double *dv    = m->dv    + (long)l * T * d;
        double *dqkv  = m->dqkv  + (long)l * T * 3 * d;
        double *dproj = m->dproj + (long)l * T * d;
        double *dh2   = m->dh2   + (long)l * T * d;
        double *dact  = m->dact  + (long)l * T * 4 * d;
        double *df1   = m->df1   + (long)l * T * 4 * d;
        double *dh    = m->dh    + (long)l * T * d;

        /* --- FFN backward. m->dx holds dL/d(x_out) here. */
        grad_matvec(grad + m->off_l[l][PL_W2], grad + m->off_l[l][PL_B2],
                    m->dx, act, T, d, 4 * d);
        matvec_bwd(W2, m->dx, dact, T, d, 4 * d);
        for (long i = 0; i < (long)T * 4 * d; i++)
            df1[i] = f1[i] > 0.0 ? dact[i] : 0.0;
        grad_matvec(grad + m->off_l[l][PL_W1], grad + m->off_l[l][PL_B1],
                    df1, h2, T, 4 * d, d);
        matvec_bwd(W1, df1, dh2, T, 4 * d, d);

        /* --- combine residual and LN2 contribution into d(x_after_attn). */
        memcpy(m->dxres, m->dx, sizeof(double) * (long)T * d);
        for (long i = 0; i < (long)T * d; i++) m->dxn[i] = 0.0;
        for (int t = 0; t < T; t++)
            ln_bwd(dh2 + (long)t * d, xhat2 + (long)t * d, inv2[t],
                   P + m->off_l[l][PL_LN2_G], m->dxn + (long)t * d,
                   grad + m->off_l[l][PL_LN2_G],
                   grad + m->off_l[l][PL_LN2_B], d);
        for (long i = 0; i < (long)T * d; i++)
            m->dx[i] = m->dxres[i] + m->dxn[i];

        /* --- attention output projection. */
        grad_matvec(grad + m->off_l[l][PL_WOUT], grad + m->off_l[l][PL_BOUT],
                    m->dx, aout, T, d, d);
        matvec_bwd(Wout, m->dx, dproj, T, d, d);

        /* --- attention core. */
        for (long i = 0; i < (long)T * d; i++) {
            dq[i] = 0.0; dk[i] = 0.0; dv[i] = 0.0;
        }
        for (int t = 0; t < T; t++) {
            const double *aw = aW + (long)t * T;
            const double *dctx = dproj + (long)t * d;
            const double *qt = q + (long)t * d;
            double *dw = m->sc;
            for (int s = 0; s <= t; s++) {
                double ws = aw[s];
                double *dvs = dv + (long)s * d;
                for (int i = 0; i < d; i++) dvs[i] += ws * dctx[i];
                const double *vs = vv + (long)s * d;
                double dot = 0.0;
                for (int i = 0; i < d; i++) dot += dctx[i] * vs[i];
                dw[s] = dot;
            }
            double sdot = 0.0;
            for (int s = 0; s <= t; s++) sdot += aw[s] * dw[s];
            double *dqt = dq + (long)t * d;
            for (int s = 0; s <= t; s++) {
                if (m->pos_kind == POS_RELATIVE)
                    grad[m->off_rel + (t - s) + m->T - 1] += aw[s] * (dw[s] - sdot);
                double ds = aw[s] * (dw[s] - sdot) * inv_sqrt_d;
                if (ds == 0.0) continue;
                const double *ks = kk + (long)s * d;
                double *dks = dk + (long)s * d;
                for (int i = 0; i < d; i++) {
                    dqt[i] += ds * ks[i];
                    dks[i] += ds * qt[i];
                }
            }
        }

        /* M24: q and k were rotated after projection, so their gradients must be rotated
         * back with the transpose before reaching Wqkv. V was never rotated. */
        if (m->pos_kind == POS_ROPE) {
            for (int t = 0; t < T; t++) {
                rope_apply_t(dq + (long)t * d, d, t);
                rope_apply_t(dk + (long)t * d, d, t);
            }
        }

        /* Wqkv has shape (3d, d) and its input gradient at position t is the
         * concatenation [dq | dk | dv], three d-length segments. Combining
         * these elementwise into one d-length vector would silently train the
         * three projections with each other's gradients. */
        for (int t = 0; t < T; t++) {
            double *row = dqkv + (long)t * 3 * d;
            const double *a = dq + (long)t * d;
            const double *b = dk + (long)t * d;
            const double *c = dv + (long)t * d;
            for (int i = 0; i < d; i++) {
                row[i] = a[i];
                row[d + i] = b[i];
                row[2 * d + i] = c[i];
            }
        }
        grad_matvec(grad + m->off_l[l][PL_WQKV], grad + m->off_l[l][PL_BQKV],
                    dqkv, h, T, 3 * d, d);
        matvec_bwd(Wqkv, dqkv, dh, T, 3 * d, d);

        /* --- combine residual with LN1 contribution -> dL/d(x_in). */
        for (long i = 0; i < (long)T * d; i++) m->dxn[i] = 0.0;
        for (int t = 0; t < T; t++)
            ln_bwd(dh + (long)t * d, xhat1 + (long)t * d, inv1[t],
                   P + m->off_l[l][PL_LN1_G], m->dxn + (long)t * d,
                   grad + m->off_l[l][PL_LN1_G],
                   grad + m->off_l[l][PL_LN1_B], d);
        for (long i = 0; i < (long)T * d; i++)
            m->dx[i] += m->dxn[i];
    }

    /* --- embeddings. */
    for (int t = 0; t < T; t++) {
        const double *g = m->dx + (long)t * d;
        double *te = grad + m->off_tok + (long)toks[t] * d;
        for (int i = 0; i < d; i++) te[i] += g[i];
        if (m->pos_kind == POS_ABSOLUTE) {
            double *pe = grad + m->off_pos + (long)t * d;
            for (int i = 0; i < d; i++) pe[i] += g[i];
        }
    }

    double norm = 0.0;
    for (int i = 0; i < m->n_params; i++) norm += grad[i] * grad[i];
    return sqrt(norm);
}

/* M24: backward-compatible constructor, absolute position (pre-M24 behaviour). */
Model *nlp_create(int V, int d, int L, int T) {
    return nlp_create_pos(V, d, L, T, POS_ABSOLUTE);
}

/* Zero the gradient vector. */
void nlp_zero_grad(Model *m, double *grad) {
    memset(grad, 0, sizeof(double) * m->n_params);
}

/* M24 public entry points: forward/backward with a per-position loss mask. */
double nlp_forward_masked(Model *m, const double *P, const int *toks, int T,
                          const int *targets, const double *w) {
    if (T > m->T) return -1.0;
    nlp_forward(m, P, toks, T, NULL, targets);
    return m22_weighted_loss(m, targets, T, w);
}

double nlp_backward_masked(Model *m, const double *P, double *grad, const int *toks,
                           int T, const int *targets, double scale, const double *w) {
    return m22_backward_weighted(m, P, grad, toks, T, targets, scale, w);
}

/* Loss on a batch without touching gradients; used for evaluation. */
double nlp_eval_loss(Model *m, const double *P, const int *toks, int T,
                     const int *targets) {
    return nlp_forward(m, P, toks, T, NULL, targets);
}

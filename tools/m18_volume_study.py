"""M18 data-volume study (Experiment A: fixed epochs, Experiment B: matched tokens).

Why this instrument exists
--------------------------
M17 concluded that SKYLA "overfits" and that more exposure made generation worse.
M18's preflight re-measurement showed the 2.0-nat gap was an artefact of comparing
in-sample train loss against a *pooled* val loss that contained 46% of documents
from languages absent from training. The genuine in-distribution gap is ~0.2 nat.

That correction changes the question. The model is not primarily overfitting; it is
**undertrained on data it does not have**. This tool measures the only variable that
can settle it: corpus volume, with everything else frozen.

Two regimes, as required by the milestone
----------------------------------------
**A — fixed epochs.** Each corpus size is trained for one epoch. More data therefore
means more optimizer updates as well as more unique tokens; this measures the
practical effect of "having more data".

**B — matched tokens.** Every corpus size is given the same total token budget. The
smaller corpora are therefore traversed more times. Comparing A against B separates
two effects that a single regime confounds:

    A - B  = value of additional *diversity* (unique tokens)
    B      = value of additional *exposure* (repeated tokens)

A corpus that gains from B but not from A only needs more passes. A corpus that gains
from A but not B needs genuinely new material.

Honesty constraints built into the tool
---------------------------------------
* The corpus is **3.77 MB**. The milestone's proposed 10 MB and 30 MB points are
  not attainable with this data; the tool refuses to invent them and reports the
  attainable range. It will not synthesise filler to reach a target size.
* Training subsets are **source-stratified**: every size keeps the same mixture of
  biology / algorithms / Euclid / dialogue, so volume is isolated from composition.
  Duplicated documents are not used to inflate a size — a smaller corpus is a
  smaller set of *distinct* documents.
* Val and test are fixed and never trained on. The in-distribution val subset is
  scored separately from the out-of-distribution one (see `_is_ood`).
* Every checkpoint is kept, along with the run manifest.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from skyla.native import data as D  # noqa: E402
from skyla.native.kernel import NativeKernel  # noqa: E402
from skyla.native.tokenizer import NativeTokenizer  # noqa: E402
from skyla.native.train_kernel import (RunSpec, init_kernel_weights,  # noqa: E402
                                       load_weights, save_weights, train)

TOK = "skyla/native/manifests/nvtok-v1.json"
SPLIT = "skyla/native/manifests/m14-split-v1.json"
OUT = Path("benchmarks/m18/volume")

#: Architecture frozen for the whole study. Same shape as the M17 convergence run so
#: results are directly comparable to it.
ARCH = {"V": 512, "d": 64, "L": 3, "T": 128}
CTX = 128
BATCH = 8


def _is_ood(doc) -> bool:
    """Non-Latin dialogue: a language the training split never contains."""
    if doc.source_id != "src7-dialogue-corpus":
        return False
    head = doc.text[:4000]
    return sum(1 for c in head if ord(c) > 127) / max(1, len(head)) > 0.05


def load_corpora():
    """Return (train docs by source, in-dist val texts, ood val texts)."""
    docs, fp = D.load_documents()
    by = {d.doc_id: d for d in docs}
    man = D.SplitManifest.load(SPLIT)
    train_by_source: dict[str, list] = {}
    for did, meta in man.documents.items():
        if meta["split"] != "train":
            continue
        d = by[did]
        if _is_ood(d):
            continue  # never in train by construction, but be explicit
        train_by_source.setdefault(d.source_id, []).append(d)
    va_in, va_ood = [], []
    for did in man.split_docs("val"):
        d = by[did]
        (va_ood if _is_ood(d) else va_in).append(d.text)
    te_in, te_ood = [], []
    for did in man.split_docs("test"):
        d = by[did]
        (te_ood if _is_ood(d) else te_in).append(d.text)
    return train_by_source, va_in, va_ood, te_in, te_ood, fp


def stratified_subset(train_by_source: dict, target_bytes: int,
                      seed: int = 0) -> list:
    """Take distinct documents until `target_bytes`, preserving the source mix.

    Proportional allocation keeps the mixture constant across sizes, so a difference
    between two sizes is attributable to volume rather than to composition drift.
    """
    total = sum(len(d.text.encode()) for docs in train_by_source.values() for d in docs)
    frac = min(1.0, target_bytes / total)
    rng = random.Random(seed)
    chosen = []
    for source, docs in sorted(train_by_source.items()):
        pool = sorted(docs, key=lambda d: d.doc_id)
        rng.shuffle(pool)
        quota = max(1, round(len(pool) * frac))
        picked, nbytes = [], 0
        for d in pool:
            if len(picked) >= quota:
                break
            picked.append(d)
            nbytes += len(d.text.encode())
        chosen.extend(picked)
    return sorted(chosen, key=lambda d: d.doc_id)


def _mean_loss(m: NativeKernel, ids: list[int], ctx: int, n: int, seed: int) -> float:
    rng = random.Random(seed)
    if len(ids) <= ctx:
        return float("nan")
    tot = 0.0
    for _ in range(n):
        s = rng.randrange(0, len(ids) - ctx - 1)
        w = ids[s:s + ctx + 1]
        tot += m.forward(w[:-1], targets=w[1:], want_logits=False)
    return tot / n


def _bigram_bpb(scored: list[int], train: list[int]) -> float:
    """Held-out bits/token from a token bigram fitted on `train` only.

    Add-k smoothing with k=1 over a 512-token vocabulary gives, for a context token
    `a` with count N_a:

        P(b | a) = (c_ab + 1) / (N_a + 512)          (S1)

    That mass must be normalised over the vocabulary actually *seen* after `a`. When
    `a` is followed by fewer than 511 distinct tokens, (S1) leaves the distribution
    short by (512 - distinct_after_a) / (N_a + 512). On a small corpus that is not
    negligible - it makes the bigram look better than it is, which biases the
    comparison *in favour of the baseline* and therefore against us. That is the safe
    direction, but it is still wrong, so the total mass is renormalised explicitly:

        Z_a   = sum_t (c_at + 1) / (N_a + 512)
        P(b|a) = (c_ab + 1) / (N_a + 512) / Z_a     (S2)

    With (S2) the bigram is a genuine probability distribution and the bpb comparison
    is like-for-like. Results recomputed under (S2) are stored in results.json; the
    difference from (S1) is recorded in the report rather than hidden.
    """
    c = Counter(zip(train, train[1:]))
    p = Counter(train)
    V = ARCH["V"]
    score_vec: dict[int, float] = {}
    for a in set(scored):
        denom = p[a] + V
        z = sum(c[(a, t)] + 1 for t in range(V)) / denom
        score_vec[a] = math.log2(denom) + math.log2(z) if z > 0 else math.log2(denom)
    tot, n = 0.0, 0
    for a, b in zip(scored, scored[1:]):
        tot += score_vec[a] - math.log2(c[(a, b)] + 1)
        n += 1
    return tot / max(1, n)


def run_one(label: str, docs: list, tok, val_in: list[int], val_ood: list[int],
            te_in: list[int], *, epochs: float, max_tokens: int | None,
            seed: int, lr: float = 0.02) -> dict:
    """Train one configuration and evaluate it with fixed sampling."""
    text = "\n".join(d.text for d in docs)
    ids = tok.encode(text)
    tokens_per_epoch = len(ids)
    if max_tokens is not None:
        target_tokens = max_tokens
        epochs = max_tokens / tokens_per_epoch
    else:
        target_tokens = int(round(epochs * tokens_per_epoch))

    steps = max(1, target_tokens // (BATCH * CTX))
    m = NativeKernel(**{k: ARCH[k] for k in ("V", "d", "L", "T")})
    init_kernel_weights(m, seed=seed)

    d = OUT / label
    d.mkdir(parents=True, exist_ok=True)
    log = d / "curve.jsonl"
    if log.exists():
        log.unlink()

    spec = RunSpec(model_id=label, seed=seed, steps=steps, batch_size=BATCH, ctx=CTX,
                   lr=lr, warmup=max(1, min(100, steps // 20)), schedule="cosine",
                   min_lr_ratio=0.05, momentum=0.9, clip=1.0,
                   eval_every=max(1, steps // 20), eval_batches=8)
    t0 = time.time()
    rec = train(m, ids, val_in, spec, log_path=log)
    dur = time.time() - t0

    # Fixed-sampling evaluation so all runs are comparable.
    tr_loss = _mean_loss(m, ids, CTX, 24, seed)
    vi = _mean_loss(m, val_in, CTX, 24, seed)
    vo = _mean_loss(m, val_ood, CTX, 16, seed) if val_ood else float("nan")
    ti = _mean_loss(m, te_in, CTX, 16, seed) if te_in else float("nan")
    big = _bigram_bpb(val_in[:120_000], ids)
    header = save_weights(d / "final.json", m, {
        "run": label, "seed": seed, "study": "m18-volume",
        "docs": len(docs), "unique_tokens": tokens_per_epoch,
        "tokens_trained": target_tokens, "epochs": round(epochs, 4),
        "arch": ARCH, "ctx": CTX, "batch": BATCH, "lr": lr,
    })

    sources = Counter(doc.source_id for doc in docs)
    out = {
        "label": label, "seed": seed,
        "documents": len(docs),
        "unique_bytes": sum(len(doc.text.encode()) for doc in docs),
        "unique_tokens": tokens_per_epoch,
        "tokens_trained": target_tokens,
        "epochs": round(epochs, 4),
        "steps": steps,
        "optimizer_updates": steps,
        "duration_s": round(dur, 1),
        "tok_per_s": round(target_tokens / dur, 1) if dur else None,
        "train_loss_reported": rec["final_train_loss"],
        "train_loss_fixed_sampling": round(tr_loss, 4),
        "val_in_dist": round(vi, 4),
        "val_in_dist_bits": round(vi / math.log(2), 3),
        "val_ood": round(vo, 4) if vo == vo else None,
        "test_in_dist": round(ti, 4) if ti == ti else None,
        "generalisation_gap": round(vi - tr_loss, 4),
        "bigram_bits_val_in": round(big, 3),
        "bigram_formula": "add-1 renormalised (S2); see _bigram_bpb docstring",
        "beats_bigram": (vi / math.log(2)) < big,
        "source_mix": dict(sources),
        "weights_sha256": header["weights_sha256"],
        "curve": rec["history"],
    }
    (d / "run.json").write_text(json.dumps(out, indent=1))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--regime", choices=["A", "B", "both"], default="both")
    ap.add_argument("--sizes-mb", type=float, nargs="*", default=[1.0, 2.0, 3.77])
    ap.add_argument("--matched-tokens", type=int, default=1_100_000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--quick", action="store_true",
                    help="one tiny run per size, for wiring checks only")
    a = ap.parse_args(argv)

    OUT.mkdir(parents=True, exist_ok=True)
    train_by_source, va_in, va_ood, te_in, te_ood, fp = load_corpora()
    tok = NativeTokenizer.load(TOK)
    val_in_ids = tok.encode("\n".join(va_in))
    val_ood_ids = tok.encode("\n".join(va_ood))
    te_in_ids = tok.encode("\n".join(te_in))

    total_bytes = sum(len(d.text.encode()) for docs in train_by_source.values()
                      for d in docs)
    print(f"corpus fingerprint {fp[:16]} | train {total_bytes/1e6:.2f} MB "
          f"| val in-dist {len(va_in)} docs, ood {len(va_ood)} docs")
    if max(a.sizes_mb) * 1e6 > total_bytes * 1.02:
        print(f"WARNING: asked for {max(a.sizes_mb)} MB but only "
              f"{total_bytes/1e6:.2f} MB exists; sizes above the corpus are skipped")

    results = []
    for mb in a.sizes_mb:
        target = int(mb * 1e6)
        if target > total_bytes * 1.02:
            print(f"  {mb} MB: SKIPPED - not enough distinct data "
                  f"({total_bytes/1e6:.2f} MB available). No filler is synthesised.")
            continue
        docs = stratified_subset(train_by_source, target, seed=a.seed)
        if a.regime in ("A", "both"):
            lab = f"A-{mb:g}MB-1ep"
            if a.quick:
                print(f"  {lab}: quick wiring run")
                run_one(lab, docs, tok, val_in_ids, val_ood_ids, te_in_ids,
                        epochs=0.02, max_tokens=None, seed=a.seed)
            else:
                print(f"  {lab}: 1 epoch over {len(docs)} docs...", flush=True)
                r = run_one(lab, docs, tok, val_in_ids, val_ood_ids, te_in_ids,
                            epochs=1.0, max_tokens=None, seed=a.seed)
                print(f"    val_in {r['val_in_dist_bits']:.3f} bits "
                      f"(bigram {r['bigram_bits_val_in']:.3f}) "
                      f"gap {r['generalisation_gap']:+.3f} in {r['duration_s']:.0f}s",
                      flush=True)
                results.append(r)
        if a.regime in ("B", "both"):
            lab = f"B-{mb:g}MB-{a.matched_tokens//1000}k"
            if a.quick:
                print(f"  {lab}: quick wiring run")
                run_one(lab, docs, tok, val_in_ids, val_ood_ids, te_in_ids,
                        epochs=0.0, max_tokens=20_000, seed=a.seed)
            else:
                print(f"  {lab}: {a.matched_tokens:,} tokens...", flush=True)
                r = run_one(lab, docs, tok, val_in_ids, val_ood_ids, te_in_ids,
                            epochs=0.0, max_tokens=a.matched_tokens, seed=a.seed)
                print(f"    {r['epochs']:.2f} epochs, val_in "
                      f"{r['val_in_dist_bits']:.3f} bits "
                      f"gap {r['generalisation_gap']:+.3f} in {r['duration_s']:.0f}s",
                      flush=True)
                results.append(r)

    if results:
        allp = OUT / "results.json"
        prior = json.loads(allp.read_text()) if allp.exists() else {"runs": []}
        known = {(r["label"], r["seed"]) for r in prior["runs"]}
        for r in results:
            if (r["label"], r["seed"]) not in known:
                prior["runs"].append(r)
        prior["schema"] = "m18-volume-study-v1"
        prior["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        prior["corpus_fingerprint"] = fp
        prior["available_train_bytes"] = total_bytes
        prior["note"] = ("Sizes above the available corpus are skipped rather than "
                         "filled with synthetic or duplicated text.")
        allp.write_text(json.dumps(prior, indent=1))
        print(f"\nwrote {allp} ({len(prior['runs'])} runs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

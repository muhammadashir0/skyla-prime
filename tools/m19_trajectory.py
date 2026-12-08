"""M19 fixed-horizon training: one schedule, four checkpoints, no confound.

The M18 defect this fixes
-------------------------
M18's exposure sweep trained each run for a *different* number of steps with a cosine
schedule that decayed over that run's own length. So "2.2 M tokens" did not mean "a run
twice as long as 1.1 M tokens" — it meant "a run of a different shape entirely, ending at
a different learning rate". M18 recorded this as a limitation; M19 removes it.

How
---
Every run declares ONE horizon (default 8,593 steps, the M18 C-8800k length). The cosine
schedule is computed from that horizon and never from the current step. Checkpoints are
then taken at 1,074 / 2,148 / 4,296 / 8,593 steps of the *same* run, so checkpoint k is a
prefix of checkpoint k+1 by construction. Any difference between checkpoints is therefore
attributable to training time and nothing else.

This makes the trajectory a single experiment with four observations rather than four
experiments that have to be argued into comparability.

Evaluation
----------
Each checkpoint is scored with `tools/m19_eval.py`'s exact full-coverage procedure — the
same one the baseline used — so the curve is measured with one instrument end to end.
Per-checkpoint records include gradient norm at that step, learning rate, tokens seen,
wall clock and peak RSS, as the milestone requires.
"""
from __future__ import annotations

import argparse
import json
import math
import resource
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from skyla.native import data as D  # noqa: E402
from skyla.native.kernel import NativeKernel  # noqa: E402
from skyla.native.tokenizer import NativeTokenizer  # noqa: E402
from skyla.native.train_kernel import (RunSpec, init_kernel_weights,  # noqa: E402
                                       save_weights, train)
from tools.m19_eval import (Bigram, is_ood, load_split, model_bits_of,  # noqa: E402
                            summarise)

TOK = "skyla/native/manifests/nvtok-v1.json"
OUT = Path("benchmarks/m19/trajectory")
ARCH = {"V": 512, "d": 64, "L": 3, "T": 128}
CTX, BATCH = 128, 8
HORIZON = 8_593
CKPTS = [1074, 2148, 4296, 8593]


class Checkpointer:
    """Stop the training loop at predeclared steps and snapshot the weights.

    `train()` consults this every 20 steps. Snapshotting from inside the loop is what
    guarantees each checkpoint is a true prefix of the final one rather than a separate
    run that happens to have the same length.
    """

    def __init__(self, kernel, stop_steps, outdir, meta):
        self.k = kernel; self.stop_steps = set(stop_steps)
        self.outdir = outdir; self.meta = dict(meta)
        self.saved: dict[int, dict] = {}
        self._next = min(stop_steps)

    def maybe(self, step, hist_row):
        if step < self._next:
            return
        self.outdir.mkdir(parents=True, exist_ok=True)
        path = self.outdir / f"ckpt-{step}.json"
        h = save_weights(path, self.k, {**self.meta, "step": step,
                                        "tokens": hist_row.get("tokens"),
                                        "lr": hist_row.get("lr"),
                                        "grad_norm": hist_row.get("grad_norm"),
                                        "train_loss_at_step": hist_row.get("train_loss"),
                                        "val_loss_at_step": hist_row.get("val_loss")})
        self.saved[step] = h
        remaining = [s for s in self.stop_steps if s > step]
        self._next = min(remaining) if remaining else 10**9


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lr", type=float, default=0.02)
    ap.add_argument("--momentum", type=float, default=0.9)
    ap.add_argument("--nesterov", action="store_true")
    ap.add_argument("--weight-decay", type=float, default=0.0)
    ap.add_argument("--warmup", type=int, default=None)
    ap.add_argument("--min-lr-ratio", type=float, default=0.05)
    ap.add_argument("--horizon", type=int, default=HORIZON)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--tag", default="ref")
    ap.add_argument("--ckpts", type=int, nargs="*", default=CKPTS)
    a = ap.parse_args(argv)

    split, fp, by, man = load_split()
    tok = NativeTokenizer.load(TOK)
    train_ids = tok.encode("\n".join(d.text for d in split["train"]))
    val_in = [d for d in split["val"] if not is_ood(d)]
    val_ood = [d for d in split["val"] if is_ood(d)]
    bigram = Bigram(train_ids)

    outdir = OUT / a.tag
    outdir.mkdir(parents=True, exist_ok=True)
    cfg = {
        "tag": a.tag, "seed": a.seed, "lr": a.lr, "momentum": a.momentum,
        "nesterov": a.nesterov, "weight_decay": a.weight_decay,
        "warmup": a.warmup if a.warmup is not None else max(1, min(100, a.horizon // 20)),
        "min_lr_ratio": a.min_lr_ratio, "horizon": a.horizon,
        "schedule": "cosine over horizon (fixed, not per-checkpoint)",
        "arch": ARCH, "ctx": CTX, "batch": BATCH,
        "corpus_fingerprint": fp, "train_tokens": len(train_ids), "tokenizer": "nvtok-v1",
    }
    (outdir / "config.json").write_text(json.dumps(cfg, indent=1))

    k = NativeKernel(**ARCH)
    init_kernel_weights(k, seed=a.seed)
    ck = Checkpointer(k, a.ckpts, outdir, {"run": a.tag, "seed": a.seed, "arch": ARCH,
                                           "corpus": fp, "tokenizer": "nvtok-v1"})

    spec = RunSpec(model_id=f"m19-{a.tag}", seed=a.seed, steps=a.horizon,
                   batch_size=BATCH, ctx=CTX, lr=a.lr, warmup=cfg["warmup"],
                   schedule="cosine", min_lr_ratio=a.min_lr_ratio,
                   momentum=a.momentum, nesterov=a.nesterov,
                   weight_decay=a.weight_decay, clip=1.0,
                   eval_every=max(1, a.horizon // 40), eval_batches=8,
                   dataset=fp, tokenizer_fingerprint="nvtok-v1")

    # One continuous run with a snapshot hook. The horizon is fixed, so the cosine
    # schedule is identical regardless of when the hook fires, and each checkpoint is a
    # literal prefix of the next rather than a separately-scheduled run.
    log = outdir / "curve.jsonl"
    if log.exists():
        log.unlink()

    stops = set(a.ckpts)
    snapshots: dict[int, dict] = {}

    def on_step(step, kernel, row):
        if step not in stops:
            return
        path = outdir / f"ckpt-{step}.json"
        h = save_weights(path, kernel, {
            "run": a.tag, "seed": a.seed, "step": step, "horizon": a.horizon,
            "arch": ARCH, "corpus": fp, "tokenizer": "nvtok-v1",
            "lr_configured": a.lr, "momentum": a.momentum, "nesterov": a.nesterov,
            "weight_decay": a.weight_decay, "schedule": "cosine-over-horizon",
            "tokens_at_step": (row or {}).get("tokens"),
            "lr_at_step": (row or {}).get("lr"),
            "grad_norm_at_step": (row or {}).get("grad_norm"),
        })
        snapshots[step] = {**h, "_elapsed_s": (row or {}).get("elapsed_s"),
                           "_peak_rss_mb": (row or {}).get("peak_rss_mb"),
                           "_tok_per_s": (row or {}).get("tok_per_s"),
                           "_tokens": (row or {}).get("tokens"),
                           "_lr": (row or {}).get("lr"),
                           "_gnorm": (row or {}).get("grad_norm")}
        print(f"  step {step}: {path.name} {h['weights_sha256'][:12]}", flush=True)

    t0 = time.perf_counter()
    rec = train(k, train_ids, tok.encode("\n".join(d.text for d in val_in)), spec,
                log_path=log, on_step=on_step)
    dur = time.perf_counter() - t0
    peak = rec["peak_rss_mb"]

    missing = [c for c in a.ckpts if c not in snapshots]
    if missing:
        raise SystemExit(f"checkpoints not captured: {missing} - a failed save must fail loudly")

    # Score every checkpoint exactly, same instrument as the baseline.
    from skyla.native.train_kernel import load_weights
    curve = [json.loads(l) for l in log.read_text().splitlines()]
    traj = []
    for target in a.ckpts:
        m = load_weights(outdir / f"ckpt-{target}.json")
        rows_in, rows_ood = [], []
        for d, bucket in [(d, rows_in) for d in val_in] + [(d, rows_ood) for d in val_ood]:
            ids = tok.encode(d.text)
            mb, nx = model_bits_of(m, ids)
            bb, _ = bigram.bits_of(ids)
            bucket.append({"doc_id": d.doc_id, "source_id": d.source_id,
                           "ood": is_ood(d), "tokens": nx,
                           "model_bits": mb, "bigram_bits": bb,
                           "model_bpb": mb / nx, "bigram_bpb": bb / nx,
                           "delta": (bb - mb) / nx})
        s_in, s_od = summarise(rows_in, "in_distribution"), summarise(rows_ood, "out_of_distribution")
        up_to = [c for c in curve if c["step"] <= target]
        traj.append({
            "step": target,
            "tokens": snapshots[target]["_tokens"],
            "epochs": round(snapshots[target]["_tokens"] / len(train_ids), 3),
            "lr_at_step": snapshots[target]["_lr"],
            "grad_norm_at_step": snapshots[target]["_gnorm"],
            "train_loss_final": up_to[-1]["train_loss"] if up_to else None,
            "val_loss_at_step": up_to[-1]["val_loss"] if up_to else None,
            "in_distribution": {k2: s_in[k2] for k2 in
                                ("model_bpb", "bigram_bpb", "delta_bits", "verdict",
                                 "bootstrap", "by_source")},
            "out_of_distribution": {k2: s_od[k2] for k2 in
                                    ("model_bpb", "bigram_bpb", "delta_bits", "verdict", "bootstrap")},
            "weights_sha256": snapshots[target]["weights_sha256"],
            "elapsed_s": snapshots[target]["_elapsed_s"],
            "peak_rss_mb": snapshots[target]["_peak_rss_mb"],
            "tok_per_s": snapshots[target]["_tok_per_s"],
        })
        print(f"  scored {target}: in-dist {s_in['model_bpb']:.4f} bits "
              f"delta {s_in['delta_bits']:+.4f} "
              f"[{s_in['bootstrap']['ci95'][0]:+.3f},{s_in['bootstrap']['ci95'][1]:+.3f}] "
              f"{s_in['verdict']}", flush=True)

    rec_out = {"schema": "m19-trajectory-v1", "config": cfg, "checkpoints": traj,
               "total_seconds": round(dur, 1), "peak_rss_mb": round(peak, 1)}
    (outdir / "trajectory.json").write_text(json.dumps(rec_out, indent=1))
    print(f"wrote {outdir/'trajectory.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

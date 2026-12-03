"""M15 experiment runner: capacity and exposure in one sweep.

Design
------
Rather than running one experiment per configuration, each configuration is
trained once along a single token budget and checkpointed at fixed token
milestones. This yields both comparisons from the same compute:

  * Capacity at fixed exposure — compare configurations at the *same* milestone.
  * Exposure at fixed capacity  — compare milestones *within* one configuration.

The alternative (a separate short run per (config, budget) pair) costs the same
compute and produces noisier results, because each short run has its own
initialisation and its own schedule. Here every point on the exposure curve for a
configuration comes from the same weights, so a difference between two milestones
is a difference made by training, not by a different random seed.

The one consequence to keep in mind: the learning-rate schedule spans the *full*
run, so an early checkpoint sees a high learning rate. That is what "stopped early"
actually means in practice, and it is recorded in the output so it cannot be
misread as a converged short run.

Everything is written to `benchmarks/m15/runs/<run_id>/` as it proceeds, so an
interrupted sweep still leaves usable evidence.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native import kernel as K
from skyla.native.balanced import score
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train_kernel import (RunSpec, evaluate, init_kernel_weights,
                                       load_weights, save_weights, train)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "skyla/native/manifests/m14-split-v1.json"
VOCAB = ROOT / "skyla/native/manifests/nvtok-v1.json"
OUT = ROOT / "benchmarks/m15"

# Configurations. Names are used in every table so a result can never be quoted
# without its architecture.
CONFIGS = {
    # The M14 reference, reproduced exactly so the comparison is anchored.
    "ref":   dict(kwargs=dict(V=512, d=64, L=3, T=128)),
    # ~2.5x the reference in parameters.
    "mid":   dict(kwargs=dict(V=512, d=96, L=4, T=128)),
    # ~4.2x the reference.
    "large": dict(kwargs=dict(V=512, d=128, L=4, T=128)),
}

# Token milestones. 614,400 is exactly what M14 processed, so the first checkpoint
# is a reproduction of M14's exposure rather than an arbitrary round number.
MILESTONES = [614_400, 2_500_000, 5_000_000]


def load_data():
    docs, fp = D.load_documents()
    manifest = D.SplitManifest.load(MANIFEST)
    D.verify_manifest(manifest, docs)
    tok = NativeTokenizer.load(VOCAB)
    by_id = {d.doc_id: d for d in docs}
    train_ids = tok.encode("\n".join(by_id[i].text
                                     for i in manifest.split_docs("train")))
    val_ids = tok.encode("\n".join(by_id[i].text
                                   for i in manifest.split_docs("val")))
    return docs, manifest, tok, train_ids, val_ids


def run_one(config: str, seed: int, budget_tokens: int, ctx: int = 128,
            batch_size: int = 8, lr: float = 0.05, warmup_frac: float = 0.02,
            milestones=None, tag: str = "", resume_from: Path | None = None,
            from_step: int = 0) -> dict:
    cfgspec = CONFIGS[config]
    V, d, L, T = (cfgspec["kwargs"][k] for k in ("V", "d", "L", "T"))
    tokens_per_step = batch_size * T
    steps = budget_tokens // tokens_per_step
    run_id = f"{config}-s{seed}-{budget_tokens//1000}k{tag}"
    run_dir = OUT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    docs, manifest, tok, train_ids, val_ids = load_data()
    if resume_from is not None:
        k = load_weights(Path(resume_from))
        if (k.V, k.d, k.L, k.T) != (V, d, L, T):
            raise ValueError(f"{resume_from}: architecture does not match {config}")
    else:
        k = K.NativeKernel(V, d, L, T)
        init_kernel_weights(k, seed=seed)

    spec = RunSpec(
        model_id=run_id, seed=seed, steps=steps, batch_size=batch_size, ctx=T,
        lr=lr, warmup=max(1, int(steps * warmup_frac)), eval_every=max(1, steps // 20),
        eval_batches=20, dataset="m14-split-v1 (unchanged corpus, 451 docs)",
        split_fingerprint=manifest.fingerprint(),
        tokenizer_fingerprint=tok.fingerprint(),
        notes=(f"config={config} d={d} L={L}; checkpoints at {milestones}; "
               f"schedule spans the full {budget_tokens} tokens"),
    )

    milestones = milestones or []
    step_marks = {m // tokens_per_step: m for m in milestones}
    results = {"run_id": run_id, "config": config, "seed": seed,
               "params": k.n_params, "steps": steps,
               "tokens_per_step": tokens_per_step,
               "milestones": {}, "spec": spec.__dict__}

    t0 = time.perf_counter()
    log = run_dir / "progress.jsonl"
    batch_iter_tokens = 0
    history = []
    from skyla.native.train_kernel import make_batches
    batches = make_batches(train_ids, T, batch_size, seed)
    momentum = [0.0] * k.n_params
    from skyla.native.train import lr_at
    tcfg = spec.to_config()

    for step in range(1, steps + 1):
        batch = next(batches)
        if step <= from_step:
            continue
        k.zero_grad()
        loss_sum = 0.0
        for inp, tgt in batch:
            loss_sum += k.forward(inp, targets=tgt, want_logits=False)
            k.backward(inp, tgt, scale=1.0 / batch_size)
        batch_iter_tokens += tokens_per_step

        gnorm = math.sqrt(sum(k.grad[i] * k.grad[i] for i in range(k.n_params)))
        gscale = 1.0 if gnorm <= 1.0 else 1.0 / gnorm
        lr_now = lr_at(step, lr, spec.warmup, steps, "cosine", 0.1)
        mu = 0.9
        for i in range(k.n_params):
            g = k.grad[i] * gscale
            mm = mu * momentum[i] + g
            momentum[i] = mm
            k.params[i] -= lr_now * mm

        if step <= from_step:
            pass
        elif step % spec.eval_every == 0 or step == steps:
            vl = evaluate(k, val_ids, T, 20)
            rec = {"step": step, "tokens": batch_iter_tokens,
                   "train_loss": loss_sum / batch_size, "val_loss": vl,
                   "grad_norm": gnorm, "lr": lr_now,
                   "elapsed_s": time.perf_counter() - t0}
            history.append(rec)
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")

        if step in step_marks:
            claimed = step_marks[step]
            vl = evaluate(k, val_ids, T, 20)
            head = save_weights(run_dir / f"ckpt-{claimed}.json", k,
                                extra={"run_id": run_id, "tokens": batch_iter_tokens,
                                       "step": step, "config": config,
                                       "seed": seed, "d": d, "L": L})
            results["milestones"][str(claimed)] = {
                "tokens": batch_iter_tokens, "step": step,
                "val_loss": vl, "train_loss": loss_sum / batch_size,
                "weights_sha256": head["weights_sha256"],
                "elapsed_s": time.perf_counter() - t0,
            }
            print(f"  [{run_id}] milestone {claimed:,} tok at step {step}: "
                  f"val {vl:.4f}", flush=True)

    results["duration_s"] = time.perf_counter() - t0
    results["tokens_processed"] = batch_iter_tokens
    results["tok_per_s"] = batch_iter_tokens / results["duration_s"]
    results["epochs"] = batch_iter_tokens / len(train_ids)
    results["history"] = history
    results["final_weights_sha256"] = k.weights_sha256()
    save_weights(run_dir / "final.json", k,
                 extra={"run_id": run_id, "tokens": batch_iter_tokens})
    (run_dir / "run.json").write_text(json.dumps(results, indent=1) + "\n",
                                      encoding="utf-8")
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, choices=sorted(CONFIGS))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--tokens", type=int, default=5_000_000)
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--lr", type=float, default=0.05)
    ap.add_argument("--tag", default="")
    ap.add_argument("--milestones", default=",".join(str(m) for m in MILESTONES))
    ap.add_argument("--resume", default=None)
    ap.add_argument("--from-step", type=int, default=0)
    args = ap.parse_args()
    marks = [int(x) for x in args.milestones.split(",") if x]
    r = run_one(args.config, args.seed, args.tokens, batch_size=args.batch_size,
                lr=args.lr, milestones=marks, tag=args.tag,
                resume_from=Path(args.resume) if args.resume else None,
                from_step=args.from_step)
    print(json.dumps({k: v for k, v in r.items()
                      if k not in ("history", "milestones", "spec")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

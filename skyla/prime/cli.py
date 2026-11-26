"""Command line interface for SKYLA Prime: corpus, tokenizer, train, eval, sample.

Every stage is a subcommand so that a full training run is one reproducible
command with recorded inputs, not an interactive session. Requirement 7 of the
Prime directive is that training and evaluation are reproducible and
version-controlled; a CLI plus a manifest plus a config fingerprint is how that
is made checkable.

Usage:
    python -m skyla.prime.cli corpus   [--out DIR]
    python -m skyla.prime.cli tokenize [--vocab N] [--out DIR]
    python -m skyla.prime.cli train    [--steps N] [--out DIR]
    python -m skyla.prime.cli eval     [--ckpt DIR]
    python -m skyla.prime.cli sample   [--ckpt DIR] [--prompt TEXT]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

from skyla.prime.corpus import REPO_ROOT, build_corpus
from skyla.prime.model import (
    PrimeConfig,
    count_params,
    forward,
    load_params,
    params_fingerprint,
    save_params,
)
from skyla.prime.tokenizer import Tokenizer, train_bpe
from skyla.prime.train import TrainConfig, bits_per_byte, evaluate, train

DEFAULT_DIR = REPO_ROOT / "skyla" / "prime" / "artifacts"


def _data_paths(out: Path):
    return (out / "corpus.txt", out / "manifest.json",
            out / "tokenizer.json", out / "checkpoint")


# ---------------------------------------------------------------------------
# stages
# ---------------------------------------------------------------------------

def cmd_corpus(args) -> int:
    out = Path(args.out)
    m = build_corpus(out_dir=out)
    print(f"corpus: {m['n_files']} files, {m['n_chars']:,} chars, "
          f"{m['n_bytes']:,} bytes")
    print(f"sha256: {m['corpus_sha256']}")
    print(f"git commit: {m['git_commit'] or '(unknown)'}")
    print(f"license: {m['license']}")
    return 0


def cmd_tokenize(args) -> int:
    out = Path(args.out)
    corpus_path = out / "corpus.txt"
    if not corpus_path.exists():
        print(f"error: {corpus_path} missing; run the corpus stage first",
              file=sys.stderr)
        return 2
    text = corpus_path.read_text(encoding="utf-8")
    started = time.perf_counter()
    # Train merges on a prefix: BPE merge statistics converge long before the
    # whole corpus is consumed, and the full text is still encoded below.
    tok = train_bpe(text, vocab_size=args.vocab)
    elapsed = time.perf_counter() - started
    tok.save(out / "tokenizer.json")
    ids = tok.encode(text)
    ratio = len(text) / max(1, len(ids))
    print(f"vocab: {len(tok)}  merges: {len(tok.merges)}  "
          f"train time: {elapsed:.2f}s")
    print(f"encoded: {len(ids):,} tokens from {len(text):,} chars "
          f"({ratio:.2f} chars/token)")
    print(f"fingerprint: {tok.fingerprint()}")
    return 0


def cmd_train(args) -> int:
    out = Path(args.out)
    _, _, tok_path, ckpt_dir = _data_paths(out)
    for p in (out / "corpus.txt", tok_path):
        if not p.exists():
            print(f"error: {p} missing; run earlier stages first", file=sys.stderr)
            return 2

    text = (out / "corpus.txt").read_text(encoding="utf-8")
    tok = Tokenizer.load(tok_path)
    ids = tok.encode(text)

    # A contiguous split, not a shuffled one: a contiguous tail is a genuine
    # held-out region, whereas shuffling leaks near-duplicate passages across
    # the boundary and flatters the validation number.
    split = int(len(ids) * (1.0 - args.val_frac))
    train_ids, val_ids = ids[:split], ids[split:]

    cfg = PrimeConfig(vocab_size=len(tok), n_layer=args.layers,
                      n_head=args.heads, n_embd=args.embd,
                      block_size=args.block_size)
    tc = TrainConfig(steps=args.steps, batch_size=args.batch,
                     lr=args.lr, warmup=max(1, args.steps // 20),
                     eval_every=max(1, args.steps // 20), seed=args.seed,
                     log_every=max(1, args.steps // 20))

    print(f"model: {count_params(cfg):,} params "
          f"(L={cfg.n_layer} H={cfg.n_head} C={cfg.n_embd} "
          f"block={cfg.block_size} vocab={cfg.vocab_size})")
    print(f"data: {len(train_ids):,} train / {len(val_ids):,} val tokens")
    print(f"steps: {tc.steps}  batch: {tc.batch_size}  lr: {tc.lr}")
    sys.stdout.flush()

    result = train(cfg, train_ids, val_ids, tc, out_dir=ckpt_dir, verbose=True)

    # The honest end-to-end metric: nats/token scaled to the raw byte count.
    # Only the validation region counts, so this reflects held-out text.
    val_bytes = len(text[split:].encode()) if args.val_frac > 0 else 0
    final = result["history"][-1]
    if val_bytes and "val_loss" in final:
        n_val = result["history"][-1].get("val_tokens", len(val_ids) - 1)
        bpb = bits_per_byte(final["val_loss"], n_val, val_bytes)
        result["val_bits_per_byte"] = bpb
        print(f"\nval: loss {final['val_loss']:.4f} nats/token, "
              f"{bpb:.4f} bits/byte, "
              f"perplexity {math.exp(min(final['val_loss'], 700)):.1f}")

    print(f"elapsed: {result['elapsed_s']}s  "
          f"({result['tokens_per_s']} tok/s, {result['tokens_seen']:,} seen)")
    print(f"param fingerprint: {result['fingerprint']}")
    (out / "run_result.json").write_text(json.dumps(result, indent=2) + "\n")
    return 0


def cmd_eval(args) -> int:
    out = Path(args.out)
    ckpt = Path(args.ckpt) if args.ckpt else out / "checkpoint"
    cfg, params, meta = load_params(ckpt / "params.json")
    text = (out / "corpus.txt").read_text(encoding="utf-8")
    tok = Tokenizer.load(out / "tokenizer.json")
    ids = tok.encode(text)
    split = int(len(ids) * (1.0 - args.val_frac))
    val_ids = ids[split:]
    ev = evaluate(cfg, params, val_ids, val_ids[1:])
    val_bytes = len(text[split:].encode())
    bpb = bits_per_byte(ev["loss_nats_per_token"], ev["tokens"], val_bytes)
    print(f"checkpoint: {ckpt}")
    print(f"params: {count_params(cfg):,}  fingerprint: {meta.get('fingerprint','?')}")
    print(f"val tokens: {ev['tokens']:,}  val bytes: {val_bytes:,}")
    print(f"loss: {ev['loss_nats_per_token']:.4f} nats/token")
    print(f"perplexity: {ev['perplexity']:.2f}")
    print(f"bits/byte: {bpb:.4f}")
    return 0


def cmd_sample(args) -> int:
    """Greedy-by-temperature sampling, purely to show the model is real.

    Output quality at this parameter count is poor by design; this prints what
    the model actually produces rather than a curated example.
    """
    import random as _random
    from skyla.prime.model import softmax

    out = Path(args.out)
    ckpt = Path(args.ckpt) if args.ckpt else out / "checkpoint"
    cfg, params, _ = load_params(ckpt / "params.json")
    tok = Tokenizer.load(out / "tokenizer.json")
    rng = _random.Random(args.seed)

    ids = tok.encode(args.prompt) if args.prompt else [tok.vocab_size - 1]
    ctx = ids[-cfg.block_size:]
    for _ in range(args.tokens):
        logits, _ = forward(cfg, params, ctx)
        row = logits[-1]
        if args.temperature <= 0:
            nxt = max(range(len(row)), key=lambda v: row[v])
        else:
            probs = softmax([v / args.temperature for v in row])
            r = rng.random()
            acc = 0.0
            nxt = len(probs) - 1
            for v, p in enumerate(probs):
                acc += p
                if r <= acc:
                    nxt = v
                    break
        ids.append(nxt)
        ctx = ids[-cfg.block_size:]
    print(tok.decode(ids))
    return 0


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m skyla.prime.cli",
                                 description="SKYLA Prime training pipeline")
    ap.add_argument("--out", default=str(DEFAULT_DIR),
                    help="artifact directory (default: skyla/prime/artifacts)")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("corpus", help="build the corpus and provenance manifest")

    p = sub.add_parser("tokenize", help="train the byte-level BPE tokenizer")
    p.add_argument("--vocab", type=int, default=512)
    p.add_argument("--out", default=argparse.SUPPRESS)

    p = sub.add_parser("train", help="train the model from random initialisation")
    p.add_argument("--steps", type=int, default=600)
    p.add_argument("--batch", type=int, default=2)
    p.add_argument("--layers", type=int, default=3)
    p.add_argument("--heads", type=int, default=4)
    p.add_argument("--embd", type=int, default=48)
    p.add_argument("--block-size", type=int, default=64)
    p.add_argument("--lr", type=float, default=3e-3)
    p.add_argument("--seed", type=int, default=1337)
    p.add_argument("--val-frac", type=float, default=0.1)
    p.add_argument("--out", default=argparse.SUPPRESS)

    p = sub.add_parser("eval", help="evaluate a checkpoint on held-out text")
    p.add_argument("--ckpt", default=None)
    p.add_argument("--val-frac", type=float, default=0.1)
    p.add_argument("--out", default=argparse.SUPPRESS)

    p = sub.add_parser("sample", help="generate text from a checkpoint")
    p.add_argument("--ckpt", default=None)
    p.add_argument("--prompt", default="")
    p.add_argument("--tokens", type=int, default=120)
    p.add_argument("--temperature", type=float, default=0.8)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", default=argparse.SUPPRESS)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {"corpus": cmd_corpus, "tokenize": cmd_tokenize,
                "train": cmd_train, "eval": cmd_eval, "sample": cmd_sample}
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())

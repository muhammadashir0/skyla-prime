"""M15 generation evaluation over the pre-registered prompt set.

Generation is reported separately from prediction, because M14 demonstrated the
two can disagree completely: the model beat the byte bigram on bits/byte while
producing text no reader would call language. A low loss is not evidence of
generation and this file never treats it as such.

What is measured
----------------
For every prompt, several decoders, and every metric that distinguishes the
failure modes we actually saw:

  * greedy                — the argmax loop M14 showed
  * greedy, no-repeat-4   — the same logits with repeated 4-grams banned, which
                            isolates "loops because it is confident" from "loops
                            because the distribution is flat"
  * temperature 0.8, top-k 40 — a sampling decoder, for diversity

Metrics: distinct-token ratio, longest repeated n-gram, mean output entropy, mean
top-1 probability, and the fraction of output bytes that are replacement
characters (a tokenizer round-trip failure would show up there rather than as
unreadable text).

Judgement is deliberately not automated. Fluency and language consistency are
recorded as open fields for a human, and the report says NOT VERIFIED unless an
independent reviewer actually looked. An automated "quality score" would be a
number that looks like evidence and is not.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import kernel as K
from skyla.native.model import softmax
from skyla.native.prompts_m15 import PROMPTS, fingerprint as prompt_fingerprint
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train_kernel import load_weights

ROOT = Path(__file__).resolve().parents[1]
VOCAB = ROOT / "skyla/native/manifests/nvtok-v1.json"
SPECIALS = (256, 257, 258)


def logits(k, ids, ctx):
    seq = ids[-ctx:]
    lg = k.forward(seq, want_logits=True)
    return lg[-1]


def entropy(p):
    return -sum(x * math.log(x) for x in p if x > 0)


def generate(k, tok, prompt, n=60, decoder="greedy", temp=0.8, top_k=40,
             block=4, seed=0):
    ctx = k.T
    ids = list(tok.encode(prompt))
    out = []
    rng = random.Random(seed)
    ent, pmax = [], []
    for _ in range(n):
        z = list(logits(k, ids, ctx))
        if decoder == "norepeat" and block:
            for L in range(block, 0, -1):
                if len(ids) >= L:
                    suffix = ids[-L:]
                    for i in range(len(ids) - L):
                        if ids[i:i + L] == suffix:
                            z[ids[i + L]] = -1e9
        p = softmax(z)
        if decoder in ("greedy", "norepeat"):
            nxt = max(range(len(z)), key=lambda i: z[i])
        else:
            s = [v / temp for v in z]
            if top_k and top_k < len(s):
                order = sorted(range(len(s)), key=lambda i: -s[i])
                keep = set(order[:top_k])
                floor = min(s[i] for i in keep)
                s = [v if i in keep else floor - 1e9 for i, v in enumerate(s)]
            q = softmax(s)
            r = rng.random()
            acc = 0.0
            nxt = len(q) - 1
            for i, x in enumerate(q):
                acc += x
                if r <= acc:
                    nxt = i
                    break
        ent.append(entropy(p))
        pmax.append(max(p))
        if nxt in SPECIALS:
            continue
        ids.append(nxt)
        out.append(nxt)
    return {
        "token_ids": out,
        "text": tok.decode(out),
        "n_tokens": len(out),
        "distinct_ratio": len(set(out)) / len(out) if out else 0.0,
        "longest_repeat": longest_repeat(out),
        "mean_entropy": sum(ent) / len(ent) if ent else None,
        "mean_top1_prob": sum(pmax) / len(pmax) if pmax else None,
    }


def longest_repeat(ids):
    n = len(ids)
    best = 0
    for L in range(2, min(n, 16) + 1):
        seen = set()
        found = False
        for i in range(n - L + 1):
            g = tuple(ids[i:i + L])
            if g in seen:
                found = True
                break
            seen.add(g)
        if found:
            best = L
        else:
            break
    return best


def word_overlap(text, prompt):
    """Fraction of output words that appear in the prompt.

    A model that only echoes its input scores high here while producing nothing.
    """
    pw = set(prompt.lower().split())
    ow = text.lower().split()
    if not ow:
        return 0.0
    return sum(1 for w in ow if w in pw) / len(ow)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--prompts", default="all")
    ap.add_argument("--tokens", type=int, default=60)
    args = ap.parse_args()

    tok = NativeTokenizer.load(VOCAB)
    k = load_weights(Path(args.checkpoint))

    selected = PROMPTS
    if args.prompts != "all":
        wanted = set(args.prompts.split(","))
        selected = [p for p in PROMPTS if p["id"] in wanted]

    result = {
        "schema": "skyla-m15-generation-v1",
        "checkpoint": str(args.checkpoint),
        "model": {"vocab_size": k.V, "d_model": k.d, "n_layer": k.L,
                  "ctx": k.T, "params": k.n_params},
        "weights_sha256": k.weights_sha256(),
        "tokenizer_fingerprint": tok.fingerprint(),
        "prompt_fingerprint": prompt_fingerprint(),
        "n_tokens": args.tokens,
        "samples": [],
    }

    decoders = [("greedy", {}), ("norepeat", {"block": 4}),
                ("sample", {"temp": 0.8, "top_k": 40})]
    for p in selected:
        for name, kw in decoders:
            g = generate(k, tok, p["text"], n=args.tokens, decoder=name, **kw)
            g["word_overlap_with_prompt"] = word_overlap(g["text"], p["text"])
            try:
                body = g["text"].encode("utf-8").decode("utf-8")
                g["replacement_chars"] = body.count("\ufffd")
            except Exception:
                g["replacement_chars"] = None
            result["samples"].append({
                "prompt_id": p["id"], "language": p["language"],
                "domain": p["domain"], "prompt": p["text"],
                "decoder": name, **g})
            print(f"[{p['id']}/{name}] H={g['mean_entropy']:.3f} "
                  f"pmax={g['mean_top1_prob']:.3f} "
                  f"distinct={g['distinct_ratio']:.2f} "
                  f"rep={g['longest_repeat']} :: {g['text'][:70]!r}", flush=True)

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=1, ensure_ascii=False)
                              + "\n", encoding="utf-8")
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

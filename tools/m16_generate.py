"""M16 generation audit: the primary product test, applied to every arm.

Same pre-registered prompt set as M15 (`skyla/native/prompts_m15.py`, fingerprint
fixed before any M16 checkpoint existed), so M15 and M16 samples are directly
comparable and nothing was chosen after seeing results.

Why this is separate from the loss comparison
---------------------------------------------
M15's central lesson: loss improved by 0.82 bpb and generation did not become
language. A tokenizer that improves bpb must therefore not be credited with
improving generation until generation is measured. This tool measures it.

Judgement is deliberately not automated. Fluency is left to a human and the
report says NOT VERIFIED unless someone independent actually read the samples.

Usage: python tools/m16_generate.py [--arms ...]
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native.prompts_m15 import PROMPTS, fingerprint as prompt_fingerprint
from skyla.native.spm_bpe import MultilingualBPE
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train_kernel import load_weights

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "benchmarks/m16/generation"
SPECIALS = (256, 257, 258)
N_TOKENS = 60

TOKENIZERS = {
    "nvtok-v1": ROOT / "skyla/native/manifests/nvtok-v1.json",
    "nvspm-v1-1024": ROOT / "skyla/native/manifests/nvspm-v1-1024.json",
    "nvspm-v1-1536": ROOT / "skyla/native/manifests/nvspm-v1-1536.json",
    "nvspm-q50-1024": ROOT / "skyla/native/manifests/nvspm-q50-1024.json",
}


def load_tok(path: Path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("schema") == "skyla-m16-spm-v1":
        return MultilingualBPE.load(path)
    return NativeTokenizer.load(path)


def softmax(z):
    m = max(z)
    e = [math.exp(v - m) for v in z]
    s = sum(e)
    return [v / s for v in e]


def entropy(p):
    return -sum(x * math.log(x) for x in p if x > 0)


def gen(k, ids, ctx, *, n=N_TOKENS, temp=0.0, top_k=None, block_repeat=0,
        seed=0):
    rng = random.Random(seed)
    cur = list(ids)
    out = []
    ent, pmax = [], []
    for _ in range(n):
        lg = k.forward(cur[-ctx:], want_logits=True)[-1]
        z = list(lg)
        if block_repeat:
            for L in range(block_repeat, 0, -1):
                if len(cur) >= L:
                    suf = cur[-L:]
                    for i in range(len(cur) - L):
                        if cur[i:i + L] == suf:
                            z[cur[i + L]] = -1e9
        p = softmax(z)
        ent.append(entropy(p))
        pmax.append(max(p))
        if temp == 0.0:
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
        if nxt in SPECIALS:
            continue
        cur.append(nxt)
        out.append(nxt)
    return out, ent, pmax


def metrics(ids, tok):
    n = len(ids)
    if n == 0:
        return {"tokens": 0, "distinct": 0.0, "longest_repeat": 0}
    distinct = len(set(ids)) / n
    longest = 0
    for L in range(2, min(n, 16) + 1):
        seen = set()
        rep = False
        for i in range(n - L + 1):
            g = tuple(ids[i:i + L])
            if g in seen:
                rep = True
                break
            seen.add(g)
        if rep:
            longest = L
        else:
            break
    return {"tokens": n, "distinct": round(distinct, 3), "longest_repeat": longest}


DECODERS = {
    "greedy": dict(temp=0.0),
    "norepeat": dict(temp=0.0, block_repeat=4),
    "sample": dict(temp=0.8, top_k=40, seed=7),
}


def run_arm(name: str, seed: int = 1) -> dict:
    tok = load_tok(TOKENIZERS[name])
    run_dir = ROOT / f"benchmarks/m16/runs/{name}-s{seed}"
    k = load_weights(run_dir / "final.json")
    header = json.loads((run_dir / "final.json").read_text(encoding="utf-8"))
    ctx = k.T
    samples = []
    for pr in PROMPTS:
        pids = tok.encode(pr["text"])
        for dname, kw in DECODERS.items():
            ids, ent, pmax = gen(k, pids, ctx, **kw)
            text = tok.decode(ids)
            m = metrics(ids, tok)
            samples.append({
                "prompt_id": pr["id"], "language": pr.get("language", ""),
                "domain": pr.get("domain", ""), "prompt": pr["text"],
                "decoder": dname, "text": text,
                "token_text": [tok.decode([t]) for t in ids],
                "mean_entropy": round(sum(ent) / len(ent), 4) if ent else None,
                "mean_pmax": round(sum(pmax) / len(pmax), 4) if pmax else None,
                "replacement_chars": text.count("\ufffd"),
                **m,
            })
    rec = {
        "schema": "skyla-m16-generation-v1",
        "arm": name, "seed": seed,
        "tokenizer_fingerprint": tok.fingerprint(),
        "vocab_size": tok.vocab_size,
        "checkpoint": str(run_dir / "final.json"),
        "weights_sha256": header["weights_sha256"],
        "prompt_fingerprint": prompt_fingerprint(),
        "n_tokens": N_TOKENS,
        "samples": samples,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{name}-s{seed}.json"
    p.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    print(f"wrote {p} ({len(samples)} samples)", flush=True)
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", default=",".join(TOKENIZERS))
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    for a in [x for x in args.arms.split(",") if x]:
        run_arm(a, args.seed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

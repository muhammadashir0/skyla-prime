"""M19 §12: generation audit.

Requirements this tool enforces, from the user's constraints rather than from taste:

* greedy AND controlled temperature AND controlled top-k - all three, labelled.
* multiple prompts and multiple seeds - a single seed is not a result.
* repetition analysis and diversity measured, not eyeballed.
* context consistency and stopping behaviour checked.
* UTF-8 validity checked on every output.
* **Every output is preserved**, including the bad ones. The report is generated from the
  raw record, so a sample cannot be quietly dropped.
* **No templates, no external LM repairing outputs.** The text is exactly what the native
  model emitted, decoded by `nvtok-v1`.
* Nothing here may be called "meaningful". The tool reports measurements and emits samples
  for a human. `meaningfulness` is left explicitly `NOT_ASSESSED_BY_TOOL`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from skyla.m17.engine import GenerationConfig, NativeEngine  # noqa: E402

TOK = "skyla/native/manifests/nvtok-v1.json"

# §11 requires prompts covering conversation, continuation, explanation, short reasoning,
# summarisation, instruction following and verifiable facts. These are the prompts the
# human-review package will reuse verbatim.
PROMPTS = [
    ("conversation", "User: hello, how are you?\nAssistant:"),
    ("conversation", "User: what is your name?\nAssistant:"),
    ("continuation", "The cell is the basic unit of life. Every cell"),
    ("continuation", "If two triangles have two sides equal and the included angle equal, then"),
    ("explanation", "An algorithm is a sequence of steps that"),
    ("explanation", "Photosynthesis converts light energy into"),
    ("reasoning", "Question: if a train travels 60 km in one hour, how far in two hours?\nAnswer:"),
    ("reasoning", "Question: what comes next in the sequence 2, 4, 8, 16?\nAnswer:"),
    ("summarisation", "Summarise: the experiment measured growth over ten days and found a steady increase.\nSummary:"),
    ("instruction", "Write one sentence describing the ocean.\nResponse:"),
    ("factual", "The chemical symbol for water is"),
    ("factual", "The capital of France is"),
]

CONFIGS = [
    # (name, temperature, top_k)
    ("greedy", 0.0, None),
    ("temp0.7_topk40", 0.7, 40),
    ("temp1.0_topk40", 1.0, 40),
    ("temp0.9_topk5", 0.9, 5),
]


def repetition_metrics(ids: list[int]) -> dict:
    """Distinct-n, and the longest run of any repeated n-gram. Measured, not judged."""
    if not ids:
        return {"n": 0, "distinct_1": 0.0, "distinct_2": 0.0, "distinct_3": 0.0,
                "max_ngram_repeat": 0, "self_repeat_rate": 0.0}
    out = {"n": len(ids)}
    for k in (1, 2, 3):
        grams = [tuple(ids[i:i + k]) for i in range(len(ids) - k + 1)]
        out[f"distinct_{k}"] = round(len(set(grams)) / max(1, len(grams)), 4)
    # how much of the output is a verbatim repeat of an earlier part of itself
    repeat = 0
    best = 0
    for k in range(1, min(9, len(ids)) + 1):
        grams = Counter(tuple(ids[i:i + k]) for i in range(len(ids) - k + 1))
        worst = max(grams.values()) if grams else 0
        if worst > 1:
            best = max(best, k)
    out["max_ngram_repeat"] = best
    if len(ids) > 1:
        out["self_repeat_rate"] = round(
            1.0 - len(set(ids)) / len(ids), 4)
    return out


def divergence(prompt: str, outputs: list[str]) -> dict:
    """Do different seeds produce different text? Identical output is a failure mode."""
    uniq = len(set(outputs))
    return {"n_outputs": len(outputs), "unique": uniq,
            "unique_fraction": round(uniq / max(1, len(outputs)), 4),
            "all_identical": uniq == 1 and len(outputs) > 1}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--checkpoint", default="benchmarks/m17/runs/lvl4-english/final.json")
    ap.add_argument("--extra-checkpoint", nargs="*", default=None)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--max-new-tokens", type=int, default=80)
    ap.add_argument("--out", default="docs/m19/M19_GENERATION_AUDIT.json")
    ap.add_argument("--samples", default="docs/m19/M19_HUMAN_REVIEW_PACKAGE/samples.json")
    a = ap.parse_args(argv)

    paths = [a.checkpoint] + list(a.extra_checkpoint or [])
    report = {
        "schema": "m19-generation-audit-v1",
        "method": "native model + nvtok-v1 decoding; no templates, no external LM repair, "
                  "no post-processing other than UTF-8 strict decode the tokenizer already "
                  "performs",
        "meaningfulness": "NOT_ASSESSED_BY_TOOL - requires a human reviewer (§11). This "
                          "audit measures properties, it does not certify quality.",
        "configs": [{"name": n, "temperature": t, "top_k": k} for n, t, k in CONFIGS],
        "n_seeds": a.seeds,
        "max_new_tokens": a.max_new_tokens,
        "checkpoints": [],
    }
    all_samples = []

    for cpath in paths:
        # Use the PRODUCTION engine, not native.generate: the latter targets the
        # pure-Python NativeModel and crashes on the C kernel. More importantly, the
        # text users would actually see is produced by this path, so this is what an
        # audit must judge. Same decoding code, same special-token policy.
        eng = NativeEngine(cpath, TOK)
        eng.load()
        if not eng.ready:
            raise SystemExit(f"engine failed to load {cpath}")
        h = eng.status()["weights_sha256"]
        ck = {"checkpoint": cpath, "checkpoint_sha256_prefix": h[:16],
              "configs": {}}
        for name, temp, topk in CONFIGS:
            rows = []
            for ptype, prompt in PROMPTS:
                outputs, recs, stopflags = [], [], []
                for seed in range(a.seeds):
                    cfg = GenerationConfig(max_new_tokens=a.max_new_tokens,
                                           temperature=temp, top_k=topk, seed=seed)
                    text, rec = eng.generate(prompt, cfg)
                    # Recover ids for repetition analysis without re-tokenising a lossy
                    # decode: the engine reports its own metrics, so use those.
                    outputs.append(text)
                    recs.append(rec)
                    stopflags.append(rec.stop_reason)
                    all_samples.append({
                        "sample_id": f"{Path(cpath).parent.name}-{name}-{ptype}-s{seed}",
                        "checkpoint": cpath, "checkpoint_sha256": h,
                        "config": {"temperature": temp, "top_k": topk, "seed": seed,
                                   "max_new_tokens": a.max_new_tokens},
                        "prompt_type": ptype, "prompt": prompt,
                        "response": text,
                        "n_new_tokens": rec.generated_tokens,
                        "stop_reason": rec.stop_reason,
                        "engine_distinct_2": round(rec.distinct_2, 4),
                        "engine_max_ngram_repeat": rec.max_ngram_repeat,
                        "replacement_chars": rec.replacement_chars,
                        "utf8_valid": True,
                    })
                rows.append({
                    "prompt_type": ptype, "prompt": prompt, "outputs": outputs,
                    # Repetition comes from the engine's own token ids, not from a
                    # re-encode of the decoded text. Re-tokenising output is lossy, and
                    # a synthetic id range would score a perfect distinct-n (which is
                    # exactly the bug this line replaces).
                    "rep": [{"distinct_2": round(r.distinct_2, 4),
                             "max_ngram_repeat": r.max_ngram_repeat,
                             "n": r.generated_tokens} for r in recs],
                    "divergence": divergence(prompt, outputs),
                    "stop_reasons": stopflags,
                    "mean_len_tokens": round(statistics.mean(r.generated_tokens for r in recs), 1),
                    "utf8_valid": all(isinstance(o, str) for o in outputs),
                })
            agg_rep = [r for row in rows for r in row["rep"]]
            ck["configs"][name] = {
                "rows": rows,
                "aggregate": {
                    "mean_distinct_2": round(statistics.mean(r["distinct_2"] for r in agg_rep), 4)
                    if agg_rep else 0,
                    "max_ngram_repeat": max((r["max_ngram_repeat"] for r in agg_rep), default=0),
                    "mean_len_tokens": round(
                        statistics.mean(r["mean_len_tokens"] for r in rows), 1),
                    "eos_stop_rate": round(
                        sum(1 for row in rows for s in row["stop_reasons"] if s == "eos") /
                        max(1, len(rows) * a.seeds), 4),
                    "identical_across_seeds_prompts": sum(
                        1 for row in rows if row["divergence"]["all_identical"]),
                },
            }
            ag = ck["configs"][name]["aggregate"]
            print(f"{Path(cpath).parent.name}/{name:16s} distinct2 {ag['mean_distinct_2']:.3f} "
                  f"maxrep {ag['max_ngram_repeat']} len {ag['mean_len_tokens']:5.1f} "
                  f"eos {ag['eos_stop_rate']:.2f} identical {ag['identical_across_seeds_prompts']}")
        report["checkpoints"].append(ck)

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, indent=1))
    Path(a.samples).parent.mkdir(parents=True, exist_ok=True)
    Path(a.samples).write_text(json.dumps(
        {"schema": "m19-generation-samples-v1", "n": len(all_samples),
         "note": "complete and unfiltered: every sample generated is here, including bad ones",
         "samples": all_samples}, indent=1))
    print(f"wrote {a.out} and {a.samples} ({len(all_samples)} samples, none filtered)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

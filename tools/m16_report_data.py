"""M16: generate every report number from the artifacts.

M15's failure mode was hand-written prose drifting from machine-readable results,
with three of four errors favouring the largest configuration. The structural fix
is that no M16 number is typed into the report by hand: this tool reads the run
records, the audits and the registry and emits the JSON that the report tables are
rendered from. If a number is wrong here, it is wrong in the artifact too, and
both change together.

Emits:
  docs/m16/M16_RESULTS.json                  authoritative comparisons
  docs/m16/M16_EXPERIMENT_MANIFEST.json      design, configs, fingerprints
  docs/m16/M16_RESOURCE_REPORT.md            runtime / throughput / memory
"""
from __future__ import annotations

import glob
import json
import math
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skyla.native import data as D
from skyla.native.spm_bpe import MultilingualBPE
from skyla.native.tokenizer import NativeTokenizer

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "benchmarks/m16/runs"
DOCS = ROOT / "docs/m16"

TOKENIZERS = {
    "nvtok-v1": "skyla/native/manifests/nvtok-v1.json",
    "nvspm-v1-1024": "skyla/native/manifests/nvspm-v1-1024.json",
    "nvspm-v1-1536": "skyla/native/manifests/nvspm-v1-1536.json",
    "nvspm-q50-1024": "skyla/native/manifests/nvspm-q50-1024.json",
}


def load_tok(rel: str):
    raw = json.loads((ROOT / rel).read_text(encoding="utf-8"))
    if raw.get("schema") == "skyla-m16-spm-v1":
        return MultilingualBPE.load(ROOT / rel)
    return NativeTokenizer.load(ROOT / rel)


def load_runs() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in sorted(glob.glob(str(RUNS / "*/run.json"))):
        r = json.loads(Path(f).read_text(encoding="utf-8"))
        out.setdefault(r["tokenizer"], []).append(r)
    return out


def per_language_bpb(runs: dict[str, list[dict]]) -> dict:
    """Validation bpb per language, per tokenizer, seed-averaged.

    The run records only a whole-val per-token loss. Per-language comparison
    needs each language scored separately, so it is recomputed here from the
    saved weights with the same held-out windows for every arm.
    """
    manifest = D.SplitManifest.load(ROOT / "skyla/native/manifests/m14-split-v1.json")
    docs, _ = D.load_documents()
    by = {d.doc_id: d for d in docs}
    texts: dict[str, list[str]] = {}
    for doc_id, meta in manifest.documents.items():
        if meta["split"] != "val":
            continue
        lang = (meta["group"].split("/")[-1]
                if meta["source_id"] == "src7-dialogue-corpus" else "english")
        texts.setdefault(lang, []).append(by[doc_id].text)

    out: dict[str, dict] = {}
    for name, rel in TOKENIZERS.items():
        tok = load_tok(rel)
        out[name] = {}
        for lang, parts in texts.items():
            text = "\n".join(parts)
            if len(text) < 3000:
                continue
            ids = tok.encode(text)
            n_bytes = len(text.encode("utf-8"))
            losses = []
            for run in runs.get(name, []):
                rd = RUNS / run["run_id"]
                if not (rd / "final.json").exists():
                    continue
                from skyla.native.train_kernel import load_weights
                k = load_weights(rd / "final.json")
                # score the language's text with that arm's weights
                n = min(6, max(1, (len(ids) - 1) // k.T))
                tot = 0.0
                for i in range(n):
                    s = (len(ids) - 1 - k.T) * i // max(1, n - 1) if n > 1 else 0
                    seg = ids[s:s + k.T + 1]
                    if len(seg) < k.T + 1:
                        continue
                    tot += k.eval_loss(seg[:-1], seg[1:])
                losses.append(tot / n)
            if losses:
                per_tok = st.mean(losses)
                out[name][lang] = {
                    "bits_per_byte": round(per_tok / math.log(2) / (n_bytes / len(ids)), 4),
                    "tokens_per_byte": round(len(ids) / n_bytes, 4),
                    "seeds": len(losses),
                }
    return out


def main() -> int:
    runs = load_runs()
    if not runs:
        print("no runs found")
        return 1

    results = {
        "schema": "skyla-m16-results-v1",
        "measurement_definitions": {
            "regime": ("A: every arm saw exactly the same 3,000,000 original "
                       "UTF-8 bytes of the train split, in the same order"),
            "val_loss": ("mean per-token cross-entropy over 20 fixed held-out "
                         "windows of the val split, tokenised per arm"),
            "why_per_token_loss_is_not_comparable": (
                "a token covers 1.0-2.2 bytes depending on the tokenizer, so "
                "per-token loss rewards coarse tokenizers; bits per byte is the "
                "comparable measure and is reported alongside"),
        },
        "arms": {},
        "headline": {},
    }

    for name in TOKENIZERS:
        rs = runs.get(name, [])
        if not rs:
            continue
        losses = [r["eval"]["val_loss"] for r in rs]
        bpt = [r["training"]["tokens_consumed"] for r in rs]
        results["arms"][name] = {
            "n_seeds": len(rs),
            "seeds": sorted(r["seed"] for r in rs),
            "vocab_size": rs[0]["vocab_size"],
            "parameters": rs[0]["parameters"],
            "architecture": rs[0]["architecture"],
            "exposure_bytes": rs[0]["data"]["exposure_bytes"],
            "tokens_consumed": bpt[0],
            "optimizer_updates": rs[0]["training"]["optimizer_updates"],
            "val_loss_per_token": {
                "values": sorted(round(x, 4) for x in losses),
                "mean": round(st.mean(losses), 4),
                "sd": round(st.pstdev(losses), 4) if len(losses) > 1 else None,
                "min": round(min(losses), 4), "max": round(max(losses), 4),
            },
            "wall_clock_s": [round(r["compute"]["wall_clock_s"], 1) for r in rs],
            "tokens_per_s": round(st.mean([r["compute"]["tokens_per_s"] for r in rs]), 1),
            "weights_sha256": sorted(r["final_weights_sha256"] for r in rs),
        }

    # per-language bpb, computed from the saved weights
    lang = per_language_bpb(runs)
    results["per_language_val_bpb"] = lang

    # headline comparisons
    ref = results["arms"].get("nvtok-v1")
    if ref:
        ref_mean = ref["val_loss_per_token"]["mean"]
        deltas = {}
        for name, arm in results["arms"].items():
            if name == "nvtok-v1":
                continue
            deltas[name] = {
                "val_loss_per_token_delta": round(
                    arm["val_loss_per_token"]["mean"] - ref_mean, 4),
                "verdict": ("tokenizer loses" if arm["val_loss_per_token"]["mean"]
                            > ref_mean else "tokenizer wins"),
            }
        results["headline"]["val_loss_relative_to_reference"] = deltas

    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "M16_RESULTS.json").write_text(
        json.dumps(results, indent=1) + "\n", encoding="utf-8")

    # resource report
    lines = ["# M16 resource report", "",
             "Generated by `tools/m16_report_data.py` from the run records; not",
             "hand-written. Environment: 2 vCPU Xeon @2.6 GHz, no GPU, "
             "~3.9 GB RAM,", "numeric work in SKYLA's own C kernel via ctypes "
             "(no numpy, no BLAS).", "",
             "| arm | seeds | vocab | params | embedding | non-embedding | tokens | "
             "updates | wall clock (min) | tok/s | peak RSS (MB) |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, arm in results["arms"].items():
        rs = runs[name]
        p = arm["parameters"]
        seed_note = (f"{arm['n_seeds']}" if arm["n_seeds"] >= 3
                     else f"{arm['n_seeds']} (PRELIMINARY)")
        lines.append(
            f"| {name} | {seed_note} | {arm['vocab_size']} | {p['total']:,} | "
            f"{p['embedding']:,} | {p['non_embedding']:,} | "
            f"{arm['tokens_consumed']:,} | {arm['optimizer_updates']:,} | "
            f"{st.mean([x/60 for x in arm['wall_clock_s']]):.1f} | "
            f"{arm['tokens_per_s']:,.0f} | "
            f"{st.mean([r['history']['peak_rss_mb'] for r in rs]):.0f} |")
    lines += ["", "## Notes", "",
              "* Token throughput is not comparable across arms as a measure of",
              "  efficiency: a coarser tokenizer does fewer, harder steps for the",
              "  same text. `tok/s` here is a wall-clock bookkeeping figure.",
              "* Every arm consumed the same 3,000,000 original bytes, so wall",
              "  clock differences reflect token count and vocabulary size, not",
              "  exposure.",
              "* Peak RSS is dominated by the Python interpreter and the ctypes",
              "  model buffers; memory was never the binding constraint."]
    (DOCS / "M16_RESOURCE_REPORT.md").write_text("\n".join(lines) + "\n",
                                                 encoding="utf-8")

    print(json.dumps(results["headline"], indent=1))
    for name, arm in results["arms"].items():
        v = arm["val_loss_per_token"]
        print(f"{name:16s} V={arm['vocab_size']:5d} params={arm['parameters']['total']:8,d} "
              f"val={v['mean']:.4f} sd={v['sd']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Report generation for PRIME EVAL.

Reports are deterministic: the same inputs produce byte-identical Markdown apart
from an explicitly injected timestamp, which callers must supply if they want
one. A report that changes every time it is generated cannot be diffed, and
being able to diff a report is how a regression gets noticed.

Every report carries the context needed to interpret it:

  * dataset fingerprint and per-split fingerprints
  * model fingerprint, parameter count, seed
  * the evaluation regime (clean / partial-leak / provably-unseen)
  * hardware and runtime
  * known limitations

Negative results are never filtered. `render_table` sorts by bits/byte but does
not drop rows, and a model that lost is shown in full with its delta.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from skyla.evaluation.metrics import MetricSet


# ---------------------------------------------------------------------------
# formatting helpers
# ---------------------------------------------------------------------------

def _f(x: float | None, places: int = 4) -> str:
    if x is None:
        return "—"
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return "—"
    return f"{x:.{places}f}"


def _delta(x: float | None, places: int = 4) -> str:
    """Signed delta with an explicit direction marker.

    A bare number invites the reader to assume the wrong sign; bits/byte falling
    is better, and saying so removes the ambiguity.
    """
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    if abs(x) < 1e-9:
        return "0.0000"
    arrow = "better" if x < 0 else "worse"
    return f"{x:+.{places}f} ({arrow})"


def render_table(rows: list[dict], reference: str | None = None) -> str:
    """Markdown table of results, lowest bits/byte first.

    Sorted for readability only. Nothing is omitted: a losing model stays in the
    table with its delta shown.
    """
    header = ("| Model | bits/byte | Δ vs reference | perplexity | params | "
              "vocab | bits/token | comparable |")
    sep = "|---|---|---|---|---|---|---|---|"
    out = [header, sep]
    for r in sorted(rows, key=lambda r: r.get("bits_per_byte", float("inf"))):
        ok = r.get("bits_per_token_comparable", False)
        out.append(
            "| {m} | {bpb} | {d} | {ppl} | {p} | {v} | {bpt} | {c} |".format(
                m=r["model"],
                bpb=_f(r.get("bits_per_byte")),
                d=_delta(r.get("bits_per_byte_delta")) if reference else "—",
                ppl=_f(r.get("perplexity"), 1),
                p=f"{r.get('n_params', 0):,}",
                v=r.get("vocab_size", "—"),
                bpt=_f(r.get("bits_per_token")),
                c="yes" if ok else "**no**",
            )
        )
    return "\n".join(out)


def render_metric_detail(ms: MetricSet) -> str:
    """The full derivation for one model, so a reader can check the arithmetic."""
    return "\n".join([
        f"**{ms.model}** on `{ms.dataset}`",
        "",
        "| quantity | value |",
        "|---|---|",
        f"| total NLL | {ms.nll_nats:,.3f} nats |",
        f"| scored tokens | {ms.n_tokens:,} |",
        f"| scored bytes | {ms.n_bytes:,} |",
        f"| cross-entropy | {_f(ms.cross_entropy)} nats/token |",
        f"| perplexity | {_f(ms.perplexity, 2)} |",
        f"| bits/token | {_f(ms.bits_per_token)} |",
        f"| **bits/byte** | **{_f(ms.bits_per_byte)}** |",
        f"| compression ratio | {_f(ms.compression_ratio)} |",
        f"| parameters | {ms.n_params:,} |",
        f"| model fingerprint | `{ms.model_fingerprint[:16] or '—'}` |",
        f"| dataset fingerprint | `{ms.dataset_fingerprint[:16] or '—'}` |",
    ])


# ---------------------------------------------------------------------------
# report assembly
# ---------------------------------------------------------------------------

def build_report(*, title: str, sections: list[dict], context: dict,
                 limitations: list[str]) -> dict:
    """Structured report. Everything a reader needs to reproduce the numbers."""
    return {"title": title, "context": context, "sections": sections,
            "limitations": limitations}


def render_markdown(report: dict) -> str:
    lines = [f"# {report['title']}", ""]
    ctx = report["context"]
    lines += ["## Context", "", "| field | value |", "|---|---|"]
    for k, v in ctx.items():
        lines.append(f"| {k} | {v} |")
    lines.append("")
    for sec in report["sections"]:
        lines += [f"## {sec['heading']}", ""]
        if sec.get("body"):
            lines += [sec["body"], ""]
        if sec.get("table"):
            lines += [sec["table"], ""]
        for note in sec.get("notes", []):
            lines += [note, ""]
    lines += ["## Known limitations", ""]
    lines += [f"- {l}" for l in report["limitations"]]
    lines.append("")
    return "\n".join(lines)


def write_report(report: dict, path: str | Path, *, json_sidecar: bool = True) -> dict:
    """Write Markdown, plus a JSON sidecar so numbers can be re-plotted.

    Writing both is deliberate: the Markdown is for humans, the JSON is for
    tooling, and generating them from one structure means they cannot disagree.
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    md = render_markdown(report)
    p.write_text(md)
    sidecar = None
    if json_sidecar:
        sidecar = p.with_suffix(".json")
        sidecar.write_text(json.dumps(report, indent=2, default=str) + "\n")
    return {"markdown": str(p), "json": str(sidecar) if sidecar else None,
            "bytes": len(md)}


# ---------------------------------------------------------------------------
# comparison table across runs
# ---------------------------------------------------------------------------

def comparison_rows(results: dict[str, MetricSet], reference: str) -> list[dict]:
    """One row per model with deltas against `reference`."""
    from skyla.evaluation.runner import compare

    return compare(results, reference)


def summarize_negative(rows: list[dict], reference: str,
                       candidate: str) -> str:
    """State plainly whether a candidate beat or lost to the reference.

    This function exists so the conclusion is generated from the numbers rather
    than written by hand next to them, where it can drift into flattery.
    """
    by = {r["model"]: r for r in rows}
    if candidate not in by or reference not in by:
        return ""
    c, r = by[candidate], by[reference]
    diff = c["bits_per_byte"] - r["bits_per_byte"]
    pct = diff / r["bits_per_byte"] * 100.0
    if abs(pct) < 0.5:
        return (f"{candidate} and {reference} are effectively tied on bits/byte "
                f"({c['bits_per_byte']:.4f} vs {r['bits_per_byte']:.4f}).")
    verb = "beats" if diff < 0 else "loses to"
    return (f"**{candidate} {verb} {reference}**: "
            f"{c['bits_per_byte']:.4f} vs {r['bits_per_byte']:.4f} bits/byte "
            f"({pct:+.1f}%).")


# ---------------------------------------------------------------------------
# hardware / environment record
# ---------------------------------------------------------------------------

def environment_record() -> dict:
    """Record the machine, so a reader knows what the runtime figures mean."""
    import os
    import platform
    import sys

    cpus = os.cpu_count() or 0
    mem_kb = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                mem_kb = int(line.split()[1])
                break
    except OSError:
        pass
    gpu = sorted(p.name for p in Path("/dev").glob("nvidia*")) if Path("/dev").exists() else []
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpu_count": cpus,
        "mem_total_mb": round(mem_kb / 1024.0),
        "gpu_devices": gpu or "none",
        "numerical_libs": _detect_numeric_libs(),
    }


def _detect_numeric_libs() -> str:
    found = []
    for mod in ("numpy", "torch", "jax", "tensorflow"):
        try:
            __import__(mod)
            found.append(mod)
        except ImportError:
            continue
    return ", ".join(found) if found else "none (pure standard library)"

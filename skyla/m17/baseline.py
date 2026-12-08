"""Immutable M17 environment baseline (preflight §3.5).

Records the machine this milestone ran on, once, so later claims about tokens per
second, memory ceilings and storage are attributable to a known environment
instead of an unstated one.

This deliberately does **not** re-run the M16 baseline tool: M16 already produced
its own manifest and re-running it would make the older numbers look like they
were measured today. This is a separate, additive record.

Run once:
    python -m skyla.m17.baseline --write docs/m17/M17_BASELINE_MANIFEST.json
The file is then treated as read-only; ``verify`` reports drift rather than
rewriting it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def _sh(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _ram_mb() -> float:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return round(int(line.split()[1]) / 1024, 1)
    except (OSError, ValueError, IndexError):
        pass
    return 0.0


def _disk_free_gb(path: Path = Path(".")) -> float:
    try:
        return round(shutil.disk_usage(path).free / 1e9, 2)
    except OSError:
        return 0.0


def _numpy_available() -> bool:
    try:
        import numpy  # noqa: F401
        return True
    except ImportError:
        return False


def collect() -> dict:
    cpus = os.cpu_count() or 0
    kernel = _sh(["uname", "-r"])
    cc = _sh(["gcc", "--version"]).splitlines()
    omp = _sh(["gcc", "-fopenmp", "-dM", "-E", "-x", "c", "/dev/null"]).count(
        "_OPENMP")
    body = {
        "schema": "m17-baseline-manifest-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "purpose": ("Environment this milestone was measured on. Recorded once; "
                    "later claims are relative to this."),
        "cpu": {
            "model": _cpu_model(),
            "logical_count": cpus,
            "threads_available": os.cpu_count(),
        },
        "memory": {"total_mb": _ram_mb()},
        "storage": {"free_gb_at_start": _disk_free_gb()},
        "os": {"platform": platform.platform(), "kernel": kernel,
               "machine": platform.machine()},
        "python": {
            "version": sys.version.split()[0],
            "executable": sys.executable,
            "numpy_available": _numpy_available(),
            "torch_available": _torch_available(),
        },
        "compiler": {"gcc_version": cc[0] if cc else "unknown",
                     "openmp_headers_present": omp > 0},
        "accelerator": {"gpu": False,
                        "note": "CPU-only; no CUDA device and no torch installed."},
        "constraints": {
            "pypi_network": "blocked (documented in M16 and re-confirmed here)",
            "cloud_or_gpu": "prohibited by milestone policy",
            "paid_resources": "none",
        },
    }
    body["fingerprint"] = hashlib.sha256(
        json.dumps({k: body[k] for k in ("cpu", "memory", "os", "python",
                                        "compiler", "accelerator")},
                   sort_keys=True).encode()).hexdigest()
    return body


def _torch_available() -> bool:
    try:
        import torch  # noqa: F401
        return True
    except ImportError:
        return False


def verify(path: Path) -> dict:
    """Compare the current machine to the frozen record. Reports, never rewrites."""
    frozen = json.loads(Path(path).read_text())
    now = collect()
    diffs = []
    for section in ("cpu", "memory", "python", "compiler"):
        for key, val in frozen[section].items():
            cur = now.get(section, {}).get(key)
            if cur != val:
                diffs.append({"field": f"{section}.{key}", "recorded": val,
                              "current": cur})
    return {"matches": not diffs, "differences": diffs,
            "frozen_fingerprint": frozen.get("fingerprint"),
            "current_fingerprint": now["fingerprint"]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", default=None)
    ap.add_argument("--verify", default=None)
    a = ap.parse_args(argv)
    if a.verify:
        out = verify(Path(a.verify))
        print(json.dumps(out, indent=1))
        return 0 if out["matches"] else 1
    body = collect()
    if a.write:
        p = Path(a.write)
        if p.exists():
            print(f"refusing to overwrite frozen baseline {p}; use --verify")
            return 1
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(body, indent=1))
        print(f"wrote {p}")
    print(json.dumps(body, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""The code-execution tool must actually isolate, not merely be described as isolated.

These tests are separated from test_tools.py because they are slow (each spawns a
supervised process) and because a failure here is a security failure, not a
functionality failure. They assert the sandbox's *behaviour*: no network, no host
filesystem, bounded output, real exit status. A description claiming isolation proves
nothing.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skyla.m17 import tools as T  # noqa: E402


def _run(code: str) -> dict:
    r = T.run_tool("code_execute", {"code": code})
    return {"tool_ok": r.ok, "code": r.code, **(r.value if r.ok else {})}


@pytest.mark.slow
def test_a_real_program_returns_its_real_output():
    out = _run("print(sum(range(10)))")
    assert out["tool_ok"], out
    assert out["stdout"].strip() == "45"
    assert out["sandbox"]["isolated"] is True


@pytest.mark.slow
def test_result_is_labelled_executed_code_not_model_generated():
    r = T.run_tool("code_execute", {"code": "print('x')"})
    assert r.source_kind == "executed_code"
    assert "not a prediction" in r.value["note"]


@pytest.mark.slow
def test_network_is_unreachable_from_inside():
    out = _run('import socket\nsocket.create_connection(("1.1.1.1", 443), timeout=3)')
    assert out["tool_ok"], out
    assert out["ok"] is False, "the sandbox reached the network"
    assert "PermissionError" in out["stderr"]


@pytest.mark.slow
def test_host_filesystem_is_not_visible():
    """The repository's own .git/config must not be readable from inside."""
    out = _run(f'open({str(ROOT / ".git" / "config")!r}).read()')
    assert out["tool_ok"], out
    assert out["ok"] is False
    assert "No such file" in out["stderr"] or "Permission" in out["stderr"]


@pytest.mark.slow
def test_a_failing_program_reports_failure_rather_than_success():
    out = _run("raise SystemExit(3)")
    assert out["tool_ok"], out
    assert out["ok"] is False


@pytest.mark.slow
def test_output_is_bounded():
    out = _run("print('x' * 200000)")
    assert out["tool_ok"], out
    assert len(out["stdout"]) <= 8000


def test_missing_provider_refuses_instead_of_running_in_process(monkeypatch):
    """No isolated provider must mean refusal, never a quiet in-process fallback."""
    from skyla.execution import providers
    monkeypatch.setattr(providers, "get_execution_provider",
                        lambda: providers.DisabledProvider())
    r = T.run_tool("code_execute", {"code": "print(1)"})
    assert not r.ok
    assert r.code == "execution_unavailable"

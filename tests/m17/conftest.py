"""M17 test fixtures: a real logged-in principal, not a patched dependency."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def _app_client():
    from skyla.api.app import app
    return TestClient(app)


@pytest.fixture(scope="module")
def _make_user(_app_client):
    from skyla.api.app import auth

    def make(prefix: str) -> dict:
        name = f"{prefix}_{uuid.uuid4().hex[:8]}"
        auth.create_user(name, "M17-Test-Pass-2026", "operator")
        r = _app_client.post("/api/auth/login",
                             json={"username": name,
                                   "password": "M17-Test-Pass-2026"})
        assert r.status_code == 200, r.text
        tok = r.json()["token"]
        return {"Authorization": f"Bearer {tok}"}

    return make


@pytest.fixture(scope="module")
def auth_headers(_make_user):
    return _make_user("alice")


@pytest.fixture(scope="module")
def second_user_headers(_make_user):
    return _make_user("bob")

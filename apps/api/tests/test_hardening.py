"""Security headers, rate limiting and no implicit admin."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from specloom import auth, hardening
from specloom.main import app


def test_security_headers_on_every_response(isolated_env):
    client = TestClient(app)
    res = client.get("/health")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in res.headers["content-security-policy"]
    assert "strict-transport-security" not in res.headers
    https = client.get("/health", headers={"x-forwarded-proto": "https"})
    assert https.headers["strict-transport-security"].startswith("max-age=")


def test_rate_limit_on_sign_in_endpoints(isolated_env, monkeypatch):
    monkeypatch.setenv("SPECLOOM_RATE_LIMIT", "on")
    monkeypatch.setenv("SPECLOOM_AUTH_RATE_LIMIT_PER_MIN", "3")
    hardening.BUCKETS.counts.clear()
    client = TestClient(app)
    codes = [client.get("/auth/me").status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]
    assert client.get("/health").status_code == 200  # the general limit is separate


def test_no_auth_mode_must_be_explicitly_allowed(monkeypatch):
    monkeypatch.setenv("SPECLOOM_AUTH", "none")
    monkeypatch.delenv("SPECLOOM_ALLOW_NO_AUTH", raising=False)
    with pytest.raises(RuntimeError, match="admin rights"):
        auth.auth_mode()
    monkeypatch.delenv("SPECLOOM_AUTH")
    assert auth.auth_mode() == "token"

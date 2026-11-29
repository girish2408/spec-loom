"""pip package: bundled portal served by the API, CLI setup, sealed keys (README-pypi.md)."""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from specloom import cli, portal, secrets_store


def _portal(tmp_path: Path) -> Path:
    root = tmp_path / "portal"
    (root / "runs").mkdir(parents=True)
    (root / "_next/static/c").mkdir(parents=True)
    (root / "index.html").write_text("home")
    (root / "new.html").write_text("new page")
    (root / "runs/_.html").write_text("run board")
    (root / "runs/_.txt").write_text("rsc")
    (root / "404.html").write_text("missing")
    (root / "_next/static/c/app.js").write_text("js")
    return root


def test_portal_routes_pages_assets_and_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPECLOOM_PORTAL_DIR", str(_portal(tmp_path)))
    inner = Starlette(routes=[Route("/runs/{rid}", lambda r: JSONResponse({"api": True})),
                              Route("/health", lambda r: JSONResponse({"ok": True}))])
    client = TestClient(portal.PortalMiddleware(inner))
    assert client.get("/").text == "home"
    assert client.get("/new").text == "new page"
    assert client.get("/runs/42").text == "run board"  # one page for every run id
    assert client.get("/runs/42.txt").headers["content-type"].startswith("text/x-component")
    assert "immutable" in client.get("/_next/static/c/app.js").headers["cache-control"]
    assert client.get("/nope").status_code == 404
    assert client.get("/../../etc/passwd").status_code == 404
    assert client.get("/health").json() == {"ok": True}  # operational endpoints stay API
    assert client.post("/runs/42").status_code == 405  # non-GET goes to the API app


def test_init_writes_private_config_and_editable_packs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(cli, "docker_ok", lambda: False)
    home = tmp_path / "home"
    assert cli.main(["init", "--home", str(home), "--workspace", str(tmp_path / "ws"), "--no-sandbox"]) == 0
    values = cli.read_config(home)
    assert values["SPECLOOM_AUTH"] == "token" and values["SPECLOOM_BOOTSTRAP_ADMIN_TOKEN"].startswith("slt_")
    assert values["SPECLOOM_SANDBOX"] == "local" and (home / "packs/org-profiles/default.yaml").is_file()
    assert oct((home / "config.env").stat().st_mode)[-3:] == "600"
    token = values["SPECLOOM_BOOTSTRAP_ADMIN_TOKEN"]
    cli.main(["init", "--home", str(home), "--no-sandbox"])  # idempotent: keeps the token
    assert cli.read_config(home)["SPECLOOM_BOOTSTRAP_ADMIN_TOKEN"] == token


def test_keys_are_sealed_so_the_api_cannot_read_them(isolated_env, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPECLOOM_SECRET_KEY", "worker-only-secret")
    public = secrets_store.public_key_b64()
    secrets_store.put("ANTHROPIC_API_KEY", "sk-ant-abcdefghijklmnop", "admin", public)
    listing = secrets_store.listing()
    assert listing[0]["hint"] == "…mnop" and "sk-ant" not in str(listing)
    assert secrets_store.get("ANTHROPIC_API_KEY") == "sk-ant-abcdefghijklmnop"
    monkeypatch.setenv("SPECLOOM_SECRET_KEY", "a-different-key")  # e.g. the API process: cannot decrypt
    assert secrets_store.get("ANTHROPIC_API_KEY") is None
    with pytest.raises(secrets_store.SecretError):
        secrets_store.put("PATH", "/evil", "admin", public)


def test_stored_keys_reach_the_worker_environment(isolated_env, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPECLOOM_SECRET_KEY", "worker-only-secret")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    secrets_store.put("OPENAI_API_KEY", "sk-proj-1234567890", "admin", secrets_store.public_key_b64())
    assert "OPENAI_API_KEY" in secrets_store.load_into_env()
    import os

    assert os.environ["OPENAI_API_KEY"] == "sk-proj-1234567890"
    secrets_store.delete("OPENAI_API_KEY")
    secrets_store.load_into_env()
    assert "OPENAI_API_KEY" not in os.environ

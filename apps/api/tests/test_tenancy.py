"""Several companies on one install: projects, folders, keys, lessons, ledger and budgets are separate (tenancy.py)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from specloom import governance, secrets_store, tenancy
from specloom.main import app
from specloom.sandbox import scoped_env
from tests.test_e2e import NEW, _wait_pending


@pytest.fixture
def multi(isolated_env, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPECLOOM_TENANCY", "multi")
    monkeypatch.setenv("SPECLOOM_AUTH", "token")
    monkeypatch.setenv("SPECLOOM_BOOTSTRAP_ADMIN_TOKEN", "slt_platform")
    monkeypatch.setenv("SPECLOOM_SECRET_KEY", "worker-secret")
    with TestClient(app) as client:
        boot = {"Authorization": "Bearer slt_platform"}
        exchanged = client.post("/auth/bootstrap", json={"subject": "owner@platform"}, headers=boot)
        assert exchanged.status_code == 201, exchanged.text
        platform = {"Authorization": f"Bearer {exchanged.json()['token']}"}
        for slug, name, budget in (("acme", "Acme Corp", None), ("globex", "Globex", 5.0)):
            res = client.post("/tenants", headers=platform, json={"slug": slug, "name": name,
                                                                   "monthly_budget_usd": budget,
                                                                   "email_domains": [f"{slug}.com"]})
            assert res.status_code == 201, res.text
        tokens = {}
        for slug in ("acme", "globex"):
            res = client.post("/auth/tokens", headers=platform, json={
                "name": f"{slug} admin", "subject": f"admin@{slug}.com", "roles": ["admin"], "tenant": slug})
            tokens[slug] = {"Authorization": f"Bearer {res.json()['token']}"}
        yield client, tokens, platform, isolated_env


def test_companies_cannot_see_each_other(multi):
    client, tokens, platform, env = multi
    created = client.post("/projects", headers=tokens["acme"], json={**NEW, "features": ["Book slot"]})
    assert created.status_code == 201, created.text
    run_id = created.json()["run_id"]
    product = Path(created.json()["workspace_path"])
    assert product.parent == env["workspace"] / "tenants" / "acme"  # its own folder
    assert client.get("/auth/me", headers=tokens["acme"]).json()["tenant_name"] == "Acme Corp"

    # Globex sees nothing of Acme's
    for path in (f"/runs/{run_id}", f"/runs/{run_id}/files", f"/runs/{run_id}/events/list"):
        assert client.get(path, headers=tokens["globex"]).status_code == 404, path
    assert client.post(f"/runs/{run_id}/actions", headers=tokens["globex"], json={"action": "start"}).status_code == 404
    assert client.get("/projects", headers=tokens["globex"]).json() == []
    assert client.get("/workspace", headers=tokens["globex"]).json()["products"] == []

    # Acme works normally, and its approvals are invisible to Globex
    client.post(f"/runs/{run_id}/actions", headers=tokens["acme"], json={"action": "start"})
    detail = _wait_pending(client, run_id, headers=tokens["acme"])
    pending = next(a for a in detail["approvals"] if a["status"] == "pending")
    assert client.post(f"/approvals/{pending['id']}", headers=tokens["globex"],
                       json={"decision": "approved"}).status_code == 404
    cr = {"title": "Add Arabic", "description": "Patients want the app in Arabic", "change_type": "feature"}
    assert client.post(f"/runs/{run_id}/change-requests", headers=tokens["globex"], json=cr).status_code == 404
    assert client.post(f"/runs/{run_id}/change-requests", headers=tokens["acme"], json=cr).status_code == 201
    assert client.get("/governance/products", headers=tokens["globex"]).json() == []
    assert len(client.get("/governance/products", headers=tokens["acme"]).json()) == 1
    globex_audit = client.get("/audit", headers=tokens["globex"]).json()
    assert all(e["details"].get("tenant") in (None, "globex") for e in globex_audit)
    assert {t["slug"] for t in client.get("/tenants", headers=platform).json()} == {"default", "acme", "globex"}
    assert [t["slug"] for t in client.get("/tenants", headers=tokens["acme"]).json()] == ["acme"]
    client.post(f"/runs/{run_id}/actions", headers=tokens["acme"], json={"action": "cancel"})


def test_keys_are_per_company(multi, monkeypatch: pytest.MonkeyPatch):
    client, tokens, _, _ = multi
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    res = client.put("/settings/keys/ANTHROPIC_API_KEY", headers=tokens["acme"], json={"value": "sk-ant-acme-123456"})
    assert res.status_code == 200, res.text
    assert scoped_env(["ANTHROPIC_API_KEY"], "acme") == {"ANTHROPIC_API_KEY": "sk-ant-acme-123456"}
    assert scoped_env(["ANTHROPIC_API_KEY"], "globex") == {}
    assert client.get("/settings/keys", headers=tokens["globex"]).json()["stored"] == []
    assert secrets_store.names("acme") == ["ANTHROPIC_API_KEY"]
    # without its own key, a company cannot start a real run on the platform's key
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-platform")
    from specloom import service

    real = service.capabilities
    monkeypatch.setattr(service, "capabilities", lambda: {**real(), "harnesses": [
        {"id": "claude_code", "available": True, "note": "Ready"}, {"id": "simulated", "available": True, "note": ""}]})
    bad = client.post("/projects", headers=tokens["globex"], json={**NEW, "harness": "claude_code", "budget_usd": 1})
    assert bad.status_code == 400 and "no key" in bad.text


def test_monthly_budget_per_company(multi):
    client, tokens, _, _ = multi
    over = client.post("/projects", headers=tokens["globex"], json={**NEW, "budget_usd": 50})
    assert over.status_code == 400 and "monthly budget" in over.text
    ok = client.post("/projects", headers=tokens["globex"], json={**NEW, "budget_usd": 4})
    assert ok.status_code == 201, ok.text


def test_lessons_stay_inside_a_company(multi):
    client, tokens, _, _ = multi
    made = client.post("/lessons", headers=tokens["acme"], json={
        "title": "Acme needs Arabic RTL", "guidance": "Plan right-to-left layouts for every screen", "playbooks": ["T04"]})
    assert made.status_code == 201
    assert [x["ref"] for x in client.get("/lessons", headers=tokens["acme"]).json()] == [made.json()["ref"]]
    assert client.get("/lessons", headers=tokens["globex"]).json() == []
    assert client.patch(f"/lessons/{made.json()['id']}", headers=tokens["globex"],
                        json={"status": "retired"}).status_code == 404
    assert governance.lessons_for("default", "standard", "local", "globex") == []


def test_tenant_slugs_and_platform_rights(multi):
    client, tokens, platform, _ = multi
    assert client.post("/tenants", headers=tokens["acme"], json={"slug": "evil", "name": "xx"}).status_code == 403
    assert client.post("/tenants", headers=platform, json={"slug": "default", "name": "xx"}).status_code == 400
    assert client.post("/auth/tokens", headers=tokens["acme"], json={
        "name": "sneaky", "subject": "x@acme.com", "roles": ["admin"], "tenant": "globex"}).status_code == 403
    assert tenancy.for_email("sara@globex.com") == "globex" and tenancy.for_email("x@other.com") == "default"

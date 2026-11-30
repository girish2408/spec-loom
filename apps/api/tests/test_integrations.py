"""Integrations, identity and approvals (docs/specs/integrations.md). Every external system is mocked at HTTP level."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from specloom import integrations, oidc, scim
from specloom.db import session_scope
from specloom.main import app
from specloom.models import ApiToken, OutboxEvent


class Recorder:
    def __init__(self, responses):
        self.calls, self.responses = [], responses

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        for (method, part), (status, body) in self.responses.items():
            if request.method == method and part in str(request.url):
                return httpx.Response(status, json=body)
        return httpx.Response(404, json={"error": str(request.url)})


@pytest.fixture
def mock_http(monkeypatch):
    def install(responses):
        rec = Recorder(responses)
        monkeypatch.setattr(integrations, "_transport", httpx.MockTransport(rec))
        return rec
    return install


def _event(kind, payload, tenant="default"):
    with session_scope() as s:
        row = OutboxEvent(tenant=tenant, kind=kind, payload=payload)
        s.add(row)
        s.flush()
        s.expunge(row)
        return row


def test_jira_issue_follows_the_change_request(isolated_env, monkeypatch, mock_http):
    monkeypatch.setenv("JIRA_URL", "https://acme.atlassian.net")
    monkeypatch.setenv("JIRA_EMAIL", "bot@acme.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "t")
    rec = mock_http({("POST", "/rest/api/3/issue/SPEC-7/transitions"): (204, {}),
                     ("POST", "/rest/api/3/issue"): (201, {"key": "SPEC-7"}),
                     ("GET", "/transitions"): (200, {"transitions": [{"id": "31", "name": "Start",
                                                                      "to": {"name": "In Progress"}}]})})
    cr = {"product": "shop", "ref": "CR-004", "title": "Refunds", "description": "Customers get refunds"}
    integrations.jira(_event("cr.raised", cr), {"project": "SPEC"})
    integrations.jira(_event("cr.status", {**cr, "status": "in_progress"}), {"project": "SPEC"})
    created = json.loads(rec.calls[0].content)
    assert created["fields"]["project"]["key"] == "SPEC" and "CR-004" in created["fields"]["summary"]
    assert json.loads(rec.calls[-1].content) == {"transition": {"id": "31"}}
    assert integrations.links("default")[0]["url"] == "https://acme.atlassian.net/browse/SPEC-7"


def test_azure_boards_and_servicenow(isolated_env, monkeypatch, mock_http):
    monkeypatch.setenv("AZURE_DEVOPS_ORG_URL", "https://dev.azure.com/acme")
    monkeypatch.setenv("AZURE_DEVOPS_PAT", "p")
    monkeypatch.setenv("SERVICENOW_URL", "https://acme.service-now.com")
    monkeypatch.setenv("SERVICENOW_USER", "u")
    monkeypatch.setenv("SERVICENOW_PASSWORD", "p")
    rec = mock_http({("POST", "/_apis/wit/workitems/$User%20Story"): (200, {"id": 42, "_links": {}}),
                     ("POST", "/api/now/table/change_request"): (201, {"result": {"number": "CHG0031", "sys_id": "a"}})})
    integrations.azure_boards(_event("cr.raised", {"product": "shop", "ref": "CR-001", "title": "x"}),
                              {"project": "Core"})
    assert [op["path"] for op in json.loads(rec.calls[0].content)][0] == "/fields/System.Title"
    integrations.servicenow(_event("external.opened", {
        "ask_id": "EXT-001", "title": "DNS", "run_id": 3, "product": "shop",
        "asks": [{"ask": "CNAME api.acme.com", "check": {"kind": "file"}}]}), {"assignment_group": "Network"})
    body = json.loads(rec.calls[1].content)
    assert "CNAME api.acme.com" in body["description"] and body["assignment_group"] == "Network"
    assert {link["remote_id"] for link in integrations.links("default")} == {"42", "CHG0031"}


def test_webhooks_are_signed_and_retried(isolated_env, monkeypatch, mock_http):
    from specloom import secrets_store

    monkeypatch.setenv("SPECLOOM_SECRET_KEY", "worker-secret")
    sub = integrations.subscribe("https://hooks.acme.com/specloom", ["run.passed"], "admin", "default",
                                 secrets_store.public_key_b64())
    rec = mock_http({("POST", "hooks.acme.com"): (200, {})})
    integrations.emit("run.passed", {"run_id": 9})
    integrations.emit("cr.raised", {"ref": "CR-001"})  # not subscribed
    assert integrations.deliver_pending() == 2
    assert len(rec.calls) == 1
    sent = rec.calls[0]
    expected = "sha256=" + hmac.new(sub["secret"].encode(), sent.content, hashlib.sha256).hexdigest()
    assert sent.headers["X-SpecLoom-Signature"] == expected
    with pytest.raises(ValueError):
        integrations.subscribe("http://insecure", [], "admin", "default", secrets_store.public_key_b64())


def _rsa_token(claims, key):
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


def test_oidc_tokens_are_verified(isolated_env, monkeypatch):
    monkeypatch.setenv("SPECLOOM_OIDC_ISSUER", "https://login.acme.com")
    monkeypatch.setenv("SPECLOOM_OIDC_CLIENT_ID", "specloom-portal")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = int(time.time())
    good = {"iss": "https://login.acme.com", "aud": "specloom-portal", "iat": now, "exp": now + 600,
            "email": "Ana@Acme.com", "groups": ["release-managers"]}
    claims = oidc.verify(_rsa_token(good, key), key_resolver=lambda t: key.public_key())
    assert oidc.identity(claims) == ("ana@acme.com", ["release-managers"])
    for bad in ({**good, "aud": "someone-else"}, {**good, "iss": "https://evil.com"}, {**good, "exp": now - 3600}):
        with pytest.raises(oidc.OidcError):
            oidc.verify(_rsa_token(bad, key), key_resolver=lambda t: key.public_key())
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(oidc.OidcError):
        oidc.verify(_rsa_token(good, other), key_resolver=lambda t: key.public_key())


def test_oidc_mode_and_scim_deprovisioning(isolated_env, monkeypatch):
    monkeypatch.setenv("SPECLOOM_AUTH", "oidc")
    monkeypatch.setenv("SPECLOOM_SCIM_TOKEN", "scim-secret")
    monkeypatch.setattr(oidc, "verify", lambda token: {"email": token.split(":")[1], "groups": []})
    scim_h = {"Authorization": "Bearer scim-secret"}
    with TestClient(app) as client:
        assert client.get("/auth/me").status_code == 401
        user = client.post("/scim/v2/Users", headers=scim_h, json={"userName": "omar@acme.com", "active": True})
        assert user.status_code == 201
        uid = user.json()["id"]
        group = client.post("/scim/v2/Groups", headers=scim_h, json={"displayName": "architects",
                                                                     "members": [{"value": uid}]}).json()
        assert client.get("/scim/v2/Users?filter=userName eq \"omar@acme.com\"",
                          headers=scim_h).json()["Resources"][0]["groups"] == [{"value": "architects"}]
        me = client.get("/auth/me", headers={"Authorization": "Bearer jwt:omar@acme.com"}).json()
        assert me["subject"] == "omar@acme.com" and me["mode"] == "oidc"
        with session_scope() as s:
            s.add(ApiToken(name="ci", subject="omar@acme.com", roles=["viewer"], token_hash="h" * 64, created_by="x"))
        client.patch(f"/scim/v2/Users/{uid}", headers=scim_h,
                     json={"schemas": [scim.PATCH_SCHEMA], "Operations": [{"op": "replace", "value": {"active": False}}]})
        assert client.get("/auth/me", headers={"Authorization": "Bearer jwt:omar@acme.com"}).status_code == 401
        with session_scope() as s:
            assert s.query(ApiToken).filter_by(subject="omar@acme.com").one().revoked_at is not None
        assert client.get("/scim/v2/Users", headers={"Authorization": "Bearer wrong"}).status_code == 401
        client.patch(f"/scim/v2/Groups/{group['id']}", headers=scim_h, json={"Operations": [
            {"op": "remove", "path": f'members[value eq "{uid}"]'}]})
        assert client.get(f"/scim/v2/Users/{uid}", headers=scim_h).json()["groups"] == []


def test_segregation_of_duties_and_delegation(isolated_env, monkeypatch):
    from specloom import approvals
    from specloom.auth import Principal
    from specloom.models import Approval, Delegation, Run

    from .test_e2e import NEW

    with TestClient(app) as client:
        run_id = client.post("/projects", json=NEW).json()["run_id"]
    with session_scope() as s:
        s.get(Run, run_id).created_by = "dev@acme.com"
        appr = Approval(run_id=run_id, node_key="a.release", title="Approve release", approver_role="release-manager")
        s.add(appr)
        s.flush()
        appr_id = appr.id
    author = Principal("dev@acme.com", frozenset({"release-manager"}), "token")
    with pytest.raises(approvals.Refusal, match="Segregation of duties"):
        approvals.decide(appr_id, "approved", None, author)
    cover = Principal("sam@acme.com", frozenset({"viewer"}), "token")
    with pytest.raises(approvals.Refusal, match="delegate"):
        approvals.decide(appr_id, "approved", None, cover)
    with session_scope() as s:
        s.add(Delegation(from_subject="rm@acme.com", to_subject="sam@acme.com", role="release-manager",
                         until=datetime.now(UTC) + timedelta(days=3)))
    assert approvals.decide(appr_id, "approved", None, cover)["ok"]


def test_slack_button_approves_with_the_same_rules(isolated_env, monkeypatch, mock_http):
    from specloom.models import Approval

    from .test_e2e import NEW

    monkeypatch.setenv("SLACK_SIGNING_SECRET", "slack-secret")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb")
    mock_http({("GET", "users.info"): (200, {"ok": True, "user": {"profile": {"email": "lead@acme.com"}}})})
    with TestClient(app) as client:
        run_id = client.post("/projects", json=NEW).json()["run_id"]
        with session_scope() as s:
            appr = Approval(run_id=run_id, node_key="a.analyze", title="Approve the spec", approver_role="viewer")
            s.add(appr)
            s.flush()
            appr_id = appr.id
        payload = {"user": {"id": "U1"}, "actions": [{"value": f"approve:{appr_id}"}]}
        body = urlencode({"payload": json.dumps(payload)}).encode()
        stamp = str(int(time.time()))
        sig = "v0=" + hmac.new(b"slack-secret", f"v0:{stamp}:".encode() + body, hashlib.sha256).hexdigest()
        headers = {"X-Slack-Request-Timestamp": stamp, "X-Slack-Signature": sig,
                   "Content-Type": "application/x-www-form-urlencoded"}
        assert client.post("/integrations/slack/actions", content=body,
                           headers={**headers, "X-Slack-Signature": "v0=bad"}).status_code == 401
        ok = client.post("/integrations/slack/actions", content=body, headers=headers)
        assert ok.status_code == 200 and "Approved by lead@acme.com" in ok.json()["text"]
        with session_scope() as s:
            assert s.get(Approval, appr_id).status == "approved"


def test_plugins_register_gates_and_cannot_replace_built_ins(monkeypatch):
    from specloom import plugins
    from specloom.runner import gates

    class EP:
        def __init__(self, name, obj):
            self.name, self.value, self._obj = name, f"acme:{name}", obj

        def load(self):
            return self._obj

    async def license_header(ctx, emit):
        return gates.GateResult(True, "ok")

    monkeypatch.setattr(plugins, "_done", False)
    monkeypatch.setattr(plugins, "ERRORS", [])
    monkeypatch.setattr(plugins, "LOADED", {g: [] for g in plugins.GROUPS})
    monkeypatch.setattr(plugins, "entry_points", lambda group: [EP("acme_license", license_header),
                                                                EP("test_suite", license_header)]
                        if group == "specloom.gates" else [])
    status = plugins.load()
    assert "acme_license" in gates._GATES and gates._GATES["test_suite"] is not license_header
    assert status["loaded"]["specloom.gates"] and "already exists" in status["errors"][0]
    gates._GATES.pop("acme_license")


def test_external_dependencies_and_human_lanes_compile():
    from specloom.graph import compile_graph
    from specloom.intake import Intake
    from specloom.packs import get_org_profile, get_stack

    intake = Intake(name="Shop", description="Customers browse products and pay by card online.", door="new",
                    harness="simulated", platforms=["web"], human_lanes=["web"], external_dependencies=[
                        {"ask_id": "EXT-001", "title": "Payment gateway sandbox", "owner": "payments team",
                         "asks": [{"id": "key", "ask": "Sandbox API key", "check": {"kind": "env",
                                                                                   "target": "PSP_KEY"}}]}])
    nodes = {n.key: n for n in compile_graph(intake, get_stack("standard"), get_org_profile("default"))}
    assert nodes["x.ext-001"].handler == "wait" and "x.ext-001" in nodes["a.release"].depends_on
    web = [n for n in nodes.values() if n.lane == "web" and n.params.get("wait") == "human"]
    assert web and all(n.handler == "wait" for n in web)

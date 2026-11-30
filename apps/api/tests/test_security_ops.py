"""Security and operations: secret backends, identities, provider policy, redaction, IP checks, SIEM, chargeback."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from specloom import (
    analysis,
    audit,
    chargeback,
    governance,
    identity,
    promptlog,
    providers,
    redaction,
    secret_backends,
    siem,
)
from specloom.db import session_scope
from specloom.models import AuditEntry, Project, PromptLog, Run
from specloom.runner.engine import effective_tier
from specloom.sandbox import scoped_env


def test_vault_and_key_vault_backends(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.host == "vault.acme":
            assert request.headers["X-Vault-Token"] == "root"
            return httpx.Response(200, json={"data": {"data": {"value": "sk-from-vault"}}})
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(200, json={"access_token": "aad", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer aad"
        assert request.url.path == "/secrets/specloom-acme-anthropic-api-key"
        return httpx.Response(200, json={"value": "sk-from-kv"})

    monkeypatch.setattr(secret_backends, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(secret_backends, "_cache", {})
    monkeypatch.setenv("SPECLOOM_SECRETS_BACKEND", "vault")
    monkeypatch.setenv("VAULT_ADDR", "https://vault.acme:8200")
    monkeypatch.setenv("VAULT_TOKEN", "root")
    assert secret_backends.get("ANTHROPIC_API_KEY", "acme") == "sk-from-vault"
    assert calls[0].url.path == "/v1/secret/data/specloom/acme/ANTHROPIC_API_KEY"
    monkeypatch.setenv("SPECLOOM_SECRETS_BACKEND", "azure-keyvault")
    monkeypatch.setenv("SPECLOOM_KEYVAULT_URL", "https://acme-kv.vault.azure.net")
    for k, v in {"AZURE_CLIENT_ID": "c", "AZURE_CLIENT_SECRET": "s", "AZURE_TENANT_ID": "t"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(secret_backends, "_azure_token", None)
    assert secret_backends.get("ANTHROPIC_API_KEY", "acme") == "sk-from-kv"
    monkeypatch.setenv("SPECLOOM_SECRETS_BACKEND", "nonsense")
    with pytest.raises(RuntimeError):
        secret_backends.backend()


def test_admin_identity_needs_a_ledger_decision(isolated_env, tmp_path: Path, monkeypatch):
    product = tmp_path / "p"
    product.mkdir()
    assert not identity.admin_granted(product, 7, "t17.deploy.prod")
    identity.grant_admin(product, 7, "t17.deploy.prod", "arch@acme.com", "create the landing zone once")
    assert identity.admin_granted(product, 7, "t17.deploy.prod")
    assert not identity.admin_granted(product, 8, "t17.deploy.prod")  # per run, per task
    monkeypatch.setenv("ADMIN_AZURE_CLIENT_ID", "admin-sp")
    monkeypatch.setenv("DEPLOY_AZURE_CLIENT_ID", "deploy-sp")
    assert scoped_env(["ADMIN_AZURE_CLIENT_ID"]) == {"AZURE_CLIENT_ID": "admin-sp"}
    assert scoped_env(["AZURE_CLIENT_ID"]) == {"AZURE_CLIENT_ID": "deploy-sp"}


@pytest.mark.parametrize(("harness", "env", "expected"), [
    ("claude_code", {}, "anthropic"),
    ("claude_code", {"CLAUDE_CODE_USE_BEDROCK": "1"}, "bedrock"),
    ("codex", {"OPENAI_BASE_URL": "https://acme.openai.azure.com/openai"}, "azure-openai"),
    ("generic", {"GENERIC_BASE_URL": "http://ollama:11434/v1"}, "local"),
    ("generic", {"GENERIC_BASE_URL": "http://10.1.2.3:8000/v1"}, "local"),
    ("simulated", {}, "none"),
])
def test_provider_detection(harness, env, expected):
    assert providers.provider(harness, env) == expected


def test_provider_policy_refuses_disallowed_providers():
    org = {"models": {"allowed_providers": ["bedrock", "local"]}}
    assert providers.check("claude_code", org, {"CLAUDE_CODE_USE_BEDROCK": "1"}) is None
    assert "not allow" in providers.check("claude_code", org, {})
    assert providers.check("claude_code", {"models": {}}, {}) is None


def test_redaction():
    text = ("Contact ana@acme.com or +971 50 123 4567. Card 4111 1111 1111 1111, not 1234 5678 9012 3456. "
            "EID 784-1990-1234567-1, IBAN AE070331234567890123456, key sk-ant-api03-abcdefghijklmnopqrstuv, "
            "token slt_abcdefghijklmnopqrstuvwxyz123, host 10.0.0.12")
    clean, counts = redaction.redact(text)
    for secret in ("ana@acme.com", "4111 1111 1111 1111", "784-1990-1234567-1", "AE0703312345", "sk-ant-api03",
                   "slt_abcdefghij", "10.0.0.12", "123 4567"):
        assert secret not in clean, secret
    assert "1234 5678 9012 3456" in clean  # fails the Luhn check: not a card
    assert counts["card"] == 1 and counts["email"] == 1


def test_prompt_log_is_redacted_and_purged(isolated_env, monkeypatch):
    digest = promptlog.record("default", 1, "t12.backend.us-01", 1, "claude_code", "claude-x",
                              "Use the key sk-ant-api03-abcdefghijklmnopqrstuv for ana@acme.com", "done")
    rows = promptlog.for_run(1)
    assert rows[0]["sha256"] == digest and "sk-ant" not in rows[0]["prompt"] and rows[0]["redactions"]["api-key"] == 1
    with session_scope() as s:
        s.query(PromptLog).update({"created_at": datetime.now(UTC) - timedelta(days=200)})
    assert promptlog.purge() == 1 and promptlog.for_run(1) == []


def test_ip_check_flags_copyleft_and_third_party_notices(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("# SPDX-License-Identifier: GPL-3.0-only\nprint(1)\n")
    (tmp_path / "src" / "b.ts").write_text("// Copyright (c) 2019 Some Other Corp\nexport const x = 1\n")
    (tmp_path / "src" / "c.ts").write_text("// Copyright (c) 2026 Acme Bank\nexport const y = 1\n")
    found = analysis.ip_findings(tmp_path, ["Acme Bank"])
    assert {(f.severity, f.location) for f in found} == {("high", "src/a.py"), ("medium", "src/b.ts")}


def test_siem_delivery_retention_and_chain(isolated_env, monkeypatch):
    for i in range(3):
        audit.record("ana@acme.com", "approval.approved", f"run:{i}")
    sent = []
    monkeypatch.setattr(siem, "_transport", httpx.MockTransport(
        lambda r: (sent.append(r), httpx.Response(200, json={"text": "Success"}))[1]))
    monkeypatch.setenv("SPECLOOM_SIEM_URL", "https://splunk.acme:8088/services/collector")
    monkeypatch.setenv("SPECLOOM_SIEM_TOKEN", "hec")
    assert siem.push_pending() == 3 and siem.push_pending() == 0
    lines = [json.loads(x) for x in sent[0].content.decode().splitlines()]
    assert sent[0].headers["Authorization"] == "Splunk hec" and lines[0]["sourcetype"] == "specloom:audit"
    cef = siem.to_cef(siem.export(0)[0])
    assert cef.startswith("CEF:0|SpecLoom|SpecLoom|") and "suser=ana@acme.com" in cef
    with session_scope() as s:
        s.query(AuditEntry).update({"ts": datetime.now(UTC) - timedelta(days=500)})
    audit.record("ana@acme.com", "run.start", "run:9")  # recent, not exported yet
    assert siem.retention() == 3
    assert audit.verify()["ok"]  # the checkpoint keeps the chain verifiable


def test_chargeback_and_budget_routing(isolated_env):
    with session_scope() as s:
        p = Project(name="Shop", slug="shop", door="new", workspace_path="/tmp/shop", stack="standard",
                    guardrails="default-secure", org_profile="default", intake={"cost_center": "retail-it"})
        s.add(p)
        s.flush()
        s.add(Run(project_id=p.id, harness="claude_code", spent_usd=12.5, budget_usd=30))
        s.add(Run(project_id=p.id, harness="claude_code", spent_usd=2.5, budget_usd=30))
    month = datetime.now(UTC).strftime("%Y-%m")
    rows = chargeback.report(month, None)
    assert rows == [{"tenant": "default", "cost_center": "retail-it", "project": "Shop", "harness": "claude_code",
                     "runs": 2, "spent_usd": 15.0, "budget_usd": 60.0}]
    assert "retail-it" in chargeback.to_csv(rows)
    assert effective_tier("frontier", "build", 25, 30, {}) == "standard"
    assert effective_tier("frontier", "T15", 25, 30, {}) == "frontier"  # reviews keep their tier
    assert effective_tier("frontier", "build", 10, 30, {}) == "frontier"


def test_migrate_cli(isolated_env, capsys):
    from specloom import cli

    assert cli.main(["migrate"]) == 0
    assert "up to date" in capsys.readouterr().out
    assert governance  # imported for side effects in other tests

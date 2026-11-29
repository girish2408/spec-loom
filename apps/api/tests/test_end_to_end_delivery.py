"""Idea + cloud (+ optional guidelines) -> deployed product. product-spec §8."""

from __future__ import annotations

import asyncio
import http.server
import os
import threading
from pathlib import Path

from fastapi.testclient import TestClient

from specloom import packs
from specloom.graph import compile_graph
from specloom.intake import Intake
from specloom.main import app
from specloom.runner.gates import GateContext, check_urls, run_gate

from .test_e2e import _wait

GUIDELINES = """# ACME cloud standard
- Workloads run only in uaenorth.
- Never use public IPs on VMs.
- Every resource is tagged owner and cost-center.
- Secrets live in Key Vault. TLS 1.2 minimum.
"""


def _intake(**kw) -> Intake:
    base = dict(door="new", name="ClinicQ", description="Clinic booking app with WhatsApp reminders for patients",
                platforms=["web", "ios"], features=["Book slot"])
    base.update(kw)
    return Intake(**base)


def _compile(intake: Intake, pack: str = "default-secure", cloud: str = "local"):
    return {n.key: n for n in compile_graph(intake, packs.get_stack("standard"), packs.get_org_profile("default"),
                                            guardrails=packs.get_guardrails(pack), cloud=packs.get_cloud(cloud))}


async def _noop(level: str, msg: str) -> None:
    return None


def _ctx(product: Path, **params) -> GateContext:
    return GateContext(product_dir=product, source_dir=None, params=params, stack=packs.get_stack("standard"),
                       guardrails=packs.get_guardrails("default-secure"), org=packs.get_org_profile("default"),
                       simulated=False, branch=None, run_results={})


# ---------------------------------------------------------------- graph shape


def test_guidelines_add_t00_and_gate_everything_on_it():
    nodes = _compile(_intake(guidelines_text=GUIDELINES))
    assert nodes["t00.guidelines"].owns == ["docs/spec/guardrails.md", "docs/spec/guardrails.yaml"]
    assert "g.guidelines" in nodes["t02.brd"].depends_on
    assert "t00.guidelines" not in _compile(_intake())


def test_cloud_target_drives_iac_deploy_and_live_checks():
    nodes = _compile(_intake(deploy_target="azure", region="uaenorth"), cloud="azure")
    assert "Microsoft Azure" in nodes["t17.deploy.staging"].title
    assert "infra/azure/" in nodes["t11.iac"].instructions
    chain = ["t17.deploy.staging", "g.infra_verify.staging", "g.live.staging", "g.contract.staging", "g.dast.staging", "t18.perf",
             "g.perf", "a.promote.production", "t17.deploy.production", "g.infra_verify.production",
             "g.live.production", "t19.converge"]
    for before, after in zip(chain, chain[1:], strict=False):
        assert before in nodes[after].depends_on, (before, after)
    assert "g.infra_policy" in nodes["t17.deploy.staging"].depends_on
    assert nodes["a.promote.production"].required


def test_request_file_mode_waits_for_infra_team():
    nodes = _compile(_intake(deploy_target="azure"), pack="enterprise-azure", cloud="azure")
    assert nodes["a.provisioned"].required and nodes["a.provisioned"].approver == "infra-team"
    assert nodes["t17.deploy.staging"].depends_on == ["a.provisioned"]
    change = _compile(_intake(door="change", target_product="x", change_type="bug", description="broken booking page",
                              deploy_target="azure"), pack="enterprise-azure", cloud="azure")
    assert "a.provisioned" not in change  # redeploys onto existing resources
    assert not change["a.promote.production"].required  # small bugs promote on green


def test_l0_signs_off_every_task():
    nodes = _compile(_intake(autonomy="L0"))
    agents = [n for n in nodes.values() if n.handler == "agent"]
    assert all(f"s.{a.key}" in nodes for a in agents)
    assert nodes["t03.stories"].depends_on == ["s.t02.brd"]


# ---------------------------------------------------------------- gates


def test_guidelines_checklist_gate(tmp_path):
    spec = tmp_path / "docs" / "spec"
    spec.mkdir(parents=True)
    (spec / "guardrails.yaml").write_text("allowed_regions: [uaenorth]\n")
    bad = asyncio.run(run_gate("guidelines_checklist", _ctx(tmp_path), _noop))
    assert not bad.ok and "allowed_services" in bad.summary
    (spec / "guardrails.yaml").write_text(
        "allowed_regions: [uaenorth]\nallowed_services: [container-apps]\nforbidden_services: [public-ip]\n"
        "required_tags: [owner]\nsecurity_controls: [tls-1.2]\n")
    assert asyncio.run(run_gate("guidelines_checklist", _ctx(tmp_path), _noop)).ok


def test_infra_policy_catches_wrong_region_forbidden_service_and_tags(tmp_path, monkeypatch):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "checkov").write_text("#!/bin/sh\necho 'Passed checks: 3, Failed checks: 0'\n")
    (fake_bin / "checkov").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake_bin}:{os.environ['PATH']}")
    spec = tmp_path / "docs" / "spec"
    spec.mkdir(parents=True)
    (spec / "guardrails.yaml").write_text(
        "allowed_regions: [uaenorth]\nallowed_services: []\nforbidden_services: [public_ip]\n"
        "required_tags: [owner, cost-center]\nsecurity_controls: [x]\n")
    infra = tmp_path / "infra" / "azure"
    infra.mkdir(parents=True)
    (infra / "main.tf").write_text('location = "eastus"\nresource "azurerm_public_ip" "x" {}\ntags = { owner = "a" }\n')
    result = asyncio.run(run_gate("infra_policy", _ctx(tmp_path), _noop))
    assert not result.ok
    assert "eastus" in result.summary and "public_ip" in result.summary and "cost-center" in result.summary
    (infra / "main.tf").write_text('location = "uaenorth"\ntags = { owner = "a", "cost-center" = "b" }\n')
    assert asyncio.run(run_gate("infra_policy", _ctx(tmp_path), _noop)).ok


def test_live_health_really_calls_urls():
    class Ok(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200 if self.path == "/health" else 503)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Ok)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        assert asyncio.run(check_urls({"api_url": base + "/health"}, _noop, wait_s=1)) == []
        problems = asyncio.run(check_urls({"web_url": base + "/down"}, _noop, wait_s=1))
        assert problems and "HTTP 503" in problems[0]
    finally:
        server.shutdown()


# ---------------------------------------------------------------- through the API


def test_idea_plus_cloud_plus_guidelines_runs_to_a_deployment(isolated_env):
    with TestClient(app) as client:
        created = client.post("/projects", json={
            "door": "new", "name": "ClinicQ", "description": "Clinic booking app with WhatsApp reminders for patients",
            "deploy_target": "azure", "guidelines_text": GUIDELINES, "guidelines_name": "acme-cloud.md",
            "harness": "simulated", "autonomy": "L3",
        })
        assert created.status_code == 201, created.text
        run_id = created.json()["run_id"]
        client.post(f"/runs/{run_id}/actions", json={"action": "start"})
        detail = _wait(client, run_id, {"passed", "failed"}, timeout=120)
        assert detail["run"]["status"] == "passed", [n for n in detail["nodes"] if n["status"] == "failed"]
        dep = client.get(f"/runs/{run_id}/deployment").json()
        assert set(dep["environments"]) == {"staging", "production"}
        assert dep["environments"]["production"]["urls"]["web_url"].startswith("https://clinicq-production.azure")
        assert "v1.0.0" in dep["releases"]
        files = client.get(f"/runs/{run_id}/files").json()["files"]
        assert "docs/spec/guardrails.yaml" in files


def test_real_harness_refused_when_cloud_not_ready(isolated_env, monkeypatch):
    monkeypatch.setenv("GENERIC_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("GENERIC_MODEL", "phi4")
    for var in ("AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET", "AZURE_TENANT_ID", "AZURE_SUBSCRIPTION_ID"):
        monkeypatch.delenv(var, raising=False)
    with TestClient(app) as client:
        r = client.post("/projects", json={
            "door": "new", "name": "ClinicQ", "description": "Clinic booking app with WhatsApp reminders for patients",
            "deploy_target": "azure", "harness": "generic",
        })
        assert r.status_code == 400
        assert "AZURE_CLIENT_ID" in r.json()["detail"]
        meta = client.get("/meta").json()
        local = next(c for c in meta["clouds"] if c["id"] == "azure")
        assert not local["ready"] and "AZURE_TENANT_ID" in local["missing_env"]

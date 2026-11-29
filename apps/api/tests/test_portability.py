"""Cloud decided later: portable architecture now, 'Move to cloud' change request later (docs/specs/portability.md)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from specloom import governance, packs, portability
from specloom.graph import compile_graph
from specloom.intake import Intake
from specloom.main import app
from tests.test_e2e import NEW, _wait

DEFERRED = {**NEW, "autonomy": "L3", "features": ["Book slot"], "cloud_decision": "deferred",
            "cloud_candidates": ["azure", "aws"]}


def _nodes(intake: Intake, cloud: str = "local", guardrails: str = "default-secure"):
    return {n.key: n for n in compile_graph(intake, packs.get_stack("standard"), packs.get_org_profile("default"),
                                            change_id="cr-002", guardrails=packs.get_guardrails(guardrails),
                                            cloud=packs.get_cloud(cloud))}


def test_deferred_cloud_keeps_architecture_portable():
    nodes = _nodes(Intake(**DEFERRED))
    arch = nodes["t05.architecture"]
    assert "Cloud decided later" in arch.instructions and "Amazon RDS for PostgreSQL" in arch.instructions
    assert "Cloud Run" not in arch.instructions  # only the candidates' columns
    assert "## Portability" in arch.params["sections"]["docs/spec/architecture.md"]
    assert "## Cloud comparison" in nodes["t07.infra"].params["sections"]["docs/spec/infra-plan.md"]
    portable = nodes["g.portable"]
    assert portable.check == "portability" and portable.params["fix_targets"] == portable.depends_on
    assert "g.portable" in nodes["a.release"].depends_on


def test_guardrail_provider_narrows_the_candidates():
    nodes = _nodes(Intake(**DEFERRED), guardrails="enterprise-azure")
    text = nodes["t07.infra"].instructions
    assert "candidates: Azure)" in text and "Amazon S3" not in text


def test_intake_rules():
    with pytest.raises(ValidationError):
        Intake(**{**DEFERRED, "deploy_target": "azure"})
    with pytest.raises(ValidationError):
        Intake(door="change", name="Move", description="move it to the cloud", target_product="p",
               change_type="replatform")  # needs a cloud


def test_scan_allows_cloud_code_only_in_adapters(tmp_path: Path):
    api = tmp_path / "services/api/app"
    (api / "adapters").mkdir(parents=True)
    (api / "files.py").write_text("from .adapters import store\n")
    (api / "adapters/s3.py").write_text("import boto3\n")
    (tmp_path / "infra/aws").mkdir(parents=True)
    (tmp_path / "infra/aws/lambda.py").write_text("import boto3\n")
    assert portability.scan(tmp_path) == []
    (api / "orders.py").write_text("x = 1\nfrom azure.storage.blob import BlobClient\n")
    web = tmp_path / "apps/web/lib"
    web.mkdir(parents=True)
    (web / "upload.ts").write_text("import { S3Client } from '@aws-sdk/client-s3'\n")
    findings = portability.scan(tmp_path)
    assert any("orders.py:2 [azure]" in f for f in findings) and any("upload.ts:1 [aws]" in f for f in findings)


def test_move_to_cloud_graph():
    nodes = _nodes(Intake(door="change", name="Move to Azure", description="move the shop to Azure",
                          target_product="shop", change_type="replatform", deploy_target="azure", cr_ref="CR-002"),
                   cloud="azure")
    assert nodes["a.replatform"].required and nodes["a.replatform"].params["review_guide"]["id"] == "replatform"
    assert nodes["rp.iac"].depends_on == ["a.replatform"] and nodes["rp.adapters"].depends_on == ["a.replatform"]
    assert nodes["rp.adapters"].params["playbook"] == "RP-adapters"
    assert "g.portable" in nodes["a.merge"].depends_on
    assert {"w5.deploy.staging", "w5.deploy.production", "g.perf", "a.promote.production"} <= set(nodes)
    assert nodes["g.done"].params["replatform"] == "azure"


def test_deferred_product_then_move_to_cloud(isolated_env):
    with TestClient(app) as client:
        first = client.post("/projects", json=DEFERRED)
        assert first.status_code == 201, first.text
        run_id = first.json()["run_id"]
        product = Path(first.json()["workspace_path"]).name
        client.post(f"/runs/{run_id}/actions", json={"action": "start"})
        detail = _wait(client, run_id, {"passed", "failed"}, timeout=90)
        assert detail["run"]["status"] == "passed", [n for n in detail["nodes"] if n["status"] == "failed"]
        assert any(n["key"] == "g.portable" and n["status"] == "passed" for n in detail["nodes"])
        path = Path(first.json()["workspace_path"])
        assert governance.cloud_status(path) == {"deferred": True, "candidates": ["azure", "aws"], "cloud": None}

        # while the cloud is undecided, a change cannot deploy to a cloud
        bad = client.post("/projects", json={"door": "change", "name": "Quick fix", "target_product": product,
                                             "change_type": "bug", "description": "fix the date format",
                                             "deploy_target": "azure", "harness": "simulated"})
        assert bad.status_code in (400, 422) and "Move to cloud" in bad.text

        move = client.post("/projects", json={"door": "change", "name": "Move to Azure", "target_product": product,
                                              "change_type": "replatform", "deploy_target": "azure",
                                              "description": "We chose Azure in uaenorth", "harness": "simulated",
                                              "autonomy": "L3"})
        assert move.status_code == 201, move.text
        move_id = move.json()["run_id"]
        client.post(f"/runs/{move_id}/actions", json={"action": "start"})
        detail = _wait(client, move_id, {"passed", "failed"}, timeout=120)
        assert detail["run"]["status"] == "passed", [n for n in detail["nodes"] if n["status"] == "failed"]
        assert governance.cloud_status(path) == {"deferred": False, "candidates": [], "cloud": "azure"}
        ledger = client.get("/governance/ledger", params={"product": product}).json()
        titles = [e["title"] for e in ledger["entries"]]
        assert any(t.startswith("Cloud decision deferred") for t in titles)
        assert "Cloud decision: Microsoft Azure" in titles
        assert ledger["change_requests"][-1]["status"] == "delivered" and ledger["verify"]["ok"]

"""Enterprise controls (docs/specs/enterprise.md)."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from specloom import audit, workspace
from specloom import harness as harness_mod
from specloom.harness.simulated import SimulatedHarness
from specloom.main import app
from specloom.runner.gates import GateContext, run_gate
from specloom.runner.task_checks import check_sections, check_stories
from specloom.sandbox import Mount, Sandbox, model_env

from .test_e2e import NEW, _wait, _wait_pending

# ---------------------------------------------------------------- identity & roles


def test_token_mode_enforces_roles(isolated_env, monkeypatch):
    monkeypatch.setenv("SPECLOOM_AUTH", "token")
    monkeypatch.setenv("SPECLOOM_BOOTSTRAP_ADMIN_TOKEN", "boot-123")
    boot = {"Authorization": "Bearer boot-123"}
    with TestClient(app) as client:
        assert client.get("/meta").status_code == 401
        assert client.get("/meta", headers=boot).status_code == 403  # setup token only exchanges
        first = client.post("/auth/bootstrap", json={"subject": "owner@acme.com"}, headers=boot)
        assert first.status_code == 201
        assert client.post("/auth/bootstrap", json={}, headers=boot).status_code == 401  # single use
        admin = {"Authorization": f"Bearer {first.json()['token']}"}
        viewer = client.post("/auth/tokens", json={"name": "viewer-token", "subject": "vi@acme.com", "roles": ["viewer"]},
                             headers=admin).json()["token"]
        req = client.post("/auth/tokens", json={"name": "requester-token", "subject": "re@acme.com", "roles": ["requester"]},
                          headers=admin).json()
        v, r = {"Authorization": f"Bearer {viewer}"}, {"Authorization": f"Bearer {req['token']}"}
        assert client.get("/meta", headers=v).status_code == 200
        assert client.post("/projects", json=NEW, headers=v).status_code == 403
        created = client.post("/projects", json={**NEW, "autonomy": "L2"}, headers=r)
        assert created.status_code == 201
        run_id = created.json()["run_id"]
        client.post(f"/runs/{run_id}/actions", json={"action": "start"}, headers=r)
        detail = _wait_pending_auth(client, run_id, r)
        pending = next(a for a in detail["approvals"] if a["status"] == "pending")
        assert pending["approver_role"] == "architect"
        denied = client.post(f"/approvals/{pending['id']}", json={"decision": "approved"}, headers=r)
        assert denied.status_code == 403  # requester is not the architect
        assert client.get("/audit", headers=r).status_code == 403
        assert client.post(f"/auth/tokens/{req['id']}/revoke", headers=admin).status_code == 200
        assert client.get("/meta", headers=r).status_code == 401
        client.post(f"/runs/{run_id}/actions", json={"action": "cancel"}, headers=admin)


def _wait_pending_auth(client, run_id, headers, timeout=60):
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = client.get(f"/runs/{run_id}", headers=headers).json()
        if any(a["status"] == "pending" for a in detail["approvals"]):
            return detail
        time.sleep(0.2)
    raise AssertionError("no approval")


def test_proxy_mode_reads_sso_headers_and_maps_groups(isolated_env, monkeypatch, tmp_path):
    monkeypatch.setenv("SPECLOOM_AUTH", "proxy")
    monkeypatch.setenv("SPECLOOM_TRUST_TESTCLIENT", "1")
    with TestClient(app) as client:
        assert client.get("/meta").status_code == 401  # no identity forwarded
        me = client.get("/auth/me", headers={"X-Forwarded-Email": "sara@acme.com",
                                             "X-Forwarded-Groups": "eng"}).json()
        assert me["subject"] == "sara@acme.com" and me["roles"] == ["viewer"]
    monkeypatch.setenv("SPECLOOM_TRUST_TESTCLIENT", "0")
    with TestClient(app) as client:
        r = client.get("/auth/me", headers={"X-Forwarded-Email": "evil@x.com"})
        assert r.status_code == 401  # headers are ignored from untrusted networks


def test_audit_chain_detects_tampering(isolated_env):
    for i in range(3):
        audit.record("a@acme.com", "test.action", f"t:{i}", {"i": i})
    assert audit.verify() == {"ok": True, "entries": 3, "broken_at": None}
    from specloom.db import session_scope
    from specloom.models import AuditEntry

    with session_scope() as s:
        row = s.get(AuditEntry, 2)
        row.details = {"i": 99}
    result = audit.verify()
    assert not result["ok"] and result["broken_at"] == 2


# ---------------------------------------------------------------- reviews over time


class ListeningHarness(SimulatedHarness):
    def __init__(self) -> None:
        self.feedback: dict[str, str] = {}

    async def run(self, task, workdir: Path, emit):
        if task.params.get("feedback"):
            self.feedback[task.node_key] = task.params["feedback"]
        return await super().run(task, workdir, emit)


def test_request_changes_sends_comments_back_and_asks_again(isolated_env):
    original = harness_mod.get_harness("simulated")
    fake = ListeningHarness()
    harness_mod.register(fake)
    try:
        with TestClient(app) as client:
            run_id = client.post("/projects", json={**NEW, "features": ["Book slot"]}).json()["run_id"]
            client.post(f"/runs/{run_id}/actions", json={"action": "start"})
            detail = _wait_pending(client, run_id)
            first = next(a for a in detail["approvals"] if a["status"] == "pending")
            assert first["node_key"] == "a.analyze" and first["evidence"]["spec_files"]
            r = client.post(f"/approvals/{first['id']}", json={"decision": "changes_requested"})
            assert r.status_code == 422  # a comment is required
            client.post(f"/approvals/{first['id']}", json={"decision": "changes_requested",
                                                            "comment": "Add Arabic RTL support to every screen"})
            detail = _wait_pending(client, run_id)
            second = next(a for a in detail["approvals"] if a["status"] == "pending")
            assert second["node_key"] == "a.analyze" and second["round"] == 2
            assert "Arabic RTL" in fake.feedback["t04.ux"] and "requested changes" in fake.feedback["t04.ux"]
            client.post(f"/approvals/{second['id']}", json={"decision": "approved"})
            detail = _wait_pending(client, run_id)
            third = next(a for a in detail["approvals"] if a["status"] == "pending")
            assert third["node_key"] == "a.release"
            client.post(f"/approvals/{third['id']}", json={"decision": "approved"})
            detail = _wait(client, run_id, {"passed", "failed"})
            assert detail["run"]["status"] == "passed"
            trail = client.get("/audit").json()
            assert any(e["action"] == "approval.changes_requested" for e in trail)
    finally:
        harness_mod.register(original)


# ---------------------------------------------------------------- isolation


def test_docker_sandbox_is_locked_down_and_keeps_secrets_off_argv(monkeypatch, tmp_path):
    monkeypatch.setenv("SPECLOOM_PATH_MAP", f"{tmp_path}=/host/projects")
    sb = Sandbox(mode="docker", image="specloom-sandbox:test")
    argv = sb.docker_argv(["claude", "-p", "hi"], tmp_path / "p", {"ANTHROPIC_API_KEY": "sk-secret"},
                          [Mount(tmp_path / "src", "/source")], "specloom-x")
    joined = " ".join(argv)
    for flag in ("--cap-drop ALL", "no-new-privileges", "--read-only", "--user 10001:10001", "--pids-limit"):
        assert flag in joined
    assert "sk-secret" not in joined and "-e ANTHROPIC_API_KEY" in joined
    assert "/host/projects/p:/work:rw" in joined and "/host/projects/src:/source:ro" in joined


def test_tasks_only_receive_their_scoped_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-model")
    monkeypatch.setenv("AZURE_CLIENT_SECRET", "azure-admin-secret")
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    assert "AZURE_CLIENT_SECRET" not in model_env("claude_code")
    code, out = asyncio.run(Sandbox(mode="local").run("env", tmp_path, env_names=model_env("claude_code")))
    assert code == 0
    assert "sk-model" in out and "azure-admin-secret" not in out and "postgresql://secret" not in out


def test_parallel_worktrees_merge_and_report_conflicts(isolated_env):
    product = workspace.unique_dir("demo")
    workspace.init_product(product, "Demo", "base")
    wt1, b1 = workspace.create_worktree(product, "t1", "main")
    wt2, b2 = workspace.create_worktree(product, "t2", "main")
    (wt1 / "README.md").write_text("# Demo\n\nversion one\n")
    (wt2 / "README.md").write_text("# Demo\n\nversion two\n")
    (wt2 / "stray.txt").write_text("not owned")
    merged, dropped, conflicts = asyncio.run(workspace.finish_task(product, wt1, b1, "main", ["README.md"], "t1"))
    assert merged and not conflicts
    merged, dropped, conflicts = asyncio.run(workspace.finish_task(product, wt2, b2, "main", ["README.md"], "t2"))
    assert not merged and conflicts == ["README.md"] and dropped == ["stray.txt"]
    assert "version one" in (product / "README.md").read_text()
    for wt, b in ((wt1, b1), (wt2, b2)):
        workspace.remove_worktree(product, wt, b)
    assert not workspace.git(product, "status", "--porcelain").stdout.strip()


def test_infrastructure_state_is_never_committed(isolated_env, tmp_path):
    product = workspace.unique_dir("statey")
    workspace.init_product(product, "Statey", "x")
    gitignore = (product / ".gitignore").read_text()
    assert "*.tfstate" in gitignore and ".terraform/" in gitignore and "*.tfvars" in gitignore
    (product / "infra").mkdir()
    (product / "infra" / "terraform.tfstate").write_text("{}")
    workspace.git(product, "add", "-f", "infra/terraform.tfstate")
    workspace.git(product, "commit", "-m", "oops")
    from specloom import packs

    ctx = GateContext(product_dir=product, source_dir=None, params={}, stack=packs.get_stack("standard"),
                      guardrails=packs.get_guardrails("default-secure"), org=packs.get_org_profile("default"),
                      simulated=True, branch=None, run_results={})

    async def noop(level, msg):
        return None

    result = asyncio.run(run_gate("security_scan", ctx, noop))
    assert not result.ok and "infra/terraform.tfstate" in result.summary


# ---------------------------------------------------------------- quality checks


def test_sections_need_real_content(tmp_path):
    doc = tmp_path / "brd.md"
    doc.write_text("# BRD\n## Objectives\nTBD\n## Constraints\n" + "word " * 50 + "\n")
    problems = check_sections(tmp_path, {"brd.md": ["## Objectives", "## Constraints"]})
    assert len(problems) == 1 and "Objectives" in problems[0] and "only 1 words" in problems[0]


def test_every_feature_has_a_story_with_acceptance_criteria(tmp_path):
    (tmp_path / "prd.md").write_text(
        "## Features\n### F01: Book\n### F02: Cancel\n## User stories\n"
        "### US-01 (F01) Book a slot\nAcceptance criteria: Given a user When they book Then it is saved\n"
        "### US-02 (F01) Book again\nNothing here\n")
    problems = check_stories(tmp_path, "prd.md")
    assert any("F02" in p for p in problems) and any("US-02" in p for p in problems)
    assert not any("US-01" in p for p in problems)


def test_traceability_gate(tmp_path):
    from specloom import packs

    (tmp_path / "docs" / "spec").mkdir(parents=True)
    (tmp_path / "docs" / "spec" / "prd.md").write_text("US-01 book\nUS-02 cancel\n")
    (tmp_path / "tests" / "e2e").mkdir(parents=True)
    (tmp_path / "tests" / "e2e" / "book.spec.ts").write_text("test('US-01 books a slot', ...)")
    ctx = GateContext(product_dir=tmp_path, source_dir=None, params={}, stack=packs.get_stack("standard"),
                      guardrails={}, org={}, simulated=False, branch=None, run_results={})

    async def noop(level, msg):
        return None

    result = asyncio.run(run_gate("traceability", ctx, noop))
    assert not result.ok and "US-02" in result.summary


# ---------------------------------------------------------------- operations & durability


def test_rollback_and_destroy_are_ops_runs(isolated_env):
    with TestClient(app) as client:
        created = client.post("/projects", json={**NEW, "autonomy": "L3", "features": ["Book slot"]}).json()
        client.post(f"/runs/{created['run_id']}/actions", json={"action": "start"})
        first = _wait(client, created["run_id"], {"passed", "failed"})
        assert first["run"]["status"] == "passed", [(n["key"], n["summary"][:500]) for n in first["nodes"]
                                                    if n["status"] == "failed"]
        dep = client.get(f"/runs/{created['run_id']}/deployment").json()
        assert "local" in dep["environments"] and dep["releases"] == ["v1.0.0"]
        bad = client.post(f"/runs/{created['run_id']}/ops", json={"op": "rollback", "environment": "local",
                                                                  "tag": "v9.9.9"})
        assert bad.status_code == 400 and "not found" in bad.json()["detail"]
        for op in ({"op": "rollback", "environment": "local", "tag": "v1.0.0"}, {"op": "destroy", "environment": "local"}):
            r = client.post(f"/runs/{created['run_id']}/ops", json=op)
            assert r.status_code == 201, r.text
            detail = _wait(client, r.json()["run_id"], {"passed", "failed"})
            assert detail["run"]["status"] == "passed" and detail["run"]["kind"] == "ops"
        actions = {e["action"] for e in client.get("/audit").json()}
        assert {"ops.rollback", "ops.destroy"} <= actions


def test_worker_resumes_live_runs_after_restart(isolated_env):
    with TestClient(app) as client:
        run_id = client.post("/projects", json={**NEW, "autonomy": "L3", "features": ["Book slot"]}).json()["run_id"]
    # Simulate a worker that died mid-run: the run is marked running but nothing executes it.
    from specloom.db import session_scope
    from specloom.models import Run

    with session_scope() as s:
        s.get(Run, run_id).status = "running"
    with TestClient(app) as client:  # a new worker starts
        detail = _wait(client, run_id, {"passed", "failed"})
        assert detail["run"]["status"] == "passed"
        events = client.get(f"/runs/{run_id}/events/list?limit=2000").json()
        assert any("Worker restarted" in e["message"] for e in events)


def test_metrics_endpoint(isolated_env):
    with TestClient(app) as client:
        text = client.get("/metrics").text
        assert "specloom_runs" in text and "specloom_cost_usd_total" in text


def test_old_database_is_upgraded_in_place(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("create table runs (id integer primary key, project_id int, status varchar(16), harness varchar(32),"
                " autonomy varchar(4), budget_usd float, spent_usd float, max_parallel int, branch varchar(200),"
                " dot text, error text, created_at datetime, started_at datetime, finished_at datetime)")
    con.commit()
    con.close()
    from specloom.db import init_engine

    init_engine(f"sqlite:///{db}")
    cols = {r[1] for r in sqlite3.connect(db).execute("pragma table_info(runs)")}
    assert {"heartbeat_at", "work_ref", "cost_estimated", "kind"} <= cols


@pytest.mark.parametrize("payload", [{"op": "destroy", "environment": "Prod!"}, {"op": "rollback", "environment": "x",
                                                                                 "tag": "latest"}])
def test_ops_input_is_validated(isolated_env, payload):
    with TestClient(app) as client:
        assert client.post("/runs/1/ops", json=payload).status_code == 422


def test_separate_worker_mode_api_holds_no_execution(isolated_env, monkeypatch):
    monkeypatch.setenv("SPECLOOM_EMBEDDED_WORKER", "0")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    with TestClient(app) as client:
        assert client.get("/meta").json()["worker_online"] is False
        r = client.post("/projects", json=NEW)
        assert r.status_code == 400 and "worker" in r.json()["detail"]
        from specloom.worker import publish_status

        publish_status()  # what a running worker does every 10 s
        meta = client.get("/meta").json()
        assert meta["worker_online"] and any(h["id"] == "simulated" and h["available"] for h in meta["harnesses"])
        created = client.post("/projects", json=NEW)
        assert created.status_code == 201
        client.post(f"/runs/{created.json()['run_id']}/actions", json={"action": "start"})
        import time

        time.sleep(1.5)
        detail = client.get(f"/runs/{created.json()['run_id']}").json()
        assert detail["run"]["status"] == "draft"  # the API queued the command but never executed anything


def test_api_is_reachable_under_sso_prefix(isolated_env):
    with TestClient(app) as client:
        assert client.get("/api/health").json()["status"] == "ok"

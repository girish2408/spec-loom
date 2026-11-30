"""End-to-end runs through the HTTP API using the simulated harness."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from specloom.main import app


def _wait(client: TestClient, run_id: int, statuses: set[str], timeout: float = 60) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = client.get(f"/runs/{run_id}").json()
        if detail["run"]["status"] in statuses:
            return detail
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} stuck in {detail['run']['status']}")


def _wait_pending(client: TestClient, run_id: int, timeout: float = 60, headers: dict | None = None) -> dict:
    """Wait until a decision is needed (a pending approval) or the run ends."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = client.get(f"/runs/{run_id}", headers=headers or {}).json()
        if any(a["status"] == "pending" for a in detail["approvals"]) or detail["run"]["status"] in ("failed", "passed"):
            return detail
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} never asked for a decision")


NEW = {
    "door": "new", "name": "ClinicQ", "description": "Clinic booking app with WhatsApp reminders for patients",
    "platforms": ["web", "ios", "android"], "features": ["Book slot", "Cancel slot", "Reminders"],
    "harness": "simulated", "autonomy": "L2", "max_parallel": 4,
}


def test_new_project_full_run_with_approvals(isolated_env):
    with TestClient(app) as client:
        created = client.post("/projects", json=NEW)
        assert created.status_code == 201, created.text
        run_id = created.json()["run_id"]
        assert client.post(f"/runs/{run_id}/actions", json={"action": "start"}).status_code == 200

        for _ in range(2):  # analyze + release approvals at L2
            detail = _wait_pending(client, run_id)
            pending = [a for a in detail["approvals"] if a["status"] == "pending"]
            assert pending
            r = client.post(f"/approvals/{pending[0]['id']}", json={"decision": "approved", "comment": "ok"})
            assert r.status_code == 200

        detail = _wait(client, run_id, {"passed", "failed"})
        failed = [n for n in detail["nodes"] if n["status"] == "failed"]
        assert detail["run"]["status"] == "passed", failed
        # parallelism actually happened in wave 3
        w3 = [n for n in detail["nodes"] if n["wave"] == 3 and n["started_at"]]
        assert any(a["started_at"] < b["finished_at"] and b["started_at"] < a["finished_at"]
                   for a in w3 for b in w3 if a["key"] < b["key"]), "expected overlapping wave-3 tasks"
        # one build task per story and lane, acceptance criteria verbatim, backend -> frontend edge per story
        story_nodes = [n for n in detail["nodes"] if n["key"].endswith(".us-01")]
        assert {n["lane"] for n in story_nodes} >= {"backend", "web"}
        web = next(n for n in story_nodes if n["lane"] == "web")
        assert "t12.backend.us-01" in web["depends_on"]
        assert not any(n["key"].endswith(".f01") and n["lane"] == "backend" for n in detail["nodes"])

        files = client.get(f"/runs/{run_id}/files").json()["files"]
        assert "docs/spec/prd.md" in files and "docs/spec/contracts/VERSION" in files
        workspace_path = created.json()["workspace_path"]
        from specloom import workspace

        log = workspace.git(__import__("pathlib").Path(workspace_path), "log", "--oneline").stdout
        assert "release: spec v1.0.0" in log
        events = client.get(f"/runs/{run_id}/events/list").json()
        assert any("Run completed successfully" in e["message"] for e in events)


def test_change_bug_auto_merges_on_green(isolated_env):
    with TestClient(app) as client:
        first = client.post("/projects", json={**NEW, "autonomy": "L3"}).json()
        client.post(f"/runs/{first['run_id']}/actions", json={"action": "start"})
        _wait(client, first["run_id"], {"passed"})
        product = first["workspace_path"].rstrip("/").split("/")[-1]

        change = client.post("/projects", json={
            "door": "change", "name": "WhatsApp fix", "target_product": product, "change_type": "bug",
            "description": "Android users do not get the WhatsApp booking confirmation", "affected_lanes": ["backend"],
            "harness": "simulated", "autonomy": "L2",
        })
        assert change.status_code == 201, change.text
        run_id = change.json()["run_id"]
        client.post(f"/runs/{run_id}/actions", json={"action": "start"})
        detail = _wait(client, run_id, {"passed", "failed", "waiting"})
        assert detail["run"]["status"] == "passed", detail
        assert detail["approvals"] == []  # no human needed for a bug
        products = client.get("/workspace").json()["products"]
        assert any(p["name"] == product and p["version"] == "1.1.0" for p in products)


def test_adopt_existing_folder_never_touches_source(isolated_env):
    src = isolated_env["sources"] / "vibe-app"
    src.mkdir()
    (src / "index.js").write_text("console.log('hi')\n")
    before = (src / "index.js").read_text()
    with TestClient(app) as client:
        created = client.post("/projects", json={
            "door": "adopt", "name": "Vibe App", "source_path": "vibe-app", "platforms": ["web"],
            "harness": "simulated", "autonomy": "L3",
        })
        assert created.status_code == 201, created.text
        run_id = created.json()["run_id"]
        assert created.json()["workspace_path"].endswith("vibe-app-adopted")
        client.post(f"/runs/{run_id}/actions", json={"action": "start"})
        detail = _wait(client, run_id, {"passed", "failed"})
        assert detail["run"]["status"] == "passed", [n for n in detail["nodes"] if n["status"] == "failed"]
        files = client.get(f"/runs/{run_id}/files").json()["files"]
        assert "docs/spec/compliance-report.md" in files
    assert (src / "index.js").read_text() == before
    assert sorted(p.name for p in src.iterdir()) == ["index.js"]


def test_validation_errors_are_readable(isolated_env):
    with TestClient(app) as client:
        r = client.post("/projects", json={"door": "new", "name": "XY", "description": "short"})
        assert r.status_code == 422
        assert "20 characters" in r.json()["detail"]
        r = client.post("/intake/review", json={**NEW, "features": []})
        topics = {q["topic"] for q in r.json()["questions"]}
        assert {"features", "notifications"} <= topics

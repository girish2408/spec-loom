"""Golden fixture projects (benchmarks/golden): compiled graphs keep their shape; one runs end to end."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from specloom.main import app

GOLDEN = Path(__file__).resolve().parents[3] / "benchmarks" / "golden"
FIXTURES = sorted(GOLDEN.glob("*.yaml"))


@pytest.mark.parametrize("fixture", FIXTURES, ids=[f.stem for f in FIXTURES])
def test_golden_graph(isolated_env, fixture: Path):
    spec = yaml.safe_load(fixture.read_text())
    expect = spec["expect"]
    with TestClient(app) as client:
        created = client.post("/projects", json=spec["request"])
        assert created.status_code == 201, created.text
        plan = client.get(f"/runs/{created.json()['run_id']}/plan").json()
    keys = {t["key"]: t for t in plan["tasks"]}
    missing = [k for k in expect.get("tasks", []) if k not in keys]
    assert not missing, f"{fixture.stem}: expected tasks missing {missing}"
    assert not [k for k in expect.get("absent", []) if k in keys]
    for key, lock in (expect.get("locks") or {}).items():
        assert lock in keys[key]["locks"]
    assert plan["remaining_hours"] >= expect.get("min_critical_path_hours", 0)


@pytest.mark.slow
def test_golden_run_writes_metrics_and_retro(isolated_env):
    spec = yaml.safe_load((GOLDEN / "web-crud.yaml").read_text())
    from .test_e2e import _wait

    with TestClient(app) as client:
        created = client.post("/projects", json=spec["request"]).json()
        run_id = created["run_id"]
        client.post(f"/runs/{run_id}/actions", json={"action": "start"})
        detail = _wait(client, run_id, {"passed", "failed"})
        assert detail["run"]["status"] == "passed", [(n["key"], n["summary"][:500]) for n in detail["nodes"] if n["status"] == "failed"]
        metrics = client.get(f"/runs/{run_id}/metrics").json()
        assert metrics["agent_h"] > 0 and metrics["estimate_h"] > 0 and "escalations" in metrics
        assert set(metrics["feature_time_h"]) == {"US-01", "US-02", "US-03"}
        evidence = client.get(f"/runs/{run_id}/evidence").json()
        assert evidence["tasks"] and evidence["stale"] == []
    retro = Path(created["workspace_path"]) / "docs" / "governance" / f"retro-run-{run_id}.md"
    assert retro.is_file() and "## Escalations" in retro.read_text()

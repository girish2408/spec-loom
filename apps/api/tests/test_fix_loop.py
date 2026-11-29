"""Converge loop: a failed gate sends its failure back to the upstream agents, which fix it, then the gate re-runs."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from specloom import harness as harness_mod
from specloom.harness.simulated import SimulatedHarness
from specloom.main import app

from .test_e2e import NEW, _wait

# A fake key assembled at runtime so secret scanners on this repository don't flag the test itself.
_PEM = "PRIVATE " + "KEY"
LEAK = f"-----BEGIN {_PEM}-----\nabc\n-----END {_PEM}-----\n"


class LeakyHarness(SimulatedHarness):
    """Backend build leaks a private key; it only cleans up once it receives gate feedback."""

    def __init__(self, fixes_after: int | None) -> None:
        self.fixes_after = fixes_after  # None = never fixes
        self.feedback_seen: list[str] = []

    async def run(self, task, workdir: Path, emit):
        result = await super().run(task, workdir, emit)
        if task.node_key.startswith("t12.backend"):
            leak = workdir / "services" / "api" / "key.pem"
            feedback = task.params.get("feedback")
            if feedback:
                self.feedback_seen.append(feedback)
            fixed = feedback and self.fixes_after is not None and len(self.feedback_seen) >= self.fixes_after
            if fixed:
                leak.unlink(missing_ok=True)
            else:
                leak.parent.mkdir(parents=True, exist_ok=True)
                leak.write_text(LEAK)
        return result


@pytest.fixture
def leaky(request):
    original = harness_mod.get_harness("simulated")
    fake = LeakyHarness(request.param)
    harness_mod.register(fake)
    yield fake
    harness_mod.register(original)


@pytest.mark.parametrize("leaky", [1], indirect=True)
def test_failed_gate_loops_back_and_fixes(isolated_env, leaky):
    with TestClient(app) as client:
        run_id = client.post("/projects", json={**NEW, "autonomy": "L3", "features": ["Book slot"]}).json()["run_id"]
        client.post(f"/runs/{run_id}/actions", json={"action": "start"})
        detail = _wait(client, run_id, {"passed", "failed"}, timeout=90)
        events = client.get(f"/runs/{run_id}/events/list?limit=2000").json()
        assert detail["run"]["status"] == "passed", [n for n in detail["nodes"] if n["status"] == "failed"]
        assert any("Fix loop 1/3" in e["message"] for e in events)
        assert leaky.feedback_seen and "no-private-keys" in leaky.feedback_seen[0]
        sec = next(n for n in detail["nodes"] if n["key"] == "g.security")
        assert sec["status"] == "passed"


@pytest.mark.parametrize("leaky", [None], indirect=True)
def test_loop_gives_up_after_max_loops(isolated_env, leaky):
    with TestClient(app) as client:
        run_id = client.post("/projects", json={**NEW, "autonomy": "L3", "features": ["Book slot"]}).json()["run_id"]
        client.post(f"/runs/{run_id}/actions", json={"action": "start"})
        detail = _wait(client, run_id, {"passed", "failed"}, timeout=120)
        events = client.get(f"/runs/{run_id}/events/list?limit=2000").json()
        trail = [(e["node_key"], e["message"][:160]) for e in events
                 if (e["node_key"] or "").startswith(("g.security", "t12")) or "loop" in e["message"].lower()]
        assert detail["run"]["status"] == "failed", trail
        assert any("Fix loop 3/3" in e["message"] for e in events)
        assert any("no fix loops left" in e["message"] for e in events)
        backend_events = [e["message"] for e in events if (e["node_key"] or "").startswith("t12.backend")]
        assert len(leaky.feedback_seen) == 3, backend_events


class ForgetfulHarness(SimulatedHarness):
    """T03 forgets the user stories section until it is told what is missing."""

    def __init__(self) -> None:
        self.calls = 0
        self.feedback: list[str] = []

    async def run(self, task, workdir: Path, emit):
        result = await super().run(task, workdir, emit)
        if task.node_key == "t03.stories":
            self.calls += 1
            if task.params.get("feedback"):
                self.feedback.append(task.params["feedback"])
            else:
                prd = workdir / "docs" / "spec" / "prd.md"
                prd.write_text(prd.read_text().replace("## User stories", "## Notes"))
        return result


def test_each_task_loops_until_its_own_checks_pass(isolated_env):
    original = harness_mod.get_harness("simulated")
    fake = ForgetfulHarness()
    harness_mod.register(fake)
    try:
        with TestClient(app) as client:
            run_id = client.post("/projects", json={**NEW, "autonomy": "L3", "features": ["Book slot"]}).json()["run_id"]
            client.post(f"/runs/{run_id}/actions", json={"action": "start"})
            detail = _wait(client, run_id, {"passed", "failed"}, timeout=90)
            assert detail["run"]["status"] == "passed"
            node = next(n for n in detail["nodes"] if n["key"] == "t03.stories")
            assert node["task_loops"] == 2 and node["task_no"] == "T03"
            assert fake.calls == 2 and "## User stories" in fake.feedback[0]
            events = client.get(f"/runs/{run_id}/events/list?limit=2000").json()
            assert any("Task loop 2/3" in e["message"] for e in events)
    finally:
        harness_mod.register(original)


class StrayHarness(SimulatedHarness):
    """T02 also scribbles outside its owned paths; SpecLoom must revert that."""

    async def run(self, task, workdir: Path, emit):
        result = await super().run(task, workdir, emit)
        if task.node_key == "t02.brd":
            (workdir / "rogue.txt").write_text("not mine")
        return result


def test_changes_outside_owned_paths_are_reverted(isolated_env):
    original = harness_mod.get_harness("simulated")
    harness_mod.register(StrayHarness())
    try:
        with TestClient(app) as client:
            created = client.post("/projects", json={**NEW, "autonomy": "L3", "features": ["Book slot"]}).json()
            client.post(f"/runs/{created['run_id']}/actions", json={"action": "start"})
            detail = _wait(client, created["run_id"], {"passed", "failed"}, timeout=90)
            assert detail["run"]["status"] == "passed"
            assert not (Path(created["workspace_path"]) / "rogue.txt").exists()
            events = client.get(f"/runs/{created['run_id']}/events/list?limit=2000").json()
            assert any("outside owned paths: rogue.txt" in e["message"] for e in events)
    finally:
        harness_mod.register(original)

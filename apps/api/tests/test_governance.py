"""Governance: requirements baseline, change requests, ledger and lessons learnt (docs/specs/governance.md)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from specloom import governance, packs
from specloom.db import session_scope
from specloom.graph import compile_graph
from specloom.intake import Intake
from specloom.main import app
from specloom.models import LedgerEntry, Lesson
from specloom.runner.gates import GateContext, run_gate
from tests.test_e2e import NEW, _wait, _wait_pending


async def _noop(level: str, message: str) -> None:
    return None


def _gate_ctx(product_dir: Path, **params) -> GateContext:
    return GateContext(product_dir=product_dir, source_dir=None, params=params, stack={}, guardrails={}, org={},
                       simulated=True, branch=None, run_results={})


def test_full_lifecycle_baseline_cr_ledger(isolated_env):
    with TestClient(app) as client:
        first = client.post("/projects", json={**NEW, "autonomy": "L3", "features": ["Book slot"]}).json()
        client.post(f"/runs/{first['run_id']}/actions", json={"action": "start"})
        assert _wait(client, first["run_id"], {"passed", "failed"})["run"]["status"] == "passed"
        product_dir = Path(first["workspace_path"])
        product = product_dir.name

        # requirements were baselined, released, and the ledger was exported into the product
        baseline = json.loads((product_dir / "docs/spec/baseline.json").read_text())
        assert baseline["version"] == "1.0" and "docs/spec/prd.md" in baseline["files"]
        ledger = client.get("/governance/ledger", params={"product": product}).json()
        refs = [e["ref"] for e in ledger["entries"]]
        assert "BL-1.0" in refs and "REL-1.0.0" in refs and ledger["verify"]["ok"]
        assert (product_dir / "docs/governance/ledger.md").is_file()
        assert (product_dir / "docs/governance/lessons-learnt.md").is_file()

        # a change is raised without starting work ...
        raised = client.post(f"/runs/{first['run_id']}/change-requests", json={
            "title": "Confirmation email missing", "description": "Patients get no email after booking a slot",
            "change_type": "bug"})
        assert raised.status_code == 201 and raised.json()["ref"] == "CR-001"
        crs = client.get("/governance/ledger", params={"product": product}).json()["change_requests"]
        assert crs[0]["status"] == "proposed"

        # ... then delivered through the change door, which re-baselines under the CR id
        change = client.post("/projects", json={
            "door": "change", "name": "Confirmation email", "target_product": product, "change_type": "bug",
            "cr_ref": "CR-001", "description": "Patients get no email after booking a slot",
            "affected_lanes": ["backend"], "harness": "simulated", "autonomy": "L2"})
        assert change.status_code == 201, change.text
        run_id = change.json()["run_id"]
        client.post(f"/runs/{run_id}/actions", json={"action": "start"})
        detail = _wait(client, run_id, {"passed", "failed"})
        assert detail["run"]["status"] == "passed", [n for n in detail["nodes"] if n["status"] == "failed"]
        ledger = client.get("/governance/ledger", params={"product": product}).json()
        cr = next(c for c in ledger["change_requests"] if c["ref"] == "CR-001")
        assert [h["status"] for h in cr["history"]] == ["proposed", "in_progress", "delivered"]
        assert any(e["ref"] == "BL-1.1.0" for e in ledger["entries"]) and ledger["verify"]["ok"]
        rebased = json.loads((product_dir / "docs/spec/baseline.json").read_text())
        assert rebased["version"] == "1.1.0" and rebased["change_request"] == "CR-001"

        # the same CR cannot be delivered twice
        again = client.post("/projects", json={
            "door": "change", "name": "Again", "target_product": product, "change_type": "bug", "cr_ref": "CR-001",
            "description": "Patients get no email after booking a slot", "harness": "simulated"})
        assert again.status_code == 400 or again.status_code == 422, again.text


def test_review_comment_becomes_a_lesson_applied_to_the_next_project(isolated_env):
    with TestClient(app) as client:
        first = client.post("/projects", json={**NEW, "features": ["Book slot"]}).json()
        run_id = first["run_id"]
        client.post(f"/runs/{run_id}/actions", json={"action": "start"})
        pending = next(a for a in _wait_pending(client, run_id)["approvals"] if a["status"] == "pending")
        client.post(f"/approvals/{pending['id']}", json={"decision": "changes_requested",
                                                         "comment": "Add Arabic RTL support to every screen"})
        detail = _wait_pending(client, run_id)  # round 2: the worker has processed the review
        assert any(a["round"] == 2 and a["status"] == "pending" for a in detail["approvals"])
        lessons = client.get("/lessons").json()
        lesson = next(x for x in lessons if "Arabic RTL" in x["guidance"])
        assert lesson["status"] == "proposed" and lesson["source"] == "review" and "T04" in lesson["playbooks"]
        client.post(f"/runs/{run_id}/actions", json={"action": "cancel"})

        # proposed lessons are not applied; an architect activates it
        assert not client.get("/lessons", params={"status": "active"}).json()
        assert client.patch(f"/lessons/{lesson['id']}", json={"status": "active"}).status_code == 200
        review = client.post("/intake/review", json={**NEW, "name": "ClinicQ Two"}).json()
        assert any(x["ref"] == lesson["ref"] for x in review["lessons"])

        second = client.post("/projects", json={**NEW, "name": "ClinicQ Two"}).json()
        detail = client.get(f"/runs/{second['run_id']}").json()
        ux = next(n for n in detail["nodes"] if n["key"] == "t04.ux")
        assert "Lessons from earlier projects" in ux["instructions"] and "Arabic RTL" in ux["instructions"]
        ledger = client.get("/governance/ledger", params={"product": Path(second["workspace_path"]).name}).json()
        assert any(e["kind"] == "lessons_applied" for e in ledger["entries"])
        assert client.get("/lessons").json()[0]["times_applied"] >= 1
        assert lesson["ref"] in client.get("/lessons/export").text


def test_same_problem_counts_occurrences_and_recurrences(isolated_env):
    with TestClient(app) as client:
        run_id = client.post("/projects", json={**NEW, "features": ["Book slot"]}).json()["run_id"]
    first = governance.raise_lesson(run_id, "gate", "gate:traceability", "Every story has a test", ["T16"],
                                    "These user stories have no end-to-end test: US-07.")
    again = governance.raise_lesson(run_id, "gate", "gate:traceability", "Every story has a test", ["T16"],
                                    "These user stories have no end-to-end test: US-12.")
    assert first == again
    with session_scope() as s:
        lesson = s.scalar(select(Lesson).where(Lesson.ref == first))
        assert lesson.occurrences == 2 and lesson.scope == {}


def test_requirements_are_fixed_after_the_baseline(tmp_path: Path):
    spec = tmp_path / "docs/spec"
    spec.mkdir(parents=True)
    (spec / "prd.md").write_text("# PRD\n")
    governance.write_baseline(tmp_path, "1.0", ["docs/spec/prd.md"])
    assert asyncio.run(run_gate("baseline_intact", _gate_ctx(tmp_path), _noop)).ok
    (spec / "prd.md").write_text("# PRD\nA new requirement slipped in without a CR\n")
    assert governance.baseline_drift(tmp_path) == ["docs/spec/prd.md"]
    result = asyncio.run(run_gate("baseline_intact", _gate_ctx(tmp_path), _noop))
    assert not result.ok and "outside a change request" in result.summary
    final = asyncio.run(run_gate("finalize", _gate_ctx(tmp_path, version="1.0.0"), _noop))
    assert not final.ok and "Raise a change request" in final.summary


def test_feature_change_needs_cr_approval_before_code():
    intake = Intake(door="change", name="Loyalty points", description="Customers earn points on every order",
                    target_product="shop", change_type="feature", cr_ref="CR-004", platforms=["web"])
    nodes = {n.key: n for n in compile_graph(intake, packs.get_stack("standard"), packs.get_org_profile("default"),
                                                   change_id="cr-004")}
    assert nodes["a.cr"].required and nodes["a.cr"].params["review_guide"]["id"] == "change_request"
    assert all(n.depends_on == ["a.cr"] for k, n in nodes.items() if k.startswith("w3."))
    assert nodes["w0.clarify"].depends_on == ["g.baseline_intact"]
    assert "docs/spec/prd.md" in nodes["w1.delta"].owns
    assert nodes["g.done"].params["cr"] == "CR-004"
    assert any("changes/cr-004" in o for o in nodes["w1.impact"].owns)


def test_ledger_tampering_is_detected(isolated_env, tmp_path: Path):
    product = tmp_path / "p"
    product.mkdir()
    governance.append(product, "change_request", "First", status="proposed")
    governance.append(product, "decision", "Approved: spec", status="approved", actor="ana")
    assert governance.verify(product)["ok"]
    with session_scope() as s:
        row = s.scalar(select(LedgerEntry).where(LedgerEntry.ref == "DEC-001"))
        row.actor = "someone-else"
    assert governance.verify(product) == {"ok": False, "entries": 2, "broken_at": 2}


def test_same_problem_in_other_words_is_one_lesson(isolated_env):
    with TestClient(app) as client:
        run_id = client.post("/projects", json={**NEW, "features": ["Book slot"]}).json()["run_id"]
    first = governance.raise_lesson(run_id, "review", "review:a.analyze", "Approve the specification", ["T04"],
                                    "Every screen must support Arabic right-to-left layout and Arabic fonts")
    second = governance.raise_lesson(run_id, "review", "review:a.analyze", "Approve the specification", ["T04"],
                                     "Every screen must support Arabic right-to-left layout and fonts, please")
    other = governance.raise_lesson(run_id, "review", "review:a.analyze", "Approve the specification", ["T04"],
                                    "Add a dark mode toggle to the settings page")
    assert first == second != other

"""The framework keeps itself current and learns from runs: freshness, lesson promotion, hot gates, CR churn."""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from specloom import evolution, governance
from specloom.db import session_scope
from specloom.main import app
from specloom.models import Lesson, Node, Project, Run


def _lesson(ref: str, occurrences=1, recurrences=0, applied=0, status="active") -> None:
    with session_scope() as s:
        s.add(Lesson(ref=ref, signature=ref, source="gate", title=f"Lesson {ref} title", guidance="Validate input.",
                     playbooks=["build"], status=status, occurrences=occurrences, recurrences=recurrences,
                     times_applied=applied))


def _runs_with_gate(check: str, failing: int, total: int) -> None:
    with session_scope() as s:
        project = Project(name="p", slug="p", door="new", workspace_path="/tmp/p", stack="s", guardrails="g",
                          org_profile="default")
        s.add(project)
        s.flush()
        for i in range(total):
            run = Run(project_id=project.id, status="passed", harness="simulated")
            s.add(run)
            s.flush()
            s.add(Node(run_id=run.id, key="b1", title="build", wave=1, lane="api", role="dev", handler="agent",
                       params={"playbook": "build"}, status="passed"))
            s.add(Node(run_id=run.id, key="g.sec", title="gate", wave=2, lane="governance", role="gate",
                       handler="gate", check=check, status="passed",
                       params={"fix_targets": ["b1"], "loops_used": 1 if i < failing else 0}))


def test_freshness_flags_overdue_packs_and_standards():
    now = evolution.freshness(date(2026, 11, 30))
    assert not any(p["overdue"] for p in now["packs"] if p["id"] == "default-secure")
    later = evolution.freshness(date(2027, 6, 1))
    assert all(p["overdue"] for p in later["packs"])
    assert later["standards"]["overdue"]
    kinds = {p["kind"] for p in evolution._freshness_proposals(date(2027, 6, 1))}
    assert kinds == {"stale_pack", "stale_standards"}


def test_lessons_promote_or_absorb():
    _lesson("L-001", occurrences=4)
    _lesson("L-002", recurrences=1)
    _lesson("L-003", applied=12)
    _lesson("L-004")  # not enough evidence
    _lesson("L-005", occurrences=9, status="proposed")  # humans have not accepted it yet
    found = {p["signature"]: p for p in evolution.evidence()}
    assert set(found) == {"promote_lesson:L-001", "promote_lesson:L-002", "absorb_lesson:L-003"}
    assert "happened again" in found["promote_lesson:L-002"]["rationale"]
    assert found["promote_lesson:L-001"]["targets"] == ["packs/playbooks/build"]


def test_hot_gate_points_at_the_playbook_that_feeds_it():
    _runs_with_gate("security_scan", failing=4, total=6)
    _runs_with_gate("test_suite", failing=1, total=6)
    found = [p for p in evolution.evidence() if p["kind"] == "hot_gate"]
    assert len(found) == 1 and "security_scan" in found[0]["title"]
    assert found[0]["evidence"]["playbooks"] == {"build": 4}


def test_change_request_churn():
    for name in ("a", "b"):
        governance.append(f"/tmp/{name}", "baseline", "Requirements v1", status="approved")
        for _ in range(3):
            governance.append(f"/tmp/{name}", "change_request", "Change", status="proposed")
    found = [p for p in evolution.evidence() if p["kind"] == "cr_churn"]
    assert found and found[0]["evidence"]["average"] == 3.0


def test_scan_dedupes_and_rejected_reopens_only_on_stronger_evidence():
    _lesson("L-010", occurrences=3)
    first = evolution.scan(today=date(2026, 11, 30))
    assert first["created"] == 1
    assert evolution.scan(today=date(2026, 11, 30))["created"] == 0  # same signature: updated, not duplicated
    proposal = evolution.proposals()[0]
    evolution.decide(proposal["id"], "default", "rejected", "arch@acme.com", "Too specific")
    with session_scope() as s:
        lesson = s.query(Lesson).filter_by(ref="L-010").one()
        lesson.occurrences = 4
    evolution.scan(today=date(2026, 11, 30))
    assert evolution.proposals()[0]["status"] == "rejected"
    with session_scope() as s:
        s.query(Lesson).filter_by(ref="L-010").one().occurrences = 6
    assert evolution.scan(today=date(2026, 11, 30))["reopened"] == 1
    assert evolution.proposals()[0]["status"] == "open"


def test_api_health_decide_and_changelog():
    _lesson("L-020", recurrences=2)
    with TestClient(app) as client:
        assert client.post("/evolution/scan").status_code == 200
        health = client.get("/evolution").json()
        assert health["freshness"]["packs"] and health["proposals"]
        pid = next(p["id"] for p in health["proposals"] if p["kind"] == "promote_lesson")
        res = client.post(f"/evolution/proposals/{pid}", json={"status": "accepted", "note": "Add to build rules"})
        assert res.status_code == 200 and res.json()["status"] == "accepted"
        md = client.get("/evolution/changes.md").text
        assert "L-020" in md and "benchmarks/run.py --compare" in md
        assert client.post("/evolution/proposals/9999", json={"status": "accepted"}).status_code == 404


def test_tool_pins_and_weekly_report():
    pins = evolution.pinned_versions('FROM x\nARG TRIVY_VERSION=0.57.1\nARG GITLEAKS_VERSION="8.21.2"\n')
    assert pins == {"TRIVY_VERSION": "0.57.1", "GITLEAKS_VERSION": "8.21.2"}
    tools = [{"id": "trivy", "arg": "TRIVY_VERSION", "repo": "aquasecurity/trivy"},
             {"id": "gitleaks", "arg": "GITLEAKS_VERSION", "repo": "gitleaks/gitleaks"}]
    updates = evolution.tool_updates(tools, pins, {"aquasecurity/trivy": "v0.60.0", "gitleaks/gitleaks": "v8.21.2"})
    assert [u["id"] for u in updates] == ["trivy"] and updates[0]["latest"] == "0.60.0"
    assert evolution._version_tuple("v0.100.0") > evolution._version_tuple("0.99.9")
    report = evolution.health_report(date(2026, 11, 30), updates, unchecked=["grafana/k6"])
    assert "ARG TRIVY_VERSION=0.60.0" in report and "grafana/k6" in report
    assert "Every pinned tool" not in report
    assert evolution.needs_attention(date(2026, 11, 30), updates)
    assert not evolution.needs_attention(date(2026, 11, 30), [], [])


def test_known_bad_releases_are_never_proposed_and_a_bad_pin_is_urgent():
    tools = [{"id": "trivy", "arg": "TRIVY_VERSION", "repo": "aquasecurity/trivy", "known_bad": ["0.69.4"]}]
    assert evolution.tool_updates(tools, {"TRIVY_VERSION": "0.69.3"}, {"aquasecurity/trivy": "v0.69.4"}) == []
    urgent = evolution.tool_updates(tools, {"TRIVY_VERSION": "0.69.4"}, {"aquasecurity/trivy": "v0.70.0"})
    assert urgent[0]["warning"] and "URGENT" in evolution.health_report(date(2026, 11, 30), urgent)

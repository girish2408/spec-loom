"""Scheduler, story breakdown, evidence gates, wait nodes (docs/specs/architecture.md, governance.md)."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from specloom import governance, stories, waits
from specloom.runner import integrity, scheduler
from specloom.runner.engine import globs_overlap


@dataclass
class N:
    key: str
    wave: int = 1
    handler: str = "agent"
    status: str = "pending"
    depends_on: list = field(default_factory=list)
    owns: list = field(default_factory=list)
    params: dict = field(default_factory=dict)


def test_locks_wait_nodes_and_critical_path_order():
    nodes = [
        N("short", params={"estimate_h": 1}),
        N("long", params={"estimate_h": 1}),
        N("after_long", depends_on=["long"], params={"estimate_h": 5}),
        N("approve", handler="approval"),
        N("migrate_a", params={"locks": ["db"]}),
        N("migrate_b", params={"locks": ["db"]}),
    ]
    pick = scheduler.pick(nodes, set(), {}, max_parallel=3, overlap=globs_overlap)
    assert pick.start[0] == "long"  # longest remaining chain first
    assert pick.wait == ["approve"]  # waiting does not take a slot
    assert not ({"migrate_a", "migrate_b"} <= set(pick.start))  # one lock holder at a time
    assert len(pick.start) == 3


def test_overlapping_write_paths_are_held():
    nodes = [N("a", owns=["services/api/**"]), N("b", owns=["services/api/models/**"]), N("c", owns=["apps/web/**"])]
    pick = scheduler.pick(nodes, set(), {}, max_parallel=4, overlap=globs_overlap)
    assert pick.start == ["a", "c"] and "same files" in pick.held["b"]


def test_complete_edges_run_after_failure_and_normal_edges_do_not():
    status = {"gate": "failed"}
    retro = N("retro", depends_on=["gate"], params={"complete_deps": ["gate"]})
    release = N("release", depends_on=["gate"])
    assert scheduler.deps_met(retro, status) and not scheduler.blocked_by_failure(retro, status)
    assert not scheduler.deps_met(release, status) and scheduler.blocked_by_failure(release, status)
    assert scheduler.unmet(release, {"gate": "running"}) == ["gate"]


def test_plan_view_critical_path_and_slack():
    nodes = [N("a", params={"estimate_h": 2}), N("b", params={"estimate_h": 1}),
             N("c", depends_on=["a", "b"], params={"estimate_h": 3})]
    view = scheduler.plan(nodes)
    assert view["critical_path"] == ["a", "c"] and view["remaining_hours"] == 5
    slack = {t["key"]: t["slack_h"] for t in view["tasks"]}
    assert slack == {"a": 0.0, "b": 1.0, "c": 0.0}


PRD = """# Shop
## Features
### F01: Catalogue
Browse products.
### F02: Checkout
Pay for the basket.
## User stories
### US-01 (F01) As a shopper I can browse products
Acceptance criteria:
- Given products exist, when I open the shop, then I see them.
### US-02 (F02) As a shopper I can pay
Acceptance criteria:
- Given a basket, when I pay, then I get a receipt.
- Given a declined card, when I pay, then nothing is charged.
## Story map
| Story | Feature | Depends on | Data model |
|---|---|---|---|
| US-01 | F01 | — | Product |
| US-02 | F02 | US-01 | Order(id, total) |
## Data
| Object | Key fields | Owner |
|---|---|---|
| Order | id, total | backend |
"""


def test_story_breakdown_edges_and_verbatim_criteria():
    prd = stories.parse(PRD)
    assert [s.id for s in prd.stories] == ["US-01", "US-02"]
    assert prd.stories[1].depends == ["US-01"]
    template = {"lane": "backend", "key": "t12.backend.f01", "depends_on": ["g.freeze"], "params": {"playbook": "build"},
                "instructions": "BASE", "owns": ["services/api/**"]}
    web = {**template, "lane": "web", "key": "t13.web.f01", "owns": ["apps/web/**"]}
    new, mapping = stories.expansion(prd, [template, web], ["backend", "web"])
    by = {n["key"]: n for n in new}
    assert by["t12.backend.us-02"]["depends_on"] == ["g.freeze", "t12.backend.us-01"]
    assert "t12.backend.us-02" in by["t13.web.us-02"]["depends_on"]  # backend -> frontend per story
    assert "Given a declined card, when I pay, then nothing is charged." in by["t12.backend.us-02"]["instructions"]
    assert "| Order | id, total | backend |" in by["t12.backend.us-02"]["instructions"]  # context pack
    assert stories.rewrite_refs(["t12.backend.f01", "g.x"], mapping) == ["t12.backend.us-01", "t12.backend.us-02", "g.x"]


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                          env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                               "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin"}).stdout.strip()


def test_test_integrity_catches_deleted_and_skipped_tests(tmp_path: Path):
    repo = tmp_path / "p"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_pay.py").write_text("def test_pay():\n    assert pay()\n")
    (repo / "tests" / "test_refund.py").write_text("def test_refund():\n    assert refund()\n")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    assert integrity.test_integrity(repo, base) == (True, [])
    (repo / "tests" / "test_refund.py").unlink()
    (repo / "tests" / "test_pay.py").write_text("import pytest\n@pytest.mark.skip\ndef test_pay():\n    assert pay()\n")
    _git(repo, "commit", "-qam", "make it green")
    ok, problems = integrity.test_integrity(repo, base)
    assert not ok and any("deleted: tests/test_refund.py" in p for p in problems)
    assert any("skip" in p for p in problems)
    assert integrity.test_integrity(repo, base, allowed=["tests/test_refund.py"])[1] == [problems[1]]


def test_anti_regression_checklist_and_delta_spec(tmp_path: Path):
    (tmp_path / "docs" / "governance").mkdir(parents=True)
    (tmp_path / integrity.REGRESSION_FILE).write_text(
        "checks:\n  - id: AR-001\n    why: double charge on retry\n    run: pytest tests/regression/test_retry.py\n"
        "  - id: AR-002\n    run: true\n")
    checks, errors = integrity.load_checklist(tmp_path)
    assert [c["id"] for c in checks] == ["AR-001"] and errors == ["entry 2 needs id, why and run"]
    (tmp_path / "docs" / "spec" / "changes").mkdir(parents=True)
    (tmp_path / "docs" / "spec" / "prd.md").write_text(PRD)
    delta = tmp_path / "docs" / "spec" / "changes" / "CR-001.md"
    delta.write_text("## ADDED\nNone.\n## MODIFIED\nUS-02 and US-09 change.\n")
    problems = integrity.delta_spec(tmp_path, "docs/spec/changes/CR-001.md")
    assert any("## REMOVED" in p for p in problems) and any("US-09" in p for p in problems)


def test_ledger_lint_detects_tampering(isolated_env, tmp_path: Path):
    product = tmp_path / "prod"
    product.mkdir()
    governance.append(product, "baseline", "Requirements v1.0", status="approved")
    governance.append(product, "change_request", "Add refunds", status="proposed", detail={"summary": "refunds"})
    assert integrity.ledger_lint(product) == []
    from specloom.db import session_scope
    from specloom.models import LedgerEntry

    with session_scope() as s:
        row = s.query(LedgerEntry).filter_by(kind="change_request").one()
        row.title = "Add refunds and payouts"  # someone edits history
    assert any("hash chain" in p for p in integrity.ledger_lint(product))


def test_external_dependency_needs_proof_and_manual_is_unproven(isolated_env, tmp_path: Path):
    params = {"wait": "external", "ask_id": "EXT-001", "owner": "network team",
              "asks": [{"id": "dns", "ask": "DNS record for api.acme.com", "check": {"kind": "file",
                                                                                   "target": "infra/dns.done"}},
                       {"id": "fw", "ask": "Open port 443 from the CDN", "check": {"kind": "manual"}}]}
    waits.write_request(tmp_path, params, "Production network")
    assert (tmp_path / "docs/external/EXT-001.md").read_text().count("Proven by") == 2
    status = waits.evaluate(tmp_path, params)
    assert status["open"] == ["dns", "fw"]
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra/dns.done").write_text("ok")
    params["confirmed"] = {"fw": "ops@acme.com"}
    status = waits.evaluate(tmp_path, params)
    assert status["proven"] == ["dns"] and status["unproven"] == ["fw"] and not status["open"]
    log = (tmp_path / "docs/external/exchange-log.md").read_text()
    assert "requested 2 item(s) from network team" in log


def test_node_actions_refuse_unmet_dependencies_and_force_is_a_deviation(isolated_env):
    from fastapi.testclient import TestClient

    from specloom.main import app

    from .test_e2e import NEW

    with TestClient(app) as client:
        run_id = client.post("/projects", json={**NEW, "autonomy": "L2"}).json()["run_id"]
        plan = client.get(f"/runs/{run_id}/plan").json()
        assert plan["critical_path"] and plan["waves"]
        refused = client.post(f"/runs/{run_id}/nodes/t16.e2e/actions", json={"action": "start"})
        assert refused.status_code == 409 and refused.json()["detail"]["unmet"]
        no_reason = client.post(f"/runs/{run_id}/nodes/t16.e2e/actions", json={"action": "start", "force": True})
        assert no_reason.status_code == 409
        forced = client.post(f"/runs/{run_id}/nodes/t16.e2e/actions",
                             json={"action": "skip", "force": True, "reason": "tested by the vendor suite"})
        assert forced.status_code == 200 and forced.json()["deviation"]
        project = client.get(f"/runs/{run_id}").json()["project"]
        ledger = governance.entries(project["workspace_path"])
        assert any(e["kind"] == "deviation" and e["detail"]["reason"] == "tested by the vendor suite" for e in ledger)


def test_evidence_fingerprints_and_drift(tmp_path: Path):
    from specloom import evidence

    (tmp_path / "docs/spec").mkdir(parents=True)
    (tmp_path / "docs/spec/prd.md").write_text("v1")
    (tmp_path / "docs/spec/architecture.md").write_text("arch")
    proof = evidence.record(tmp_path, ["docs/spec/architecture.md"], ["docs/spec/prd.md", "the source app"], "abc")
    assert set(proof["inputs"]) == {"docs/spec/prd.md"} and set(proof["outputs"]) == {"docs/spec/architecture.md"}
    assert evidence.drift(tmp_path, proof["inputs"]) == []
    (tmp_path / "docs/spec/prd.md").write_text("v2 — a CR changed it")
    assert evidence.drift(tmp_path, proof["inputs"]) == ["docs/spec/prd.md"]
    assert set(evidence.fingerprints(tmp_path, ["docs/spec/**"])) == {"docs/spec/prd.md", "docs/spec/architecture.md"}

"""Trust in output (stamps, upgrade, replay, rerun, quality, model pins) and delivery leaders (portfolio + DORA,
board, estimates, portal edits with targeted re-runs, sign-off pack, per-client profiles, locales)."""

from __future__ import annotations

import io
import os
from pathlib import Path

from fastapi.testclient import TestClient

from specloom import delivery, governance, packs, trust
from specloom.harness.base import _locale_rules
from specloom.main import app

from .test_e2e import NEW, _wait, _wait_pending


def _finish(client: TestClient, run_id: int) -> dict:
    assert client.post(f"/runs/{run_id}/actions", json={"action": "start"}).status_code == 200
    for _ in range(2):
        detail = _wait_pending(client, run_id)
        pending = [a for a in detail["approvals"] if a["status"] == "pending"]
        client.post(f"/approvals/{pending[0]['id']}", json={"decision": "approved", "comment": "ok"})
    return _wait(client, run_id, {"passed", "failed"})


def test_estimate_creates_nothing_and_sizes_the_bid(isolated_env):
    with TestClient(app) as client:
        r = client.post("/estimate", json={k: v for k, v in NEW.items() if k != "harness"})
        assert r.status_code == 200, r.text
        est = r.json()
        assert est["tasks"] > 10 and est["agent_tasks"] > 5 and est["approvals"] >= 2
        low, high = est["ai_cost_range_usd"]
        assert low < est["ai_cost_usd"] < high
        assert est["calendar_days"] > 0 and est["phases"] and est["assumptions"]
        assert client.get("/projects").json() == [] or all(p["name"] != NEW["name"] for p in client.get("/projects").json())
        assert client.post("/estimate", json={"door": "new"}).status_code == 422


def test_full_run_stamps_replays_reruns_and_signs_off(isolated_env):
    with TestClient(app) as client:
        created = client.post("/projects", json=NEW).json()
        run_id, product = created["run_id"], created["workspace_path"]
        detail = _finish(client, run_id)
        assert detail["run"]["status"] == "passed"

        # framework stamp + replay
        stamp = (Path(product) / trust.STAMP)
        assert stamp.is_file()
        replay = client.get(f"/runs/{run_id}/replay").json()
        assert replay["framework_version"] and "+" in replay["framework_version"]
        kinds = {e["kind"] for e in replay["timeline"]}
        assert {"task.start", "task.passed", "approval.asked", "approval.approved"} <= kinds

        up = client.get("/products/upgrade", params={"product": product}).json()
        assert up["changes"] == [] and up["advice"] == "Up to date."

        q = client.get("/quality", params={"product": product}).json()
        assert {"defect_escape_rate", "human_rework_rate", "code_quality_score"} <= set(q)

        # sign-off pack is a real Word document with the scope table
        r = client.get(f"/runs/{run_id}/signoff.docx")
        assert r.status_code == 200 and r.content[:2] == b"PK"
        from docx import Document

        doc = Document(io.BytesIO(r.content))
        headings = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
        assert "1. Scope delivered" in headings and "3. Best-practice conformance" in headings and "7. Sign-off" in headings
        assert any("US-01" in c.text for t in doc.tables for row in t.rows for c in row.cells)

        # baseline files can't be edited in place; other spec files can, and only dependents re-open
        bad = client.post(f"/runs/{run_id}/artifact", json={"path": "../etc/passwd", "content": "x"})
        assert bad.status_code == 409
        base = governance.read_baseline(Path(product)) or {}
        frozen = next(iter(base.get("files") or {}), None)
        if frozen:
            assert client.post(f"/runs/{run_id}/artifact", json={"path": frozen, "content": "x"}).status_code == 409
        ok = client.post(f"/runs/{run_id}/artifact", json={"path": "docs/spec/notes/extra.md", "content": "# Notes\n"})
        assert ok.status_code == 200, ok.text
        assert (Path(product) / "docs/spec/notes/extra.md").read_text() == "# Notes\n"

        # targeted re-run: a task and everything downstream goes back to pending, nothing upstream does
        nodes = {n["key"]: n for n in client.get(f"/runs/{run_id}").json()["nodes"]}
        pick = next(k for k, n in nodes.items() if any(k in m["depends_on"] for m in nodes.values())
                    and n["depends_on"])
        reopened = delivery.reopen_downstream(run_id, [pick])
        assert pick in reopened and any(pick in nodes[k]["depends_on"] for k in reopened if k != pick)
        upstream = nodes[pick]["depends_on"][0]
        assert upstream not in reopened
        after = {n["key"]: n for n in client.get(f"/runs/{run_id}").json()["nodes"]}
        assert all(after[k]["status"] == "pending" for k in reopened)
        assert after[upstream]["status"] == "passed"
        assert client.get(f"/runs/{run_id}").json()["run"]["status"] == "paused"

        # rerun = a new project from the same request
        rr = client.post(f"/runs/{run_id}/rerun")
        assert rr.status_code == 201, rr.text
        assert rr.json()["run_id"] != run_id

        # portfolio and board
        port = client.get("/portfolio").json()
        assert port["total"]["products"] >= 1
        row = next(p for p in port["products"] if p["path"] == product)
        assert row["runs"] >= 1 and "deployments_per_week" in row["dora"]
        board = client.get("/delivery/board", params={"product": product}).json()
        assert "proposed" in board["columns"]


def test_dora_from_ledger(isolated_env, tmp_path):
    product = tmp_path / "p"
    product.mkdir()
    governance.append(product, "release", "v1.0.0", status="released", ref="REL-1")
    governance.append(product, "change_request", "Add export", status="proposed", ref="CR-001")
    governance.append(product, "change_request", "Add export", status="delivered", ref="CR-001")
    governance.append(product, "ops", "Pager: API down", status="open", ref="OPS-1")
    governance.append(product, "release", "v1.0.1", status="released", ref="REL-2")
    d = delivery.dora(str(product))
    assert d["releases"] == 2 and d["changes_delivered"] == 1
    assert d["deployments_per_week"] > 0
    assert d["change_failure_rate"] == 0.5
    assert d["lead_time_hours_median"] is not None and d["time_to_restore_hours_median"] is not None


def test_client_profile_extends_default_and_overlays_playbooks(isolated_env):
    os.environ["SPECLOOM_PACKS_DIR"] = str(Path(__file__).resolve().parents[3] / "packs")
    org = packs.get_org_profile("client-example")
    assert org["default_stack"] == "standard" and "extends" not in org
    assert org["approval_chain"]["release"]["role"] == "client-signoff"
    assert org["approval_chain"]["analyze"]["role"] == "architect"  # inherited
    from specloom import playbooks

    assert playbooks.library(org).playbooks["T19"].source == "overlay"


def test_locale_rules_add_rtl_for_arabic():
    assert "dir=\"rtl\"" not in _locale_rules(["en"])
    rules = _locale_rules(["en", "ar"])
    assert "dir=\"rtl\"" in rules and "logical properties" in rules and "Intl" in rules


def test_spec_edit_path_cannot_escape(tmp_path):
    import pytest

    (tmp_path / "docs" / "spec").mkdir(parents=True)
    (tmp_path / "outside").mkdir()
    (tmp_path / "docs" / "spec" / "link").symlink_to(tmp_path / "outside")
    assert delivery._spec_target(tmp_path, "docs/spec/a/b.md") == (tmp_path / "docs/spec/a/b.md").resolve()
    for bad in ("docs/spec/../x.md", "docs/spec//x", "docs/spec/link/x.md", "docs/spec/.hidden/../x", "/etc/passwd"):
        with pytest.raises(PermissionError):
            delivery._spec_target(tmp_path, bad)


def test_budget_can_be_raised_and_is_recorded(isolated_env):
    with TestClient(app) as client:
        created = client.post("/projects", json={**NEW, "budget_usd": 20}).json()
        run_id, product = created["run_id"], created["workspace_path"]
        from specloom.db import session_scope
        from specloom.models import Run

        with session_scope() as s:
            s.get(Run, run_id).spent_usd = 19.5
        assert client.post(f"/runs/{run_id}/budget", json={"budget_usd": 10}).status_code == 422
        r = client.post(f"/runs/{run_id}/budget", json={"budget_usd": 60, "reason": "UX and threat model need more"})
        assert r.status_code == 200 and r.json()["budget_usd"] == 60
        assert client.get(f"/runs/{run_id}").json()["run"]["budget_usd"] == 60
        entries = [e for e in governance.entries(product) if "budget" in e["title"]]
        assert entries and entries[-1]["detail"]["reason"] == "UX and threat model need more"

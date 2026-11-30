"""Playbooks: every task is driven by markdown a company can read and change (architecture.md §4.8)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from specloom import packs, playbooks
from specloom.graph import compile_graph
from specloom.graph.compiler import compile_ops
from specloom.intake import Intake
from specloom.main import app

REPO = Path(__file__).resolve().parents[3]

DOORS = [
    {"door": "new"},
    {"door": "change", "change_type": "feature", "target_product": "shop"},
    {"door": "change", "change_type": "bug", "target_product": "shop"},
    {"door": "adopt", "source_path": "shop"},
]


def _intake(**extra) -> Intake:
    base = {"door": "new", "name": "Shop Orders", "description": "Ordering on WhatsApp for neighbourhood shops",
            "platforms": ["web", "ios", "android"], "features": ["Place order", "Track order", "Admin"],
            "harness": "simulated", "deploy_target": "azure", "guidelines_text": "Only uaenorth. Tag owner.",
            "autonomy": "L1"}
    return Intake(**(base | extra))


def _compile(intake: Intake, org: dict | None = None):
    return compile_graph(intake, packs.get_stack("standard"), org or packs.get_org_profile("default"),
                         guardrails=packs.get_guardrails("default-secure"), cloud=packs.get_cloud("azure"))


@pytest.mark.parametrize("door", DOORS, ids=lambda d: f"{d['door']}-{d.get('change_type', '')}")
def test_every_agent_task_has_a_playbook_and_every_approval_a_guide(door):
    nodes = _compile(_intake(**door))
    agents = [n for n in nodes if n.handler == "agent"]
    assert agents
    for node in agents:
        assert node.params.get("playbook_source") == "default", node.key
        assert "## Playbook" in node.instructions and "## Definition of done" in node.instructions, node.key
        own = re.sub(r"\$\{\{.*?\}\}", "", node.instructions)  # GitHub Actions expressions in CI templates are fine
        assert "{{" not in own, node.key
        assert node.params["done_when"], node.key
    for node in nodes:
        if node.handler == "approval" and node.required:
            assert node.params.get("review_guide", {}).get("checklist"), node.key


def test_library_files_are_consistent():
    lib = playbooks.library()
    assert len(lib.playbooks) >= 30 and len(lib.templates) >= 20 and len(lib.roles) >= 15
    for doc in lib.playbooks.values():
        for target, name in (doc.meta.get("templates") or {}).items():
            assert name in lib.templates, f"{doc.file}: template {name} for {target} does not exist"
        role = playbooks.fill(str(doc.meta.get("role", "")), {"lane": "backend"})
        assert lib.role(role), f"{doc.file}: role {role} has no packs/roles file"
        for heads in (doc.meta.get("required_sections") or {}).values():
            assert all(h.startswith("## ") for h in heads), doc.file


def test_templates_and_required_headings_reach_the_prompt():
    nodes = {n.key: n for n in _compile(_intake())}
    brd = nodes["t02.brd"]
    assert "docs/spec/nfr.md" in brd.owns
    assert "## Template for `docs/spec/brd.md`" in brd.instructions
    assert "## KPIs" in brd.params["sections"]["docs/spec/brd.md"]
    assert "## Your role: Product Manager" in brd.instructions
    assert "docs/spec/runbook.md" in nodes["t19.converge"].owns
    assert "docs/spec/test-plan.md" in nodes["t16.e2e"].owns


def test_l0_signoff_checklist_includes_the_tasks_definition_of_done():
    nodes = {n.key: n for n in _compile(_intake(autonomy="L0"))}
    signoff = nodes["s.t05.architecture"]
    assert any("ADR" in item for item in signoff.params["review_guide"]["checklist"])


def test_ops_runs_use_playbooks():
    nodes = compile_ops("destroy", "staging", packs.get_cloud("azure"), "shop", packs.get_stack("standard"))
    agent = next(n for n in nodes if n.handler == "agent")
    assert agent.params["playbook"] == "OP-destroy" and "staging" in agent.instructions


@pytest.fixture
def packs_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "packs"
    shutil.copytree(REPO / "packs", target)
    monkeypatch.setenv("SPECLOOM_PACKS_DIR", str(target))
    from specloom.config import get_settings

    get_settings.cache_clear()
    yield target
    get_settings.cache_clear()


def test_org_overlay_replaces_a_playbook_by_id(packs_copy: Path):
    overlay = packs_copy / "overlays" / "acme" / "playbooks"
    overlay.mkdir(parents=True)
    (overlay / "my-architecture.md").write_text(
        "---\nid: T05\ntitle: ACME architecture\nrole: solution-architect\ndone_when: [Uses the ACME reference "
        "architecture v7]\n---\nFollow the ACME reference architecture v7 and its ADR register.\n", "utf-8")
    org = packs.get_org_profile("default") | {"playbooks": {"overlay": "overlays/acme"}}
    nodes = {n.key: n for n in _compile(_intake(), org)}
    arch = nodes["t05.architecture"]
    assert arch.params["playbook_source"] == "overlay"
    assert "ACME reference architecture v7" in arch.instructions
    assert nodes["t06.threat"].params["playbook_source"] == "default"


def test_overlay_outside_packs_is_refused(packs_copy: Path):
    with pytest.raises(playbooks.PlaybookError):
        playbooks.library({"playbooks": {"overlay": "../../etc"}})


def test_playbooks_endpoint_lists_the_library(isolated_env):
    with TestClient(app) as client:
        data = client.get("/playbooks").json()
    assert {"playbooks", "templates", "roles", "review_guides"} <= set(data)
    ids = {p["id"] for p in data["playbooks"]}
    assert {"T01", "T05", "T19", "build", "CR-delta", "AD-gap-plan", "OP-rollback"} <= ids


def test_every_playbook_has_exit_verification():
    from specloom import playbooks

    lib = playbooks.library()
    missing = [pid for pid, doc in lib.playbooks.items() if not doc.meta.get("exit_verification")]
    assert not missing, f"playbooks without exit_verification: {missing}"

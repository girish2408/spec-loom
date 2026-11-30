from __future__ import annotations

import pytest

from specloom import packs
from specloom.graph import compile_graph, to_dot
from specloom.graph.compiler import NodeSpec, validate
from specloom.intake import Intake
from specloom.runner import globs_overlap


def _intake(**kw) -> Intake:
    base = dict(door="new", name="ClinicQ", description="Clinic booking app with WhatsApp reminders for patients",
                platforms=["web", "ios", "android"], features=["Book slot", "Cancel slot", "Reminders", "Admin"])
    base.update(kw)
    return Intake(**base)


def _compile(intake: Intake):
    return compile_graph(intake, packs.get_stack(intake.stack), packs.get_org_profile("default"))


def test_new_door_has_waves_lanes_and_parallel_build():
    nodes = _compile(_intake())
    keys = {n.key for n in nodes}
    assert {"t01.clarify", "t03.stories", "g.analyze", "a.analyze", "g.freeze", "t15.review.security", "g.review",
            "g.trace", "g.tests", "a.release", "t17.deploy.local", "t18.perf", "g.done"} <= keys
    builds = [n for n in nodes if n.key.startswith(("t12", "t13", "t14"))]
    # 4 features -> 2 chunks of <=3, across backend, web, mobile lanes
    assert {n.lane for n in builds} == {"backend", "web", "mobile"}
    assert len(builds) == 6
    # different lanes own disjoint paths, so they can run in parallel
    by_lane = {n.lane: n.owns for n in builds}
    assert not globs_overlap(by_lane["backend"], by_lane["web"])
    assert not globs_overlap(by_lane["web"], by_lane["mobile"])


def test_autonomy_controls_approvals():
    l2 = {n.key: n for n in _compile(_intake(autonomy="L2"))}
    assert l2["a.analyze"].required and l2["a.release"].required
    l3 = {n.key: n for n in _compile(_intake(autonomy="L3"))}
    assert not l3["a.analyze"].required
    l1 = {n.key for n in _compile(_intake(autonomy="L1"))}
    assert {"a.contracts", "a.build"} <= l1


def test_change_bug_auto_merges_without_human():
    intake = _intake(door="change", target_product="clinicq", change_type="bug",
                     description="Android users do not receive WhatsApp confirmation", affected_lanes=["backend"])
    nodes = {n.key: n for n in _compile(intake)}
    assert "w0.reproduce" in nodes
    assert "a.merge" not in nodes
    assert nodes["g.merge"].depends_on == ["g.tests", "g.security", "g.test_integrity", "g.regression", "g.eol",
                                          "g.practices"]
    assert nodes["g.practices"].params["fix_targets"] and nodes["g.eol"].check == "eol"


def test_change_feature_requires_approval():
    intake = _intake(door="change", target_product="clinicq", change_type="feature",
                     description="Add Arabic language support")
    nodes = {n.key: n for n in _compile(intake)}
    assert nodes["a.merge"].required


def test_adopt_door_has_characterization_and_certify():
    intake = _intake(door="adopt", source_path="legacy-app", description="")
    keys = {n.key for n in _compile(intake)}
    assert {"w1.characterize", "w1.gap", "a.gap", "g.certify", "w6.evidence"} <= keys


def test_validate_rejects_cycles_and_unknown_deps():
    with pytest.raises(ValueError, match="cycle"):
        validate([NodeSpec("a", "A", 0, "x", "r", "agent", ["b"]), NodeSpec("b", "B", 0, "x", "r", "agent", ["a"])])
    with pytest.raises(ValueError, match="unknown"):
        validate([NodeSpec("a", "A", 0, "x", "r", "agent", ["zzz"])])


def test_dot_export():
    nodes = _compile(_intake())
    dot = to_dot(nodes, "ClinicQ", 300)
    assert dot.startswith("digraph specloom {")
    assert '"t03.stories" -> "g.analyze";' in dot


def test_new_door_is_a_19_task_spine():
    nodes = _compile(_intake())
    numbers = {n.params.get("task_no") or n.title.split(" · ")[0] for n in nodes if n.handler == "agent"}
    assert numbers == {f"T{i:02d}" for i in range(1, 20)}
    # every agent task carries its own acceptance contract
    assert all(n.owns for n in nodes if n.handler == "agent")


def test_intake_validation_messages():
    with pytest.raises(ValueError, match="20 characters"):
        Intake(door="new", name="X1", description="too short")
    with pytest.raises(ValueError, match="a bug, a feature or a move to cloud"):
        Intake(door="change", name="X1", description="something is broken here", target_product="p")
    with pytest.raises(ValueError, match="folder or a Git URL"):
        Intake(door="adopt", name="X1")

"""Graph compiler: intake + packs -> task graph of waves, lanes and gates.

See docs/specs/architecture.md §3 for the per-door graph shapes.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ..intake import Intake

SPEC = "docs/spec"
FEATURES_PER_NODE = 3
FIX_LOOPS = 3  # converge loop: how often a failed gate may send work back (architecture.md §4.6)


@dataclass
class NodeSpec:
    key: str
    title: str
    wave: int
    lane: str
    role: str
    handler: str  # agent | gate | approval
    depends_on: list[str] = field(default_factory=list)
    owns: list[str] = field(default_factory=list)
    instructions: str = ""
    tier: str = "standard"
    check: str | None = None
    approver: str | None = None
    required: bool = True
    params: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------- helpers


def build_lanes(intake: Intake, stack: dict[str, Any]) -> list[str]:
    """Map selected platforms to the stack's build lanes. A backend lane is always present."""
    available = set(stack.get("lanes", {}))
    lanes: list[str] = ["backend"]
    if "web" in intake.platforms or "desktop" in intake.platforms:
        lanes.append("web")
    mobile = [p for p in ("ios", "android") if p in intake.platforms]
    if mobile:
        if "mobile" in available:
            lanes.append("mobile")
        else:
            lanes.extend(p for p in mobile if p in available)
    return [lane for lane in lanes if lane in available or lane == "backend"]


def lane_owns(stack: dict[str, Any], lane: str) -> list[str]:
    return list(stack.get("lanes", {}).get(lane, {}).get("owns", [f"{lane}/**"]))


def _chunks(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)] or [[]]


def _approval_required(org: dict[str, Any], gate: str, autonomy: str) -> bool:
    if autonomy == "L3":
        return False
    rule = org.get("approval_chain", {}).get(gate, {})
    if rule.get("role") in (None, "none"):
        return False
    return autonomy in rule.get("required_at", ["L1", "L2"])


def _approver(org: dict[str, Any], gate: str, fallback: str) -> str:
    return org.get("approval_chain", {}).get(gate, {}).get("role", fallback)


def _approval(key: str, title: str, wave: int, deps: list[str], org: dict, gate: str, autonomy: str) -> NodeSpec:
    return NodeSpec(
        key=key,
        title=title,
        wave=wave,
        lane="governance",
        role="approver",
        handler="approval",
        depends_on=deps,
        approver=_approver(org, gate, "architect"),
        required=_approval_required(org, gate, autonomy),
    )


def _gate(key: str, title: str, wave: int, deps: list[str], check: str, **params: Any) -> NodeSpec:
    return NodeSpec(
        key=key, title=title, wave=wave, lane="governance", role="gate", handler="gate",
        depends_on=deps, check=check, params=params,
    )


def _build_nodes(
    lanes: list[str], intake: Intake, stack: dict, deps: list[str], wave: int, verb: str, prefix: str
) -> list[NodeSpec]:
    nodes: list[NodeSpec] = []
    groups = _chunks(intake.features, FEATURES_PER_NODE)
    for lane in lanes:
        for idx, group in enumerate(groups, start=1):
            scope = ", ".join(group) if group else "all features in the PRD"
            nodes.append(
                NodeSpec(
                    key=f"{prefix}.{lane}.f{idx:02d}",
                    title=f"{verb} {lane}: {scope}"[:230],
                    wave=wave,
                    lane=lane,
                    role=f"{lane}-engineer",
                    handler="agent",
                    depends_on=list(deps),
                    owns=lane_owns(stack, lane),
                    params={"features": group, "lane": lane},
                    instructions=(
                        f"{verb} the {lane} lane for: {scope}. Code strictly against the frozen contracts in "
                        f"{SPEC}/contracts/. Include unit tests and contract tests. Follow the stack pack layout."
                    ),
                )
            )
    return nodes


def _l1_checkpoint(nodes: list[NodeSpec], key: str, title: str, wave: int, deps: list[str], autonomy: str) -> str | None:
    """At L1 a human approves every wave; insert a checkpoint and return its key."""
    if autonomy != "L1":
        return None
    nodes.append(
        NodeSpec(key=key, title=title, wave=wave, lane="governance", role="approver", handler="approval",
                 depends_on=deps, approver="product-owner", required=True)
    )
    return key


# ---------------------------------------------------------------------------- doors


def _graph_new(intake: Intake, stack: dict, org: dict) -> list[NodeSpec]:
    a = intake.autonomy
    lanes = build_lanes(intake, stack)
    has_ui = any(lane in lanes for lane in ("web", "mobile", "ios", "android"))
    n: list[NodeSpec] = []

    n.append(NodeSpec("w0.clarify", "Clarify intake and log assumptions", 0, "product", "analyst", "agent",
                      owns=[f"{SPEC}/intake.md", f"{SPEC}/assumptions.md"], tier="cheap",
                      instructions="Turn the intake into intake.md (goals, users, scope, out-of-scope) and list every "
                                   "assumption with its reason in assumptions.md."))
    w1 = [
        NodeSpec("w1.prd", "Product requirements + user stories", 1, "product", "pm", "agent", ["w0.clarify"],
                 [f"{SPEC}/prd.md"], "Write prd.md: features (numbered F01..), user stories with acceptance criteria."),
        NodeSpec("w1.architecture", "Solution architecture + ADRs", 1, "architecture", "architect", "agent",
                 ["w0.clarify"], [f"{SPEC}/architecture.md", f"{SPEC}/adr/**"],
                 "Write architecture.md (components, data flow, deployment) and ADRs for key decisions.",
                 tier="frontier"),
        NodeSpec("w1.threat", "Threat model (STRIDE)", 1, "security", "security", "agent", ["w0.clarify"],
                 [f"{SPEC}/threat-model.md"], "Write a STRIDE threat model with mitigations mapped to the guardrails.",
                 tier="frontier"),
        NodeSpec("w1.infra", "Infrastructure plan vs guardrails", 1, "infra", "cloud-architect", "agent",
                 ["w0.clarify"], [f"{SPEC}/infra-plan.md"],
                 "Write infra-plan.md: resources, environments, cost estimate; only services allowed by the pack."),
    ]
    if has_ui:
        w1.append(NodeSpec("w1.ux", "UX flows and screen list", 1, "design", "ux", "agent", ["w0.clarify"],
                           [f"{SPEC}/ux.md"], "Write ux.md: user flows, screen inventory, accessibility notes."))
    n.extend(w1)
    w1_keys = [x.key for x in w1]
    n.append(_gate("g.analyze", "Spec consistency check", 1, w1_keys, "spec_consistency",
                   required_files=[f"{SPEC}/prd.md", f"{SPEC}/architecture.md", f"{SPEC}/threat-model.md"],
                   fix_targets=w1_keys, max_loops=FIX_LOOPS))
    n.append(_approval("a.analyze", "Approve the specification", 1, ["g.analyze"], org, "analyze", a))

    contracts = [
        NodeSpec("w2.api", "API contract (OpenAPI 3.1)", 2, "architecture", "architect", "agent", ["a.analyze"],
                 [f"{SPEC}/contracts/openapi.yaml"], "Write the complete OpenAPI 3.1 contract for every story."),
        NodeSpec("w2.data", "Data schema + migrations plan", 2, "backend", "data-engineer", "agent", ["a.analyze"],
                 [f"{SPEC}/contracts/schema.sql"], "Write the relational schema with keys, indexes and constraints."),
        NodeSpec("w2.iac", "Infrastructure skeleton", 2, "infra", "devops", "agent", ["a.analyze"],
                 lane_owns(stack, "infra"), "Create the local docker-compose and CI skeleton for the product."),
    ]
    if has_ui:
        contracts.append(NodeSpec("w2.tokens", "Design tokens + component list", 2, "design", "ux", "agent",
                                  ["a.analyze"], [f"{SPEC}/contracts/design-tokens.json"],
                                  "Write design tokens (colour, type, spacing, radius) and the component list."))
    n.extend(contracts)
    n.append(_gate("g.freeze", "Contract freeze v1.0", 2, [c.key for c in contracts], "contract_freeze",
                   required_files=[f"{SPEC}/contracts/openapi.yaml", f"{SPEC}/contracts/schema.sql"]))
    build_dep = _l1_checkpoint(n, "a.contracts", "Approve frozen contracts", 2, ["g.freeze"], a) or "g.freeze"

    builds = _build_nodes(lanes, intake, stack, [build_dep], 3, "Build", "w3")
    builds.append(NodeSpec("w3.docs", "Product README and runbook", 3, "docs", "tech-writer", "agent", [build_dep],
                           lane_owns(stack, "docs"), "Write README.md (setup, run, test) and docs/runbook.md.",
                           tier="cheap"))
    n.extend(builds)
    build_keys = [b.key for b in builds]
    after_build = _l1_checkpoint(n, "a.build", "Approve build output", 3, build_keys, a)
    w4_deps = [after_build] if after_build else build_keys

    n.append(NodeSpec("w4.e2e", "End-to-end tests per user story", 4, "qa", "qa", "agent", w4_deps,
                      ["tests/e2e/**"], "Write one end-to-end test per user story against the running stack."))
    code_keys = [b.key for b in builds if b.lane != "docs"]
    n.append(_gate("g.tests", "Full test suite", 4, ["w4.e2e"], "test_suite", lanes=lanes,
                   fix_targets=[*code_keys, "w4.e2e"], max_loops=FIX_LOOPS))
    n.append(_gate("g.security", "Security + policy scan", 4, w4_deps, "security_scan",
                   fix_targets=code_keys, max_loops=FIX_LOOPS))
    n.append(_approval("a.release", "Approve release", 4, ["g.tests", "g.security"], org, "release", a))
    n.append(NodeSpec("w5.deploy", "Local deployment (docker compose)", 5, "infra", "devops", "agent",
                      ["a.release"], lane_owns(stack, "infra"),
                      "Make `docker compose up` start the full product locally; document ports in README."))
    n.append(_gate("g.smoke", "Smoke test", 5, ["w5.deploy"], "smoke", fix_targets=["w5.deploy"], max_loops=FIX_LOOPS))
    n.append(NodeSpec("w6.converge", "Spec-vs-code traceability", 6, "architecture", "architect", "agent",
                      ["g.smoke"], [f"{SPEC}/traceability.md"],
                      "Map every story to code, tests and contract operations; list any gaps.", tier="cheap"))
    n.append(_gate("g.done", "Finalize version 1.0.0", 6, ["w6.converge"], "finalize", version="1.0.0"))
    return n


def _graph_change(intake: Intake, stack: dict, org: dict, change_id: str) -> list[NodeSpec]:
    a = intake.autonomy
    lanes = intake.affected_lanes or build_lanes(intake, stack)
    is_bug = intake.change_type == "bug"
    n: list[NodeSpec] = []
    first = "w0.reproduce" if is_bug else "w0.clarify"
    if is_bug:
        n.append(NodeSpec("w0.reproduce", "Reproduce with a failing test", 0, "qa", "qa", "agent", [],
                          ["tests/regression/**"], "Write a regression test that fails because of this bug."))
    else:
        n.append(NodeSpec("w0.clarify", "Clarify the feature request", 0, "product", "analyst", "agent", [],
                          [f"{SPEC}/changes/{change_id}-intake.md"], "Clarify the request and list assumptions.",
                          tier="cheap"))
    n.append(NodeSpec("w1.delta", "Spec delta", 1, "product", "pm", "agent", [first],
                      [f"{SPEC}/changes/{change_id}.md"],
                      "Write the spec delta: what changes in the PRD, contracts and stories (ADDED/MODIFIED/REMOVED)."))
    n.append(NodeSpec("w1.impact", "Impact analysis", 1, "architecture", "architect", "agent", [first],
                      [f"{SPEC}/changes/{change_id}-impact.md"],
                      "List the files, contracts and lanes this change touches and the tests that must be re-run."))
    builds = _build_nodes(lanes, intake, stack, ["w1.delta", "w1.impact"], 3, "Fix" if is_bug else "Implement", "w3")
    n.extend(builds)
    keys = [b.key for b in builds]
    n.append(_gate("g.tests", "Full test suite (regression included)", 4, keys, "test_suite",
                   lanes=lanes, fix_targets=keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.security", "Security + policy scan", 4, keys, "security_scan", fix_targets=keys, max_loops=FIX_LOOPS))
    merge_deps = ["g.tests", "g.security"]
    if not is_bug:
        n.append(_approval("a.merge", "Approve feature merge", 4, merge_deps, org, "feature_merge", a))
        merge_deps = ["a.merge"]
    n.append(_gate("g.merge", "Auto-merge when all tests pass" if is_bug else "Merge to main", 5, merge_deps, "merge"))
    n.append(_gate("g.done", "Bump spec version", 6, ["g.merge"], "finalize", bump=True))
    return n


def _graph_adopt(intake: Intake, stack: dict, org: dict) -> list[NodeSpec]:
    a = intake.autonomy
    lanes = build_lanes(intake, stack)
    n: list[NodeSpec] = []
    assess = [
        NodeSpec("w0.stack", "Detect current stack and structure", 0, "architecture", "analyst", "agent", [],
                 [f"{SPEC}/assessment/stack.md"], "Inventory the source app: languages, frameworks, structure.",
                 tier="cheap"),
        NodeSpec("w0.coverage", "Measure existing tests", 0, "qa", "qa", "agent", [],
                 [f"{SPEC}/assessment/tests.md"], "Inventory existing tests and estimate coverage.", tier="cheap"),
    ]
    n.extend(assess)
    n.append(_gate("g.baseline", "Baseline security scan of source", 0, [], "source_scan"))
    base = [x.key for x in assess] + ["g.baseline"]
    reverse = [
        NodeSpec("w1.reverse", "Reverse-spec: PRD from code", 1, "product", "pm", "agent", base, [f"{SPEC}/prd.md"],
                 "Write prd.md describing what the app does today, feature by feature (F01..)."),
        NodeSpec("w1.api", "Reverse-spec: API contract", 1, "architecture", "architect", "agent", base,
                 [f"{SPEC}/contracts/openapi.yaml"], "Derive the OpenAPI contract from the existing routes."),
        NodeSpec("w1.schema", "Reverse-spec: data schema", 1, "backend", "data-engineer", "agent", base,
                 [f"{SPEC}/contracts/schema.sql"], "Derive the data schema from models and migrations."),
        NodeSpec("w1.characterize", "Characterization tests", 1, "qa", "qa", "agent", base,
                 ["tests/characterization/**"], "Write tests that lock the app's current behaviour end to end."),
    ]
    n.extend(reverse)
    n.append(NodeSpec("w1.gap", "Gap plan vs Org Profile", 1, "architecture", "architect", "agent",
                      [r.key for r in reverse], [f"{SPEC}/gap-plan.md"],
                      "Compare the app with the company standard stack and Org Profile; plan the migration.",
                      tier="frontier"))
    n.append(_gate("g.analyze", "Spec consistency check", 1, ["w1.gap"], "spec_consistency",
                   required_files=[f"{SPEC}/prd.md", f"{SPEC}/gap-plan.md"],
                   fix_targets=[*[r.key for r in reverse], "w1.gap"], max_loops=FIX_LOOPS))
    n.append(_approval("a.gap", "Approve migration plan", 1, ["g.analyze"], org, "gap_plan", a))
    n.append(_gate("g.freeze", "Contract freeze v1.0", 2, ["a.gap"], "contract_freeze",
                   required_files=[f"{SPEC}/contracts/openapi.yaml"]))
    builds = _build_nodes(lanes, intake, stack, ["g.freeze"], 3, "Migrate", "w3")
    builds.append(NodeSpec("w3.infra", "CI/CD and local deploy for migrated app", 3, "infra", "devops", "agent",
                           ["g.freeze"], lane_owns(stack, "infra"), "Create docker-compose and CI for the new stack."))
    n.extend(builds)
    keys = [b.key for b in builds]
    n.append(_gate("g.tests", "Full suite incl. characterization parity", 4, keys, "test_suite", lanes=lanes,
                   fix_targets=keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.security", "Security + policy scan", 4, keys, "security_scan", fix_targets=keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.certify", "Compliance score vs Org Profile", 5, ["g.tests", "g.security"], "certify"))
    n.append(NodeSpec("w6.evidence", "Evidence pack and handover", 6, "docs", "tech-writer", "agent", ["g.certify"],
                      lane_owns(stack, "docs"), "Write README, runbook and the compliance evidence summary.",
                      tier="cheap"))
    n.append(_gate("g.done", "Finalize version 1.0.0", 6, ["w6.evidence"], "finalize", version="1.0.0"))
    return n


def compile_graph(intake: Intake, stack: dict[str, Any], org: dict[str, Any], change_id: str = "c1") -> list[NodeSpec]:
    if intake.door == "new":
        nodes = _graph_new(intake, stack, org)
    elif intake.door == "change":
        nodes = _graph_change(intake, stack, org, change_id)
    else:
        nodes = _graph_adopt(intake, stack, org)
    validate(nodes)
    return nodes


def validate(nodes: list[NodeSpec]) -> None:
    """Fail fast on duplicate keys, unknown dependencies or cycles."""
    keys = [n.key for n in nodes]
    if len(keys) != len(set(keys)):
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        raise ValueError(f"Duplicate node keys: {dupes}")
    known = set(keys)
    for node in nodes:
        missing = [d for d in node.depends_on if d not in known]
        if missing:
            raise ValueError(f"{node.key} depends on unknown nodes {missing}")
    indegree = {n.key: len(n.depends_on) for n in nodes}
    children: dict[str, list[str]] = defaultdict(list)
    for node in nodes:
        for dep in node.depends_on:
            children[dep].append(node.key)
    queue = [k for k, d in indegree.items() if d == 0]
    seen = 0
    while queue:
        key = queue.pop()
        seen += 1
        for child in children[key]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if seen != len(nodes):
        raise ValueError("Task graph contains a cycle")


def to_dot(nodes: list[NodeSpec], goal: str, budget_usd: float) -> str:
    def q(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    lines = ["digraph specloom {", f"  graph [goal={q(goal)}, budget_usd={budget_usd:g}, rankdir=LR];"]
    for node in nodes:
        attrs = [f"handler={node.handler}", f"wave={node.wave}", f"lane={q(node.lane)}", f"label={q(node.title)}"]
        if node.handler == "agent":
            attrs += [f"role={q(node.role)}", f"tier={node.tier}"]
        if node.check:
            attrs.append(f"check={node.check}")
        if node.approver:
            attrs.append(f"approver={q(node.approver)}")
        lines.append(f"  {q(node.key)} [{', '.join(attrs)}];")
    for node in nodes:
        for dep in node.depends_on:
            lines.append(f"  {q(dep)} -> {q(node.key)};")
    lines.append("}")
    return "\n".join(lines) + "\n"

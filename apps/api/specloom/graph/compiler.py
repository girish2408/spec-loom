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
REVIEW_FOCUS = {
    "correctness": "does the code do what every acceptance criterion and the contract say, including failure cases?",
    "security": "injection, broken access control, secrets, unsafe dependencies, data exposure (OWASP Top 10:2025).",
    "maintainability": "structure, naming, duplication, test quality, and whether a new engineer could change it safely.",
}
TIER_HOURS = {"frontier": 2.0, "standard": 1.0, "cheap": 0.5}
FIX_LOOPS = 3  # converge loop: how often a failed gate may send work back (architecture.md §4.6)
REVIEW_LOOPS = 5  # how often a reviewer may request changes at one approval (enterprise.md §6)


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
    if autonomy == "L0":
        return True
    return autonomy in rule.get("required_at", ["L1", "L2"])


def _approver(org: dict[str, Any], gate: str, fallback: str) -> str:
    return org.get("approval_chain", {}).get(gate, {}).get("role", fallback)


def _approval(key: str, title: str, wave: int, deps: list[str], org: dict, gate: str, autonomy: str,
              fix: list[str] | None = None) -> NodeSpec:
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
        params={"fix_targets": fix or [], "max_loops": REVIEW_LOOPS} if fix else {},
    )


def _baseline_gate(deps: list[str], org: dict[str, Any]) -> NodeSpec:
    """Approved requirements become fixed; later changes must come as change requests (governance.md §1)."""
    from ..governance import baseline_files

    return _gate("g.req_baseline", "Requirements baseline v1.0 (changes now need a CR)", 1, deps,
                 "requirements_baseline", files=baseline_files(org), version="1.0")


def _gate(key: str, title: str, wave: int, deps: list[str], check: str, **params: Any) -> NodeSpec:
    return NodeSpec(
        key=key, title=title, wave=wave, lane="governance", role="gate", handler="gate",
        depends_on=deps, check=check, params=params,
    )


def _build_nodes(
    lanes: list[str], intake: Intake, stack: dict, deps: list[str], wave: int, verb: str, prefix: str,
    numbers: dict[str, str] | None = None,
) -> list[NodeSpec]:
    nodes: list[NodeSpec] = []
    groups = _chunks(intake.features, FEATURES_PER_NODE)
    for lane in lanes:
        tag = (numbers or {}).get(lane)
        for idx, group in enumerate(groups, start=1):
            scope = ", ".join(group) if group else "all features in the PRD"
            key_prefix = f"{tag.lower()}.{lane}" if tag else f"{prefix}.{lane}"
            nodes.append(
                NodeSpec(
                    key=f"{key_prefix}.f{idx:02d}",
                    title=(f"{tag} · " if tag else "") + f"{verb} {lane}: {scope}"[:220],
                    wave=wave,
                    lane=lane,
                    role=f"{lane}-engineer",
                    handler="agent",
                    depends_on=list(deps),
                    owns=lane_owns(stack, lane),
                    params={"features": group, "lane": lane, "playbook": "build", "verb": verb},
                    instructions=(
                        f"{verb} the {lane} lane for: {scope}. Code strictly against the frozen contracts in "
                        f"{SPEC}/contracts/. Include unit tests and contract tests. Follow the stack pack layout."
                    ),
                )
            )
    return nodes


def _l1_checkpoint(nodes: list[NodeSpec], key: str, title: str, wave: int, deps: list[str], autonomy: str,
                   fix: list[str] | None = None) -> str | None:
    """At L1 a human approves every wave; insert a checkpoint and return its key."""
    if autonomy != "L1":
        return None
    nodes.append(
        NodeSpec(key=key, title=title, wave=wave, lane="governance", role="approver", handler="approval",
                 depends_on=deps, approver="product-owner", required=True,
                 params={"fix_targets": fix or [], "max_loops": REVIEW_LOOPS} if fix else {})
    )
    return key


# ---------------------------------------------------------------------------- deployment & guidelines


def _region(intake: Intake, env: dict[str, Any]) -> str:
    allowed = env["guardrails"].get("cloud", {}).get("allowed_regions") or []
    return intake.region or (allowed[0] if allowed else env["cloud"].get("default_region", "default"))


def _guidelines(n: list[NodeSpec], intake: Intake) -> list[str]:
    """T00: turn the requester's own guidelines into an enforceable checklist. Returns keys to depend on."""
    if not intake.guidelines_text.strip():
        return []
    n.append(_agent(
        "T00", "t00.guidelines", "Your guidelines → enforceable checklist", 0, "security", "compliance-analyst", [],
        [f"{SPEC}/guardrails.md", f"{SPEC}/guardrails.yaml"],
        "Read the company guidelines given in the prompt. Write guardrails.md (every rule in plain language, grouped "
        "under '## Infrastructure', '## Security' and '## Delivery') and guardrails.yaml with exactly these lists: "
        "allowed_regions, allowed_services, forbidden_services, required_tags, security_controls. Quote the source "
        "line for each rule. Anything ambiguous goes into docs/spec/assumptions.md.",
        tier="frontier", sections={f"{SPEC}/guardrails.md": ["## Infrastructure", "## Security"]}))
    n.append(_gate("g.guidelines", "Guidelines checklist complete", 0, ["t00.guidelines"], "guidelines_checklist",
                   fix_targets=["t00.guidelines"], max_loops=FIX_LOOPS))
    return ["g.guidelines"]


def _iac_instructions(intake: Intake, env: dict[str, Any]) -> str:
    cloud = env["cloud"]
    target = cloud["id"]
    if target == "local":
        return ("Create docker-compose.yml that runs the whole product (web on host port 8080, API on 8081, "
                "database not published), Dockerfiles per service, and a CI pipeline in .github/workflows/.")
    return (f"Create infrastructure code for {cloud['name']} in infra/{target}/ (region {_region(intake, env)}) "
            "using OpenTofu, following docs/spec/guardrails.yaml when it exists and the guardrail pack otherwise: "
            "only allowed services and regions, required tags on every resource, secrets only from the cloud vault. "
            "Also create Dockerfiles per service, a docker-compose.yml for local development and a CI pipeline in "
            ".github/workflows/. Do not apply anything yet.")


def environments(org: dict[str, Any], cloud: dict[str, Any]) -> list[str]:
    if cloud.get("id") == "local":
        return ["local"]
    envs = org.get("delivery", {}).get("environments") or ["staging", "production"]
    return [str(e) for e in envs]


def _deploy_instructions(intake: Intake, env: dict[str, Any], name: str, mode: str) -> str:
    cloud = env["cloud"]
    deploy_text = cloud.get("deploy", "").replace("{slug}", env["slug"]).replace("deploy/outputs.json",
                                                                                 f"deploy/{name}/outputs.json")
    state = cloud.get("state_backend", "")
    return (
        f"Deploy the product to {cloud['name']} environment '{name}' (region {_region(intake, env)}). Use the same "
        f"infrastructure code for every environment, parameterised by environment name. {deploy_text} {state} "
        + ("Resources were provisioned by the infra team from infra/requests/: deploy the application onto them only. "
           if mode == "request-file" and cloud["id"] != "local" else "")
        + "If EXPO_TOKEN is set and the product has a mobile app, run `eas build --platform all --profile preview "
          f"--non-interactive` and list the build URLs as mobile_builds. Write deploy/{name}/outputs.json with "
          "web_url and/or api_url (public URLs), resources (list) and release (the git tag or commit deployed). "
          "Update README.md with the live URLs and how to redeploy, roll back and destroy this environment."
    )


def _release_tail(
    n: list[NodeSpec], deps: list[str], intake: Intake, stack: dict, org: dict, env: dict[str, Any],
    code_keys: list[str], numbered: bool, perf: bool = True, provision: bool = True,
) -> str:
    """Per environment: (provision) -> deploy -> resources exist -> live -> [contract + perf in the first env],
    with a promotion approval before every later environment (enterprise.md §5). Returns the last key."""
    a = intake.autonomy
    cloud = env["cloud"]
    slug = env["slug"]
    mode = env["guardrails"].get("provisioning", {}).get("mode", "direct-apply")
    envs = environments(org, cloud)
    last = None
    prev_deps = list(deps)
    if provision and mode == "request-file" and cloud["id"] != "local":
        n.append(NodeSpec(
            "a.provisioned", "Infra team provisioned the requested resources", 5, "governance", "approver",
            "approval", prev_deps, approver=env["guardrails"].get("provisioning", {}).get("approver", "infra-team"),
            required=True))
        prev_deps = ["a.provisioned"]
    backend_keys = [k for k in code_keys if ".backend." in k]
    for idx, name in enumerate(envs):
        first = idx == 0
        if not first:
            promote = f"a.promote.{name}"
            approval = _approval(promote, f"Promote to {name}", 5, prev_deps, org, "promote", a, fix=code_keys)
            if intake.door == "change" and intake.change_type == "bug":
                approval.required = False  # small bugs: green tests are enough (product-spec §3)
            n.append(approval)
            prev_deps = [promote]
        key = f"t17.deploy.{name}" if numbered else f"w5.deploy.{name}"
        title = f"Deploy to {cloud['name']} · {name}"
        owns = [*lane_owns(stack, "infra"), f"deploy/{name}/**"]
        text = _deploy_instructions(intake, env, name, mode)
        if numbered:
            node = _agent("T17", key, title, 5, "infrastructure", "devops-engineer", prev_deps, owns, text)
        else:
            node = NodeSpec(key, title, 5, "infrastructure", "devops-engineer", "agent", prev_deps, owns, text)
        node.params.update({"environment": name, "deploy": True, "cloud": cloud["id"]})
        n.append(node)
        n.append(_gate(f"g.infra_verify.{name}", f"Resources exist in {cloud['name']} · {name}", 5, [key],
                       "infra_verify", cloud=cloud["id"], slug=slug, environment=name, fix_targets=[key],
                       max_loops=FIX_LOOPS))
        n.append(_gate(f"g.live.{name}", f"Live URLs respond · {name}", 5, [f"g.infra_verify.{name}"], "live_health",
                       environment=name, fix_targets=[key], max_loops=FIX_LOOPS))
        last = f"g.live.{name}"
        if first:
            n.append(_gate(f"g.contract.{name}", f"API matches the frozen contract · {name}", 5, [last],
                           "contract_test", environment=name, fix_targets=backend_keys or [key], max_loops=FIX_LOOPS))
            # attack the running app (OWASP ZAP baseline) before anyone is asked to promote it
            n.append(_gate(f"g.dast.{name}", f"Dynamic security scan (DAST) · {name}", 5, [f"g.contract.{name}"],
                           "dast", environment=name, fix_targets=code_keys or [key], max_loops=FIX_LOOPS))
            last = f"g.dast.{name}"
            if perf:
                perf_key = "t18.perf" if numbered else "w5.perf"
                perf_text = ("Write k6 scripts in tests/perf/: smoke.js (1 user, 1 minute), scalability.js (ramp "
                             "to 100 virtual users), latency.js (p95 < 500 ms, error rate < 1%). Read BASE_URL from "
                             "__ENV.BASE_URL. Every script defines thresholds. Add tests/perf/README.md.")
                title_p = f"Smoke, scalability + latency tests · {name}"
                if numbered:
                    n.append(_agent("T18", perf_key, title_p, 5, "quality", "sre", [last], ["tests/perf/**"], perf_text))
                else:
                    n.append(NodeSpec(perf_key, title_p, 5, "quality", "sre", "agent", [last], ["tests/perf/**"],
                                      perf_text))
                n.append(_gate("g.perf", f"Performance thresholds on the live URL · {name}", 5, [perf_key], "perf",
                               environment=name, fix_targets=[perf_key, *backend_keys], max_loops=FIX_LOOPS))
                last = "g.perf"
        prev_deps = [last]
    if last is None:  # explicit: asserts vanish under python -O
        raise RuntimeError("internal invariant failed: last is not None")
    return last


def compile_ops(op: str, environment: str, cloud: dict[str, Any], slug: str, stack: dict[str, Any],
                tag: str | None = None, org: dict[str, Any] | None = None) -> list[NodeSpec]:
    """Ops runs (enterprise.md §5): roll an environment back to a release tag, or destroy it."""
    owns = [f"deploy/{environment}/**"]
    nodes: list[NodeSpec] = []
    if op == "rollback":
        if not tag:
            raise ValueError("rollback needs a release tag")
        nodes.append(NodeSpec(
            "o.rollback", f"Roll back {environment} to {tag}", 5, "infrastructure", "devops-engineer", "agent", [],
            owns, f"This working copy is the product at release {tag}. Redeploy exactly this version to "
                  f"{cloud['name']} environment '{environment}' using the existing infrastructure code and remote "
                  f"state; do not change infrastructure. Write deploy/{environment}/outputs.json (web_url, api_url, "
                  f"resources, release: '{tag}').",
            params={"base_ref": tag, "environment": environment, "deploy": True, "cloud": cloud["id"]}))
        nodes.append(_gate(f"g.infra_verify.{environment}", f"Resources exist · {environment}", 5, ["o.rollback"],
                           "infra_verify", cloud=cloud["id"], slug=slug, environment=environment))
        nodes.append(_gate(f"g.live.{environment}", f"Live URLs respond · {environment}", 5,
                           [f"g.infra_verify.{environment}"], "live_health", environment=environment))
    elif op == "destroy":
        nodes.append(NodeSpec(
            "o.destroy", f"Destroy {environment}", 5, "infrastructure", "devops-engineer", "agent", [], owns,
            f"Destroy every resource of environment '{environment}' in {cloud['name']} using the infrastructure code "
            f"and remote state (e.g. `tofu destroy`). Then write deploy/{environment}/outputs.json as "
            '{"destroyed": true, "resources": []}.',
            params={"environment": environment, "deploy": True, "cloud": cloud["id"]}))
        nodes.append(_gate(f"g.destroyed.{environment}", f"No resources left · {environment}", 5, ["o.destroy"],
                           "infra_gone", cloud=cloud["id"], slug=slug, environment=environment,
                           fix_targets=["o.destroy"], max_loops=FIX_LOOPS))
    else:
        raise ValueError(f"Unknown ops action {op}")
    _ = stack
    apply_playbooks(nodes, org, {"environment": environment, "cloud": cloud.get("name", cloud["id"]),
                                 "product": slug, "tag": tag or ""})
    validate(nodes)
    return nodes


def _signoff_every_task(nodes: list[NodeSpec]) -> list[NodeSpec]:
    """Autonomy L0: a human signs off after every agent task before anything downstream starts."""
    agents = [x for x in nodes if x.handler == "agent"]
    swap = {x.key: f"s.{x.key}" for x in agents}
    for node in nodes:
        node.depends_on = [swap.get(d, d) for d in node.depends_on]
    signoffs = [
        NodeSpec(f"s.{x.key}", f"Sign off: {x.title}"[:230], x.wave, "governance", "approver", "approval", [x.key],
                 approver="product-owner", required=True,
                 params={"fix_targets": [x.key], "max_loops": REVIEW_LOOPS})
        for x in agents
    ]
    return nodes + signoffs


# ---------------------------------------------------------------------------- doors


def _agent(no: str, key: str, title: str, wave: int, lane: str, role: str, deps: list[str], owns: list[str],
           instructions: str, tier: str = "standard", sections: dict[str, list[str]] | None = None) -> NodeSpec:
    """A numbered spine task (T01..T19). `sections` are headings the task's own loop checks for."""
    return NodeSpec(key=key, title=f"{no} · {title}", wave=wave, lane=lane, role=role, handler="agent",
                    depends_on=deps, owns=owns, instructions=instructions, tier=tier,
                    params={"task_no": no, "sections": sections or {}, "playbook": no})


def _graph_new(intake: Intake, stack: dict, org: dict, env: dict[str, Any]) -> list[NodeSpec]:
    """The 19-task spine (+ T00 when guidelines are given). Every task loops; every gate can send work back."""
    a = intake.autonomy
    lanes = build_lanes(intake, stack)
    has_ui = any(lane in lanes for lane in ("web", "mobile", "ios", "android"))
    n: list[NodeSpec] = []
    rules = _guidelines(n, intake)

    reference_study(n, intake)
    # ---- Business (W0-W1)
    n.append(_agent("T01", "t01.clarify", "Clarify requirement + assumptions", 0, "business", "business-analyst", [],
                    [f"{SPEC}/intake.md", f"{SPEC}/assumptions.md"],
                    "Turn the intake into intake.md (goals, users, scope, out of scope). List every assumption with "
                    "its reason in assumptions.md.", tier="cheap",
                    sections={f"{SPEC}/intake.md": ["## Goals", "## Users", "## Scope"]}))
    n.append(_agent("T02", "t02.brd", "Business requirements (BRD)", 1, "business", "product-manager", ["t01.clarify", *rules],
                    [f"{SPEC}/brd.md", f"{SPEC}/nfr.md"],
                    "Write brd.md (problem, objectives, KPIs, constraints, risks) and nfr.md (measurable quality targets).",
                    sections={f"{SPEC}/brd.md": ["## Objectives", "## Constraints"]}))
    n.append(_agent("T03", "t03.stories", "Features + user stories", 1, "business", "business-analyst", ["t02.brd"],
                    [f"{SPEC}/prd.md"],
                    "Write prd.md: a '## Features' section with one '### F01: <name>' heading per feature, and a "
                    "'## User stories' section with one '### US-01 (F01) …' heading per story. Every feature has at "
                    "least one story; every story has 'Acceptance criteria:' written as Given / When / Then.",
                    sections={f"{SPEC}/prd.md": ["## Features", "## User stories"]}))
    n[-1].params["story_files"] = [f"{SPEC}/prd.md"]
    # ---- Design / Security / Infrastructure (W1, parallel)
    if has_ui:
        n.append(_agent("T04", "t04.ux", "UX flows + screen inventory", 1, "design", "ux-designer", ["t03.stories"],
                        [f"{SPEC}/ux.md"], "Write ux.md: user flows, screen inventory, accessibility notes.",
                        sections={f"{SPEC}/ux.md": ["## Flows", "## Screens"]}))
    n.append(_agent("T05", "t05.architecture", "Solution architecture + ADRs", 1, "design", "solution-architect",
                    ["t02.brd"], [f"{SPEC}/architecture.md", f"{SPEC}/adr/**"],
                    "Write architecture.md (components, data flow, deployment) and an ADR per key decision.",
                    tier="frontier", sections={f"{SPEC}/architecture.md": ["## Components", "## Deployment"]}))
    n.append(_agent("T06", "t06.threat", "Threat model (STRIDE)", 1, "security", "security-engineer", ["t02.brd"],
                    [f"{SPEC}/threat-model.md"], "Write a STRIDE threat model with mitigations mapped to the guardrails.",
                    tier="frontier", sections={f"{SPEC}/threat-model.md": ["## Threats", "## Mitigations"]}))
    n.append(_agent("T07", "t07.infra", "Infrastructure plan vs guardrails", 1, "infrastructure", "cloud-architect",
                    ["t02.brd"], [f"{SPEC}/infra-plan.md"],
                    "Write infra-plan.md: resources, environments, cost estimate; only services the pack allows.",
                    sections={f"{SPEC}/infra-plan.md": ["## Resources", "## Cost"]}))
    adr = _agent("T05", "t05.adr_challenge", "Adversarial review of the architecture decisions", 1, "design",
                 "solution-architect", ["t05.architecture"], [f"{SPEC}/adr-challenge.md"],
                 "Act as a sceptical principal engineer. For every ADR and decision sheet, argue the strongest case "
                 "against the chosen option: hidden costs, failure modes, scale limits, lock-in, security, and a "
                 "cheaper alternative. Check each claim against the vendor's official documentation and cite it. "
                 f"Write {SPEC}/adr-challenge.md with one section per ADR ending 'Holds: yes' or 'Holds: no — <what "
                 "must change>'. You may not edit the ADRs yourself.", tier="frontier",
                 sections={f"{SPEC}/adr-challenge.md": ["## Challenges"]})
    adr.params["playbook"] = "T05-challenge"
    n.append(adr)
    w1 = [x.key for x in n if x.wave == 1]
    n.append(_gate("g.analyze", "Spec consistency check", 1, w1, "spec_consistency",
                   required_files=[f"{SPEC}/prd.md", f"{SPEC}/architecture.md", f"{SPEC}/threat-model.md"],
                   fix_targets=w1, max_loops=FIX_LOOPS))
    n.append(_approval("a.analyze", "Approve the specification", 1, ["g.analyze"], org, "analyze", a, fix=w1))
    n.append(_baseline_gate(["a.analyze"], org))

    # ---- Contracts (W2, parallel)
    w2 = [
        _agent("T08", "t08.api", "API contract (OpenAPI 3.1)", 2, "application", "api-engineer", ["g.req_baseline"],
               [f"{SPEC}/contracts/openapi.yaml"], "Write the complete OpenAPI 3.1 contract covering every user story."),
        _agent("T09", "t09.data", "Data schema + migrations plan", 2, "application", "data-engineer", ["g.req_baseline"],
               [f"{SPEC}/contracts/schema.sql"], "Write the relational schema with keys, indexes and constraints."),
        _agent("T11", "t11.iac", f"Infra as code for {env['cloud']['name']} + CI", 2, "infrastructure", "devops-engineer",
               ["g.req_baseline"], lane_owns(stack, "infra"), _iac_instructions(intake, env)),
    ]
    if has_ui:
        w2.append(_agent("T10", "t10.tokens", "Design tokens + component list", 2, "design", "ux-designer",
                         ["g.req_baseline"], [f"{SPEC}/contracts/design-tokens.json"],
                         "Write design tokens (colour, type, spacing, radius) and the component list."))
    n.extend(w2)
    n.append(_gate("g.freeze", "Contract freeze v1.0", 2, [c.key for c in w2], "contract_freeze",
                   required_files=[f"{SPEC}/contracts/openapi.yaml", f"{SPEC}/contracts/schema.sql"]))
    n.append(_gate("g.infra_policy", "Infra code obeys your guidelines", 2, ["t11.iac"], "infra_policy",
                   fix_targets=["t11.iac"], max_loops=FIX_LOOPS))
    build_dep = _l1_checkpoint(n, "a.contracts", "Approve frozen contracts", 2, ["g.freeze"], a,
                               fix=[c.key for c in w2]) or "g.freeze"

    # ---- Application build (W3, fan-out per lane x feature group)
    numbers = {"backend": "T12", "web": "T13", "mobile": "T14", "ios": "T14", "android": "T14"}
    builds = _build_nodes(lanes, intake, stack, [build_dep], 3, "Build", "t", numbers)
    code_keys = [b.key for b in builds]
    n.extend(builds)
    review_harness = org.get("models", {}).get("review_harness")
    reviewers = []
    for focus, ask in REVIEW_FOCUS.items():
        node = _agent("T15", f"t15.review.{focus}", f"Code review: {focus}", 3, "quality", "code-reviewer", code_keys,
                      [f"{SPEC}/reviews/{focus}.md"],
                      f"Read-only review with one focus: {ask} Review every lane's code against the contracts, "
                      f"guardrails and coding standards. You may not change code. Write {SPEC}/reviews/{focus}.md "
                      "listing findings (file:line, severity, why), ending with a line 'Verdict: APPROVED' or "
                      "'Verdict: CHANGES REQUESTED'.", tier="frontier")
        node.params["focus"] = focus
        if review_harness:
            node.params["harness"] = review_harness  # independent model family reviews the builders' code
        reviewers.append(node)
    n.extend(reviewers)
    n.append(_gate("g.review", "Three independent review verdicts", 3, [r.key for r in reviewers], "review_verdict",
                   fix_targets=code_keys, max_loops=FIX_LOOPS))
    after_build = _l1_checkpoint(n, "a.build", "Approve build output", 3, ["g.review"], a, fix=code_keys) or "g.review"

    # ---- Quality (W4)
    n.append(_agent("T16", "t16.e2e", "End-to-end tests per user story", 4, "quality", "qa-lead", [after_build],
                    ["tests/e2e/**", f"{SPEC}/test-plan.md"],
                    "Write test-plan.md and one end-to-end test per user story against the running stack."))
    n.append(_gate("g.trace", "Every user story has an end-to-end test", 4, ["t16.e2e"], "traceability",
                   fix_targets=["t16.e2e"], max_loops=FIX_LOOPS))
    n.append(_gate("g.tests", "Full test suite", 4, ["t16.e2e"], "test_suite", lanes=lanes,
                   fix_targets=[*code_keys, "t16.e2e"], max_loops=FIX_LOOPS))
    n.append(_gate("g.security", "Security + policy scan", 4, [after_build], "security_scan",
                   fix_targets=code_keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.test_integrity", "Tests not weakened (none deleted or skipped, coverage kept)", 4, ["g.tests"],
                   "test_integrity", fix_targets=[*code_keys, "t16.e2e"], max_loops=FIX_LOOPS))
    n.append(_gate("g.regression", "Anti-regression checklist", 4, ["g.tests"], "anti_regression",
                   fix_targets=code_keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.goal", "No story silently dropped", 4, ["g.trace"], "goal_coverage",
                   fix_targets=code_keys, max_loops=FIX_LOOPS))
    n.append(_approval("a.release", "Approve release", 4,
                       ["g.trace", "g.tests", "g.security", "g.test_integrity", "g.regression", "g.goal"], org,
                       "release", a, fix=[*code_keys, "t16.e2e"]))

    # ---- Release (W5-W6): provision -> deploy -> verify resources -> verify live -> performance
    last = _release_tail(n, ["a.release", "g.infra_policy"], intake, stack, org, env, code_keys, numbered=True)
    n.append(_agent("T19", "t19.converge", "Traceability + release notes", 6, "release", "release-manager",
                    [last], [f"{SPEC}/traceability.md", f"{SPEC}/release-notes.md", f"{SPEC}/runbook.md"],
                    "Map every story to code, tests and contract operations; list gaps; write release notes and the runbook.",
                    tier="cheap", sections={f"{SPEC}/traceability.md": ["## Traceability"]}))
    n.append(_gate("g.ledger", "Ledger is complete and untampered", 6, ["t19.converge"], "ledger_lint"))
    n.append(_gate("g.done", "Finalize version 1.0.0", 6, ["g.ledger"], "finalize", version="1.0.0"))
    return n


def _graph_change(intake: Intake, stack: dict, org: dict, change_id: str, env: dict[str, Any]) -> list[NodeSpec]:
    """Door B: every change is a change request (governance.md §2) against the fixed requirements baseline."""
    a = intake.autonomy
    lanes = intake.affected_lanes or build_lanes(intake, stack)
    is_bug = intake.change_type == "bug"
    cr = intake.cr_ref or change_id.upper()
    n: list[NodeSpec] = []
    n.append(_gate("g.baseline_intact", "Requirements still match the baseline", 0, [], "baseline_intact"))
    modern = intake.change_type == "modernize"
    first = "w0.reproduce" if is_bug else ("w0.characterize" if modern else "w0.clarify")
    if modern:
        n.append(NodeSpec("w0.characterize", f"{cr} · Characterization tests before modernising", 0, "qa", "qa",
                          "agent", ["g.baseline_intact"], ["tests/characterization/**"],
                          "Lock today's behaviour with characterization tests (same inputs, same outputs) before any "
                          "code is modernised.", params={"playbook": "AD-characterize"}))
    elif is_bug:
        n.append(NodeSpec("w0.reproduce", f"{cr} · Reproduce with a failing test", 0, "qa", "qa", "agent",
                          ["g.baseline_intact"], ["tests/regression/**"],
                          "Write a regression test that fails because of this bug."))
    else:
        n.append(NodeSpec("w0.clarify", f"{cr} · Clarify the feature request", 0, "product", "analyst", "agent",
                          ["g.baseline_intact"], [f"{SPEC}/changes/{change_id}-intake.md"],
                          "Clarify the request and list assumptions.", tier="cheap"))
    delta_owns = [f"{SPEC}/changes/{change_id}.md"] + ([] if is_bug else [f"{SPEC}/prd.md", f"{SPEC}/nfr.md"])
    n.append(NodeSpec("w1.delta", f"{cr} · Spec delta", 1, "product", "pm", "agent", [first], delta_owns,
                      "Write the spec delta: what changes in the PRD, contracts and stories (ADDED/MODIFIED/REMOVED)"
                      + ("." if is_bug else ", then apply it to prd.md (and nfr.md if affected), keeping every "
                                            "existing story id.")))
    n.append(NodeSpec("w1.impact", f"{cr} · Impact analysis", 1, "architecture", "architect", "agent", [first],
                      [f"{SPEC}/changes/{change_id}-impact.md"],
                      "List the files, contracts and lanes this change touches and the tests that must be re-run."))
    n.append(_gate("g.delta", f"{cr} · Delta spec is well-formed", 1, ["w1.delta"], "delta_spec",
                   delta=f"{SPEC}/changes/{change_id}.md", fix_targets=["w1.delta"], max_loops=FIX_LOOPS))
    n.append(_gate("g.owners", f"{cr} · Code owners for the impacted paths", 1, ["w1.impact"], "impact_owners",
                   impact=f"{SPEC}/changes/{change_id}-impact.md", out=f"{SPEC}/changes/{change_id}-owners.md"))
    build_deps = ["g.delta", "g.owners"]
    if not is_bug:  # change control: scope is approved before any code is written
        n.append(_approval("a.cr", f"Approve change request {cr} (delta + impact)", 1, build_deps, org,
                           "change_request", a, fix=build_deps))
        build_deps = ["a.cr"]
    verb = "Fix" if is_bug else ("Modernize" if modern else "Implement")
    builds = _build_nodes(lanes, intake, stack, build_deps, 3, verb, "w3")
    if modern and intake.modernize_to:
        for b in builds:
            b.params["playbook"] = f"MOD-{intake.modernize_to}"
    n.extend(builds)
    keys = [b.key for b in builds]
    n.append(_gate("g.tests", "Full test suite (regression included)", 4, keys, "test_suite",
                   lanes=lanes, fix_targets=keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.security", "Security + policy scan", 4, keys, "security_scan", fix_targets=keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.test_integrity", "Tests not weakened (none deleted or skipped, coverage kept)", 4, ["g.tests"],
                   "test_integrity", fix_targets=keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.regression", "Anti-regression checklist", 4, ["g.tests"], "anti_regression",
                   fix_targets=keys, max_loops=FIX_LOOPS))
    merge_deps = ["g.tests", "g.security", "g.test_integrity", "g.regression"]
    if intake.programme:
        n.append(_gate("g.cross_contracts", "Other repos in the programme still work", 4, ["g.tests"],
                       "cross_contracts", programme=intake.programme, fix_targets=keys, max_loops=FIX_LOOPS))
        merge_deps.append("g.cross_contracts")
    if not is_bug:
        n.append(_approval("a.merge", "Approve feature merge", 4, merge_deps, org, "feature_merge", a, fix=keys))
        merge_deps = ["a.merge"]
    if intake.deliver_as == "pull_request":  # someone else's repository: hand the change over as a PR
        n.append(_gate("g.pr", f"{cr} · Open the pull request", 5, merge_deps, "pull_request", cr=cr,
                       pr_title=f"{cr}: {intake.name}"[:200]))
        return n
    n.append(_gate("g.merge", "Auto-merge when all tests pass" if is_bug else "Merge to main", 5, merge_deps, "merge"))
    last = _release_tail(n, ["g.merge"], intake, stack, org, env, keys, numbered=False, perf=False, provision=False)
    n.append(_gate("g.done", f"Re-baseline + bump spec version ({cr})", 6, [last], "finalize", bump=True, cr=cr))
    return n


def _graph_replatform(intake: Intake, stack: dict, org: dict, change_id: str, env: dict[str, Any]) -> list[NodeSpec]:
    """Move to cloud (portability.md §4): a change request that adds the chosen cloud, not new features."""
    a = intake.autonomy
    cloud = env["cloud"]
    cr = intake.cr_ref or change_id.upper()
    n: list[NodeSpec] = []
    n.append(_gate("g.baseline_intact", "Requirements still match the baseline", 0, [], "baseline_intact"))
    infra = NodeSpec(
        "rp.infra", f"{cr} · Infrastructure plan for {cloud['name']}", 1, "infrastructure", "cloud-architect", "agent",
        ["g.baseline_intact"], [f"{SPEC}/infra-plan.md"],
        f"The cloud has been chosen: {cloud['name']} (region {_region(intake, env)}). Rewrite infra-plan.md for "
        f"{cloud['name']}: map every building block of the current product (see docker-compose.yml and the "
        "portability section of architecture.md) to its managed service there, per environment, with sizing, "
        "network, identity and secrets, backup, a monthly cost per environment and the guardrail compliance table. "
        "Keep the features, data model and APIs unchanged.", tier="frontier", params={"playbook": "T07"})
    n.append(infra)
    n.append(_approval("a.replatform", f"Approve the move to {cloud['name']} ({cr}: plan + cost)", 1, ["rp.infra"], org,
                       "change_request", a, fix=["rp.infra"]))
    iac = NodeSpec("rp.iac", f"{cr} · Infra as code for {cloud['name']} + CI", 2, "infrastructure", "devops-engineer",
                   "agent", ["a.replatform"], lane_owns(stack, "infra"), _iac_instructions(intake, env),
                   params={"playbook": "T11"})
    adapters = NodeSpec(
        "rp.adapters", f"{cr} · {cloud['name']} adapters", 2, "backend", "backend-engineer", "agent", ["a.replatform"],
        lane_owns(stack, "backend"),
        f"Add a {cloud['name']} adapter for every capability that sits behind an interface (files, queues, "
        "messaging) and select adapters by configuration. Keep the local adapters working for development.",
        params={"playbook": "RP-adapters", "lane": "backend", "features": []})
    n.extend([iac, adapters])
    fix = ["rp.adapters", "rp.iac"]
    n.append(_gate("g.infra_policy", "Infra code obeys your guidelines", 2, ["rp.iac"], "infra_policy",
                   fix_targets=["rp.iac"], max_loops=FIX_LOOPS))
    n.append(_gate("g.tests", "Full test suite (local adapters + new adapters)", 4, fix, "test_suite",
                   lanes=["backend"], fix_targets=["rp.adapters"], max_loops=FIX_LOOPS))
    n.append(_gate("g.security", "Security + policy scan", 4, fix, "security_scan", fix_targets=fix, max_loops=FIX_LOOPS))
    n.append(_approval("a.merge", f"Approve the move to {cloud['name']} for merge", 4,
                       ["g.tests", "g.security", "g.infra_policy"], org, "feature_merge", a, fix=fix))
    n.append(_gate("g.merge", "Merge to main", 5, ["a.merge"], "merge"))
    last = _release_tail(n, ["g.merge"], intake, stack, org, env, ["rp.adapters"], numbered=False, perf=True)
    n.append(_gate("g.done", f"Re-baseline + bump spec version ({cr})", 6, [last], "finalize", bump=True, cr=cr,
                   replatform=cloud["id"], replatform_name=cloud["name"]))
    return n


def _apply_portability(nodes: list[NodeSpec], intake: Intake, env: dict[str, Any]) -> None:
    """Cloud decided later: portable building blocks only, cloud code only in adapters (portability.md §2-3)."""
    from .. import portability

    deferred = intake.cloud_decision == "deferred"
    clouds = portability.candidates(list(intake.cloud_candidates), env["guardrails"]) if deferred \
        else [env["cloud"]["id"]]
    names = ", ".join(portability.CLOUD_NAMES.get(c, c) for c in clouds)
    table = portability.table(clouds)
    head = (f"## Cloud decided later\nThe cloud is NOT chosen yet (candidates: {names}). The product runs on this "
            "computer with Docker Compose now and must move to any candidate later without a rewrite. Use only these "
            f"building blocks:\n\n{table}" if deferred else
            f"## Portability\nThis product was built portable. Keep it so: {env['cloud']['name']}-specific code goes "
            f"only in adapters and infra/.\n\n{table}")
    extra = {
        "T05": ("\n\nAlso add `## Portability` to architecture.md (the table above, filled for this product) and an "
                "ADR `docs/spec/adr/000N-cloud-decision-deferred.md` saying what is decided now, what is deferred, and "
                "what moving to each candidate will take."),
        "T07": ("\n\nAlso add `## Cloud comparison` to infra-plan.md: the same resources mapped to each candidate "
                f"({names}) with a monthly cost per environment for each, so the cloud can be chosen on numbers."),
        "T11": "\n\nWrite Docker Compose with the 'Use now' services only. No cloud infrastructure code yet.",
    }
    build_keys: list[str] = []
    for node in nodes:
        pid = node.params.get("playbook")
        if node.handler != "agent" or pid not in ("T05", "T07", "T11", "build", "RP-adapters"):
            continue
        node.instructions += "\n\n" + head + (extra.get(pid, "") if deferred else "")
        if pid in ("build", "RP-adapters"):
            build_keys.append(node.key)
        if deferred and pid == "T05":
            node.params.setdefault("sections", {}).setdefault(f"{SPEC}/architecture.md", []).append("## Portability")
        if deferred and pid == "T07":
            node.params.setdefault("sections", {}).setdefault(f"{SPEC}/infra-plan.md", []).append("## Cloud comparison")
    if not build_keys:
        return
    nodes.append(_gate("g.portable", "Portable: no cloud-specific code outside adapters", 4, build_keys, "portability",
                       fix_targets=build_keys, max_loops=FIX_LOOPS))
    for node in nodes:  # whatever waits for the security scan also waits for portability
        if "g.security" in node.depends_on and node.key != "g.portable":
            node.depends_on.append("g.portable")


def _graph_adopt_in_place(intake: Intake, stack: dict, org: dict) -> list[NodeSpec]:
    """Adopt without migrating: the app stays where and what it is. SpecLoom writes the missing spec and the
    characterization tests into the repository itself and hands them over as a pull request."""
    a = intake.autonomy
    n: list[NodeSpec] = [_gate("g.baseline", "Security + prompt-injection scan of the repository", 0, [],
                               "source_scan", in_place=True)]
    n += [
        NodeSpec("w0.stack", "Detect current stack and structure", 0, "architecture", "analyst", "agent", ["g.baseline"],
                 [f"{SPEC}/assessment/stack.md"], "Inventory the app: languages, frameworks, structure, how it is "
                 "built, tested and deployed today.", tier="cheap"),
        NodeSpec("w0.coverage", "Measure existing tests", 0, "qa", "qa", "agent", ["g.baseline"],
                 [f"{SPEC}/assessment/tests.md"], "Inventory existing tests and estimate coverage.", tier="cheap"),
    ]
    base = ["w0.stack", "w0.coverage"]
    reverse = [
        NodeSpec("w1.reverse", "Reverse-spec: PRD from code", 1, "product", "pm", "agent", base, [f"{SPEC}/prd.md"],
                 "Write prd.md describing what the app does today, feature by feature (F01..), with stories."),
        NodeSpec("w1.api", "Reverse-spec: API contract", 1, "architecture", "architect", "agent", base,
                 [f"{SPEC}/contracts/openapi.yaml"], "Derive the OpenAPI contract from the existing routes."),
        NodeSpec("w1.schema", "Reverse-spec: data schema", 1, "backend", "data-engineer", "agent", base,
                 [f"{SPEC}/contracts/schema.sql"], "Derive the data schema from models and migrations."),
        NodeSpec("w1.characterize", "Characterization tests", 1, "qa", "qa", "agent", base,
                 ["tests/characterization/**"], "Write tests that lock the app's current behaviour. They must pass "
                 "against the code as it is: do not change application code."),
    ]
    n += reverse
    n.append(NodeSpec("w1.gap", "Gap report vs company standards (no migration)", 1, "architecture", "architect",
                      "agent", [r.key for r in reverse], [f"{SPEC}/gap-plan.md"],
                      "List the gaps against the Org Profile and guardrails, ranked by risk, each with the change "
                      "request that would close it. Do not plan a rewrite.", tier="frontier"))
    keys = [r.key for r in reverse] + ["w1.gap"]
    n.append(_gate("g.analyze", "Spec consistency check", 1, ["w1.gap"], "spec_consistency",
                   required_files=[f"{SPEC}/prd.md", f"{SPEC}/gap-plan.md"], fix_targets=keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.tests", "Characterization tests pass against today's code", 2, ["g.analyze"], "test_suite",
                   lanes=list(stack.get("lanes", {}).keys()), fix_targets=["w1.characterize"], max_loops=FIX_LOOPS))
    n.append(_approval("a.adopt", "Approve the spec and tests to hand over", 2, ["g.tests"], org, "gap_plan", a,
                       fix=keys))
    n.append(_baseline_gate(["a.adopt"], org))
    n.append(_gate("g.pr", "Open the pull request", 3, ["g.req_baseline"], "pull_request", cr="ADOPT",
                   pr_title=f"SpecLoom: spec and characterization tests for {intake.name}"[:200]))
    return n


def _graph_adopt(intake: Intake, stack: dict, org: dict, env: dict[str, Any]) -> list[NodeSpec]:
    a = intake.autonomy
    lanes = build_lanes(intake, stack)
    n: list[NodeSpec] = []
    rules = _guidelines(n, intake)
    assess = [
        NodeSpec("w0.stack", "Detect current stack and structure", 0, "architecture", "analyst", "agent", ["g.baseline"],
                 [f"{SPEC}/assessment/stack.md"], "Inventory the source app: languages, frameworks, structure.",
                 tier="cheap"),
        NodeSpec("w0.coverage", "Measure existing tests", 0, "qa", "qa", "agent", ["g.baseline"],
                 [f"{SPEC}/assessment/tests.md"], "Inventory existing tests and estimate coverage.", tier="cheap"),
    ]
    n.extend(assess)
    # runs first: agents start reading the source only after it was scanned for prompt injection
    n.append(_gate("g.baseline", "Baseline security + prompt-injection scan of source", 0, [], "source_scan"))
    base = [x.key for x in assess] + ["g.baseline", *rules]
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
    n.append(_approval("a.gap", "Approve migration plan", 1, ["g.analyze"], org, "gap_plan", a,
                       fix=[*[r.key for r in reverse], "w1.gap"]))
    n.append(_baseline_gate(["a.gap"], org))
    n.append(_gate("g.freeze", "Contract freeze v1.0", 2, ["g.req_baseline"], "contract_freeze",
                   required_files=[f"{SPEC}/contracts/openapi.yaml"]))
    builds = _build_nodes(lanes, intake, stack, ["g.freeze"], 3, "Migrate", "w3")
    builds.append(NodeSpec("w3.infra", f"Infra as code for {env['cloud']['name']} + CI", 3, "infra", "devops", "agent",
                           ["g.freeze"], lane_owns(stack, "infra"), _iac_instructions(intake, env)))
    n.extend(builds)
    keys = [b.key for b in builds]
    n.append(_gate("g.tests", "Full suite incl. characterization parity", 4, keys, "test_suite", lanes=lanes,
                   fix_targets=keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.security", "Security + policy scan", 4, keys, "security_scan", fix_targets=keys, max_loops=FIX_LOOPS))
    n.append(_gate("g.infra_policy", "Infra code obeys your guidelines", 3, ["w3.infra"], "infra_policy",
                   fix_targets=["w3.infra"], max_loops=FIX_LOOPS))
    n.append(_gate("g.certify", "Compliance score vs Org Profile", 5, ["g.tests", "g.security", "g.infra_policy"],
                   "certify"))
    last = _release_tail(n, ["g.certify"], intake, stack, org, env, keys, numbered=False)
    n.append(NodeSpec("w6.evidence", "Evidence pack and handover", 6, "docs", "tech-writer", "agent", [last],
                      lane_owns(stack, "docs"), "Write README, runbook and the compliance evidence summary.",
                      tier="cheap"))
    n.append(_gate("g.done", "Finalize version 1.0.0", 6, ["w6.evidence"], "finalize", version="1.0.0"))
    return n


def compile_graph(
    intake: Intake, stack: dict[str, Any], org: dict[str, Any], change_id: str = "c1",
    guardrails: dict[str, Any] | None = None, cloud: dict[str, Any] | None = None,
    lessons: list[dict[str, Any]] | None = None,
) -> list[NodeSpec]:
    from ..intake import slugify

    env: dict[str, Any] = {
        "guardrails": guardrails or {},
        "cloud": cloud or {"id": "local", "name": "This computer (Docker Compose)", "default_region": "local"},
        "slug": slugify(intake.name),
    }
    if intake.door == "new":
        nodes = _graph_new(intake, stack, org, env)
    elif intake.door == "change" and intake.change_type == "replatform":
        nodes = _graph_replatform(intake, stack, org, change_id, env)
    elif intake.door == "change":
        nodes = _graph_change(intake, stack, org, change_id, env)
    elif intake.adopt_mode == "in_place":
        nodes = _graph_adopt_in_place(intake, stack, org)
    else:
        nodes = _graph_adopt(intake, stack, org, env)
    external_waits(nodes, intake)
    reference_wiring(nodes, intake)
    practice_gates(nodes, intake)
    human_lanes(nodes, intake)
    platform_templates(nodes, org, intake.deploy_target)
    apply_playbooks(nodes, org, {"product": intake.name, "change_id": change_id, "cloud": env["cloud"]["name"],
                                 "region": _region(intake, env)}, lessons)
    if intake.cloud_decision == "deferred" or intake.change_type == "replatform":
        _apply_portability(nodes, intake, env)
    if intake.autonomy == "L0":
        nodes = _signoff_every_task(nodes)
    attach_review_guides(nodes, org)
    schedule_hints(nodes)
    validate(nodes)
    return nodes


RELEASE_POINTS = ("a.release", "g.pr", "g.merge", "a.merge")


def external_waits(nodes: list[NodeSpec], intake: Intake) -> None:
    """External dependencies wait (no slot) in parallel with the build; the release point waits for them."""
    if not intake.external_dependencies:
        return
    keys = []
    for i, dep in enumerate(intake.external_dependencies, 1):
        ask_id = str(dep.get("ask_id") or f"EXT-{i:03d}")
        key = f"x.{ask_id.lower()}"
        nodes.append(NodeSpec(key, f"{ask_id} · {dep.get('title', 'External dependency')}"[:220], 2, "governance",
                              "external", "wait", [], [], "Waiting for another team (fixed asks, proven by checks).",
                              params={"wait": "external", "ask_id": ask_id, "title": dep.get("title"),
                                      "owner": dep.get("owner", "the providing team"), "asks": dep.get("asks") or [],
                                      "estimate_h": float(dep.get("lead_time_h", 24))}))
        keys.append(key)
    target = next((n for p in RELEASE_POINTS for n in nodes if n.key == p), None)
    if target is not None:
        target.depends_on = [*target.depends_on, *keys]


REFERENCE_BRIEF = (" A reference system was studied (clean room): read docs/spec/reference/summary.md and the screenshots "
                   "in docs/spec/reference/screens/. Cover every reference screen, flow, action and form field unless "
                   "the request says otherwise; write deliberate differences down. Use the product's own name, logo "
                   "and images — never copy the reference's branding.")


def reference_study(nodes: list[NodeSpec], intake: Intake) -> list[str]:
    """Study step (reference.md): capture what a visitor can see of the reference before anything is specified."""
    if not (intake.reference_urls or intake.reference_images):
        return []
    nodes.append(_gate("g.reference", "Study the reference (what a visitor can see, at 3 widths)", 0, [],
                       "reference_capture", urls=list(intake.reference_urls), images=intake.reference_images,
                       max_loops=1))
    return ["g.reference"]


def reference_wiring(nodes: list[NodeSpec], intake: Intake) -> None:
    """Spec tasks read the study; after the first deployment the build is compared with the reference."""
    if not (intake.reference_urls or intake.reference_images):
        return
    for node in nodes:
        if node.params.get("playbook") in ("T01", "T03", "T04", "T10") and "g.reference" not in node.depends_on:
            node.depends_on = [*node.depends_on, "g.reference"]
            node.instructions = (node.instructions or "") + REFERENCE_BRIEF
    web = [n.key for n in nodes if n.handler == "agent" and n.lane == "web" and n.params.get("playbook") == "build"]
    live = next((n for n in nodes if n.key.startswith("g.dast.")), None) or \
        next((n for n in nodes if n.key.startswith("g.live.")), None)
    if not intake.reference_urls or not web or live is None:
        return
    env = live.params.get("environment", "dev")
    gate = _gate(f"g.visual.{env}", f"Looks and works like the reference · {env}", live.wave, [live.key],
                 "visual_check", environment=env, enforce=intake.reference_check == "enforce", fix_targets=web,
                 max_loops=FIX_LOOPS)
    nodes.append(gate)
    for node in nodes:  # whatever waited on the scan now also waits on the visual check
        if node.key != gate.key and live.key in node.depends_on and node.key != live.key:
            node.depends_on = [*node.depends_on, gate.key]


def practice_gates(nodes: list[NodeSpec], intake: Intake) -> None:
    """Best practices are enforced, not suggested (practices.md): before the release point, the end-of-life check
    and the practice-conformance gate run on the built product; failures go back to the build tasks."""
    # before the human approval when there is one, so the approver sees the score
    target = next((n for p in ("a.release", "a.merge", "g.merge", "g.pr") for n in nodes if n.key == p), None)
    if target is None:
        return
    code = [n.key for n in nodes if n.handler == "agent" and n.params.get("playbook") == "build"] or \
           [n.key for n in nodes if n.handler == "agent" and n.lane not in ("business", "governance", "quality")]
    deps = [d for d in target.depends_on if not d.startswith(("a.", "x."))] or list(target.depends_on)
    nodes.append(_gate("g.eol", "No runtime or framework past end of life", target.wave, deps, "eol",
                       fix_targets=code, max_loops=FIX_LOOPS))
    nodes.append(_gate("g.practices", "Best-practice conformance (score + required rules)", target.wave,
                       [*deps, "g.eol"], "practices", fix_targets=code, max_loops=FIX_LOOPS))
    target.depends_on = [*target.depends_on, "g.eol", "g.practices"]


def human_lanes(nodes: list[NodeSpec], intake: Intake) -> None:
    """Hybrid delivery: build tasks in these lanes are done by people. They wait (no agent, no slot) until the
    assignee marks them done; the same gates (tests, review, security) then check their work."""
    lanes = set(intake.human_lanes)
    if not lanes:
        return
    for node in nodes:
        if node.handler == "agent" and node.params.get("playbook") == "build" and node.lane in lanes:
            node.handler = "wait"
            node.params.update({"wait": "human", "assignee": f"{node.lane} team",
                                "estimate_h": node.params.get("estimate_h", 4.0) * 4})
            node.title = f"👤 {node.title}"[:220]


CI_TEMPLATES = {"azure": ("azure-pipelines.yml", "ci-azure-pipelines.yml"), "gitlab": (".gitlab-ci.yml", "ci-gitlab.yml"),
                "jenkins": ("Jenkinsfile", "ci-jenkins.groovy"), "bitbucket": ("bitbucket-pipelines.yml", "ci-bitbucket.yml")}
KUBERNETES_TARGETS = {"aks", "eks", "gke", "openshift"}


def platform_templates(nodes: list[NodeSpec], org: dict[str, Any], deploy_target: str) -> None:
    """The infra task gets the company's CI system and, on Kubernetes, the Helm chart guide."""
    ci = str((org.get("standards") or {}).get("ci", "github")).lower()
    for node in nodes:
        if playbook_id(node) not in ("T11",) and node.key != "w3.infra":
            continue
        extra = dict(node.params.get("extra_templates") or {})
        if ci in CI_TEMPLATES:
            target, name = CI_TEMPLATES[ci]
            extra[target] = name
            node.instructions += (f"\n\nThe company uses {ci} for CI: write {target} (not GitHub Actions workflows), "
                                  "with the same lint, test and security steps.")
        if deploy_target in KUBERNETES_TARGETS:
            extra["deploy/helm/README.md"] = "helm-chart.md"
            node.instructions += "\n\nThe target is Kubernetes: write the Helm chart in deploy/helm/<product>/."
        if extra:
            node.params["extra_templates"] = extra


def schedule_hints(nodes: list[NodeSpec]) -> None:
    """Estimates for the critical path, and named locks for work that must never run twice at once."""
    for node in nodes:
        p = node.params
        if node.handler == "agent":
            p.setdefault("estimate_h", TIER_HOURS.get(node.tier, 1.0))
        elif node.handler == "gate":
            p.setdefault("estimate_h", 0.25 if node.check in ("test_suite", "security_scan", "dast", "perf") else 0.1)
        locks = set(p.get("locks") or [])
        if p.get("playbook") == "build" and p.get("lane"):
            locks.add(f"write:{p['lane']}")  # tasks in one lane write the same tree: one at a time
        if node.check == "merge":
            locks.add("merge")  # merges are serialized
        if p.get("environment") and (node.handler == "agent" or node.check in ("infra_verify", "infra_gone")):
            locks.add(f"deploy:{p['environment']}")  # one deployment per environment at a time
        if locks:
            p["locks"] = sorted(locks)


def overlapping_packages(nodes: list[NodeSpec]) -> list[str]:
    """Work packages that could run at the same time and write the same files, without a shared lock."""
    from ..runner.engine import globs_overlap

    by_key = {n.key: n for n in nodes}
    ancestors: dict[str, set[str]] = {}

    def anc(key: str) -> set[str]:
        if key not in ancestors:
            ancestors[key] = set()
            for d in by_key[key].depends_on:
                ancestors[key] |= {d} | anc(d)
        return ancestors[key]

    writers = [n for n in nodes if n.handler == "agent" and n.owns]
    clashes = []
    for i, a in enumerate(writers):
        for b in writers[i + 1:]:
            if a.key in anc(b.key) or b.key in anc(a.key):
                continue
            if set(a.params.get("locks") or []) & set(b.params.get("locks") or []):
                continue
            if globs_overlap(a.owns, b.owns):
                clashes.append(f"{a.key} and {b.key} both write {sorted(set(a.owns) | set(b.owns))[:3]}")
    return clashes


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
    clashes = overlapping_packages(nodes)
    if clashes:
        raise ValueError("Work packages overlap (they could write the same files at the same time): "
                         + "; ".join(clashes[:5]))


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


# ---------------------------------------------------------------------------- playbooks (architecture.md §4.8)

KEY_PLAYBOOK = {
    "w0.reproduce": "CR-reproduce", "w0.clarify": "CR-clarify", "w1.delta": "CR-delta", "w1.impact": "CR-impact",
    "w0.stack": "AD-stack", "w0.coverage": "AD-coverage", "w1.reverse": "AD-reverse-prd", "w1.api": "AD-reverse-api",
    "w1.schema": "AD-reverse-schema", "w1.characterize": "AD-characterize", "w1.gap": "AD-gap-plan",
    "w6.evidence": "AD-evidence", "w3.infra": "T11", "w5.perf": "T18", "o.rollback": "OP-rollback",
    "o.destroy": "OP-destroy",
}


def playbook_id(node: NodeSpec) -> str | None:
    if node.params.get("playbook"):
        return str(node.params["playbook"])
    if node.key in KEY_PLAYBOOK:
        return KEY_PLAYBOOK[node.key]
    if node.key.startswith(("w5.deploy.", "t17.deploy.")):
        return "T17"
    return None


def apply_playbooks(nodes: list[NodeSpec], org: dict[str, Any] | None, values: dict[str, str],
                    lessons: list[dict[str, Any]] | None = None) -> None:
    """Replace each agent's one-line instructions with its playbook. The one-liner stays as 'This run' context."""
    from .. import playbooks

    lib = playbooks.library(org)
    if not lib.playbooks:
        return
    for node in nodes:
        if node.handler != "agent":
            continue
        pid = playbook_id(node)
        doc = lib.playbooks.get(pid or "")
        if doc is None:
            continue
        features = node.params.get("features") or []
        local = {**values, "lane": str(node.params.get("lane") or node.lane),
                 "scope": ", ".join(features) if features else "all features in the PRD",
                 "verb": str(node.params.get("verb") or "Build"),
                 "environment": str(node.params.get("environment") or values.get("environment", ""))}
        out = playbooks.render(lib, doc, node.instructions, local, node.role)
        node.instructions = out.instructions
        for target, name in (node.params.get("extra_templates") or {}).items():
            tpl = lib.templates.get(name)
            if tpl is not None:  # chosen by the Org Profile / deploy target (CI system, Helm chart)
                lang = "yaml" if name.endswith((".yml", ".yaml")) else "markdown"
                node.instructions += (f"\n\n## Template for `{target}`\nFollow this structure and replace every "
                                      f"<placeholder>.\n\n```{lang}\n{playbooks.fill(tpl.body, local)}\n```")
        if out.role:
            node.role = out.role
        if out.sections:
            node.params["sections"] = {**(node.params.get("sections") or {}), **out.sections}
        routed = ((org or {}).get("models") or {}).get("routing", {}).get(doc.id)
        if routed in ("frontier", "standard", "cheap"):  # Org Profile model routing per playbook
            node.tier = routed
        node.params.update({"playbook": doc.id, "playbook_source": doc.source, "done_when": out.done_when,
                            "exit_verification": out.exit_verification, "reads": out.reads,
                            "playbook_version": playbooks.fingerprint(doc)})
        _apply_lessons(node, doc.id, lessons or [], org)


def _apply_lessons(node: NodeSpec, playbook: str, lessons: list[dict[str, Any]], org: dict[str, Any] | None) -> None:
    """Active lessons from earlier projects that concern this playbook (governance.md §4.3)."""
    limit = int(((org or {}).get("lessons") or {}).get("max_per_task", 8))
    fitting = [x for x in lessons if playbook in (x.get("playbooks") or [])][:limit]
    if not fitting:
        return
    lines = "\n".join(f"- **{x['ref']}** (seen {x['occurrences']}×): {x['guidance']}" for x in fitting)
    node.instructions += ("\n\n## Lessons from earlier projects (do not repeat these)\nEach of these went wrong in an "
                          "earlier project and cost a loop or a review round. Build them in from the start; if one "
                          "does not apply to this product, say so in your summary.\n" + lines)
    node.params["lessons"] = [x["ref"] for x in fitting]


def attach_review_guides(nodes: list[NodeSpec], org: dict[str, Any] | None) -> None:
    """Give every human approval its checklist, so a reviewer knows what to check (enterprise.md §6)."""
    from .. import playbooks

    lib = playbooks.library(org)
    by_key = {n.key: n for n in nodes}
    for node in nodes:
        if node.handler != "approval" or not (guide := playbooks.guide_params(lib, node.key)):
            continue
        task = by_key.get(node.key[2:]) if node.key.startswith("s.") else None
        if task is not None and task.params.get("done_when"):  # L0 sign-off: check the task's own definition of done
            guide["checklist"] = [*guide["checklist"], *task.params["done_when"]]
        node.params["review_guide"] = guide

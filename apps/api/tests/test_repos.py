"""Existing repos, multi-repo programmes and the supported matrix (docs/specs/repos.md)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from specloom import githost, programmes, repos
from specloom.graph import compile_graph
from specloom.intake import Intake
from specloom.packs import get_cloud, get_guardrails, get_org_profile, get_stack
from specloom.runner.gates import GateContext, _scan, run_gate


@pytest.mark.parametrize(("url", "host", "owner", "repo"), [
    ("https://github.com/acme/shop.git", "github", "acme", "shop"),
    ("git@github.com:acme/shop.git", "github", "acme", "shop"),
    ("https://gitlab.com/acme/platform/shop", "gitlab", "acme/platform", "shop"),
    ("https://dev.azure.com/acme/Core/_git/ledger", "azure", "acme/Core", "ledger"),
    ("https://acme.visualstudio.com/Core/_git/ledger", "azure", "acme/Core", "ledger"),
])
def test_remote_parsing(url, host, owner, repo):
    r = githost.parse_remote(url)
    assert (r.host, r.owner, r.repo) == (host, owner, repo)


def test_pull_request_payload_per_host():
    gh = githost.pr_request(githost.parse_remote("https://github.com/acme/shop"), "feature/cr-001", "main", "T", "B")
    assert gh[0] == "https://api.github.com/repos/acme/shop/pulls" and gh[1]["head"] == "feature/cr-001"
    gl = githost.pr_request(githost.parse_remote("https://gitlab.com/acme/shop"), "b", "main", "T", "B")
    assert gl[0].endswith("/projects/acme%2Fshop/merge_requests") and gl[1]["source_branch"] == "b"
    az = githost.pr_request(githost.parse_remote("https://dev.azure.com/acme/Core/_git/ledger"), "b", "main", "T", "B")
    assert "/acme/Core/_apis/git/repositories/ledger/pullrequests" in az[0]
    assert az[1]["sourceRefName"] == "refs/heads/b"
    with pytest.raises(githost.HostError):
        githost.parse_remote("http://github.com/acme/shop")


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "legacy"
    (root / "frontend").mkdir(parents=True)
    (root / "frontend" / "package.json").write_text(json.dumps({"scripts": {"lint": "eslint .", "test": "jest"},
                                                                "dependencies": {"@angular/core": "1"}}))
    (root / "service").mkdir()
    (root / "service" / "pom.xml").write_text("<project/>")
    (root / "service" / "src" / "main" / "java" / "acme").mkdir(parents=True)
    for i in range(35):
        (root / "service" / "src" / "main" / "java" / "acme" / f"Thing{i}.java").write_text(f"class Thing{i} {{}}")
    (root / "service" / "src" / "main" / "java" / "acme" / "PaymentRefundService.java").write_text(
        "public class PaymentRefundService {\n    public void refundPayment(Payment p) {\n    }\n}\n")
    (root / ".github").mkdir()
    (root / ".github" / "CODEOWNERS").write_text("* @acme/platform\n/service/ @acme/payments\n*.md @acme/docs\n")
    (root / "CONTRIBUTING.md").write_text("Branches are named bugfix/<ticket>.")
    return root


def test_conventions_follow_the_repo(tmp_path: Path):
    found = repos.conventions(_repo(tmp_path))
    assert found["lanes"]["web"]["test"] == "cd frontend && npm test"
    assert found["lanes"]["java"]["test"] == "cd service && mvn -q test"
    assert found["branch_prefix"] == "bugfix/"
    stack = repos.stack_from_repo(_repo(tmp_path / "b"), get_stack("standard"))
    assert set(stack["lanes"]) == {"web", "java", "docs"} and stack["lanes"]["java"]["owns"] == ["service/**"]


def test_codeowners_last_match_wins(tmp_path: Path):
    rules = repos.codeowners(_repo(tmp_path))
    owners = repos.owners_for(rules, ["service/src/Pay.java", "frontend/app.ts", "README.md"])
    assert owners == {"@acme/payments": ["service/src/Pay.java"], "@acme/platform": ["frontend/app.ts"],
                      "@acme/docs": ["README.md"]}


def test_code_index_ranks_relevant_files(tmp_path: Path):
    idx = repos.index(_repo(tmp_path))
    hits = repos.relevant(idx, "Fix refund of a payment when the card is declined", k=3)
    assert hits[0]["path"].endswith("PaymentRefundService.java")
    assert "refundPayment" in hits[0]["symbols"]


MANIFEST = {
    "name": "payments",
    "repos": [{"name": "web", "url": "https://gitlab.com/acme/web"},
              {"name": "checkout", "url": "https://github.com/acme/checkout", "contract": "openapi.yaml"},
              {"name": "ledger", "url": "https://dev.azure.com/acme/core/_git/ledger", "contract": "openapi.yaml"}],
    "uses": [{"consumer": "web", "provider": "checkout", "operations": ["createOrder"]},
             {"consumer": "checkout", "provider": "ledger", "operations": ["postEntry"]}],
}


def test_programme_contracts_impact_and_order():
    assert programmes.validate(MANIFEST) == []
    assert programmes.order(MANIFEST) == ["ledger", "checkout", "web"]
    ledger = "paths:\n  /entries:\n    post: {operationId: postEntry}\n"
    checkout = "paths:\n  /orders:\n    post: {operationId: placeOrder}\n"  # renamed: breaks the web repo
    problems = programmes.check(MANIFEST, {"ledger": ledger, "checkout": checkout})
    assert problems == ["web calls checkout.createOrder, which the contract no longer has"]
    impact = programmes.impact(MANIFEST, "ledger", ["postEntry"])
    assert impact["affected"] == {"checkout": ["postEntry"], "web": ["createOrder"]}
    assert impact["order"] == ["ledger", "checkout", "web"]
    cyclic = {**MANIFEST, "uses": [*MANIFEST["uses"], {"consumer": "ledger", "provider": "web", "operations": ["x"]}]}
    assert "cycle" in " ".join(programmes.validate(cyclic))


def _compile(**fields):
    intake = Intake(**{"name": "Shop", "description": "Customers can request refunds for card payments online.",
                       "harness": "simulated", **fields})
    org = get_org_profile("default")
    return {n.key: n for n in compile_graph(intake, get_stack("standard"), org, change_id="cr-007",
                                            guardrails=get_guardrails("default-secure"),
                                            cloud=get_cloud(intake.deploy_target))}


def test_change_request_delivered_as_pull_request_with_owners():
    nodes = _compile(door="change", target_product="https://github.com/acme/shop", change_type="feature",
                     deliver_as="pull_request", cr_ref="CR-007", programme="payments")
    assert "g.pr" in nodes and "g.merge" not in nodes and "g.done" not in nodes
    assert nodes["g.pr"].depends_on == ["a.merge"]  # a feature waits for the merge approval
    assert {"g.test_integrity", "g.regression", "g.cross_contracts"} <= set(nodes["a.merge"].depends_on)
    assert "g.owners" in nodes and "g.owners" in nodes["a.cr"].depends_on


def test_modernisation_uses_its_playbook_and_characterizes_first():
    nodes = _compile(door="change", target_product="legacy", change_type="modernize", modernize_to="java21",
                     cr_ref="CR-008")
    builds = [n for n in nodes.values() if n.key.startswith("w3.")]
    assert builds and all(n.params["playbook"] == "MOD-java21" for n in builds)
    assert "w0.characterize" in nodes and "Java 21" in builds[0].instructions


def test_adopt_in_place_never_rebuilds():
    nodes = _compile(door="adopt", source_git_url="https://github.com/acme/legacy", adopt_mode="in_place")
    assert {"w1.characterize", "w1.gap", "g.tests", "g.pr"} <= set(nodes)
    assert not any(k.startswith("w3.") for k in nodes)


def test_kubernetes_target_and_company_ci_reach_the_infra_task():
    org = {**get_org_profile("default"), "standards": {**get_org_profile("default").get("standards", {}),
                                                       "ci": "gitlab"}}
    intake = Intake(name="Shop", description="Customers browse products and pay by card online.", door="new",
                    deploy_target="aks", harness="simulated")
    nodes = {n.key: n for n in compile_graph(intake, get_stack("java-spring"), org, guardrails=get_guardrails(
        "enterprise-azure"), cloud=get_cloud("aks"))}
    t11 = nodes["t11.iac"]
    assert "Template for `.gitlab-ci.yml`" in t11.instructions and "deploy/helm" in t11.instructions
    assert get_cloud("eks")["provider"] == "aws" and get_stack("node-nestjs")["lanes"]["backend"]["test"]


def test_azure_policy_rules_only_apply_to_their_files(tmp_path: Path):
    rules = get_guardrails("enterprise-azure")["policy_rules"]
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "main.tf").write_text('resource "x" "y" {\n  public_network_access_enabled = true\n}')
    (tmp_path / "notes.txt").write_text("public_network_access_enabled = true")
    findings = _scan(tmp_path, rules, [])
    assert findings == ["az-public-network-access: infra/main.tf"]


def test_pull_request_gate_prepares_the_pr_when_simulated(tmp_path: Path):
    ctx = GateContext(product_dir=tmp_path, source_dir=None, params={"pr_title": "CR-007: refunds", "cr": "CR-007"},
                      stack={}, guardrails={}, org={}, simulated=True, branch="feature/cr-007", run_results={})

    async def emit(level, msg):
        return None

    result = asyncio.run(run_gate("pull_request", ctx, emit))
    assert result.ok and (tmp_path / "docs/governance/pull-request.md").read_text().startswith("# CR-007: refunds")

"""packs/core-rules.yaml stays in sync with the constitution, the gates and the prompt (the core-rules sync test)."""

from __future__ import annotations

import re
from pathlib import Path

from specloom.harness.base import constitution_brief, core_rules
from specloom.runner.gates import _GATES

ROOT = Path(__file__).resolve().parents[3]
KNOWN_CHECKS = {"required_sections", "owned_paths", "exit_verification"}


def test_rules_are_unique_and_point_at_real_articles_and_gates():
    rules = core_rules()
    assert len(rules) >= 10
    ids = [r["id"] for r in rules]
    assert len(ids) == len(set(ids))
    articles = set(re.findall(r"^## Article ([IVXL]+)\b", (ROOT / "docs/specs/constitution.md").read_text(), re.M))
    for rule in rules:
        assert rule["article"] in articles, f"{rule['id']} cites Article {rule['article']}, not in the constitution"
        gates = rule.get("enforced_by", {}).get("gates", [])
        checks = rule.get("enforced_by", {}).get("checks", [])
        assert gates or checks, f"{rule['id']} is not enforced by anything"
        assert set(gates) <= set(_GATES), f"{rule['id']} names unknown gates {set(gates) - set(_GATES)}"
        assert set(checks) <= KNOWN_CHECKS, f"{rule['id']} names unknown checks {set(checks) - KNOWN_CHECKS}"


def test_prompt_carries_every_rule_verbatim():
    brief = constitution_brief()
    for rule in core_rules():
        assert " ".join(str(rule["rule"]).split()) in brief


def test_sandbox_guard_reaches_the_agent(isolated_env):
    from types import SimpleNamespace

    from specloom.harness.cli import guard_rules
    from specloom.packs import get_guardrails

    pack = get_guardrails("default-secure")
    builder = SimpleNamespace(guardrails=pack, docker_access=None)
    deployer = SimpleNamespace(guardrails=pack, docker_access=object())
    assert "Bash(git push:*)" in guard_rules(builder) and "Bash(docker:*)" in guard_rules(builder)
    assert "Bash(docker:*)" not in guard_rules(deployer)

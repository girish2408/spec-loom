"""Multi-repo programmes: one product spread over many repositories and services (docs/specs/repos.md §3).

A programme is a manifest, `programmes/<name>.yaml` in the workspace:

    name: payments
    repos:
      - { name: checkout-api, url: https://github.com/acme/checkout-api, contract: docs/spec/contracts/openapi.yaml }
      - { name: ledger-svc,   url: https://dev.azure.com/acme/core/_git/ledger, contract: api/openapi.yaml }
      - { name: web-shop,     url: https://gitlab.com/acme/web-shop }
    uses:                          # consumer -> provider operations it calls (the cross-repo contracts)
      - { consumer: web-shop,     provider: checkout-api, operations: [createOrder, getOrder] }
      - { consumer: checkout-api, provider: ledger-svc,   operations: [postEntry] }

check()   every operation a consumer relies on exists in the provider's OpenAPI contract
impact()  a change to a provider's operations -> which consumer repos must also change (and be tested)
order()   repos in dependency order (providers before consumers) for multi-repo change requests
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from . import workspace

NAME = re.compile(r"^[a-z0-9-]{2,80}$")


class ProgrammeError(Exception):
    pass


def folder() -> Path:
    path = workspace.workspace_root() / "programmes"
    path.mkdir(parents=True, exist_ok=True)
    return path


def validate(manifest: dict[str, Any]) -> list[str]:
    problems = []
    if not NAME.match(str(manifest.get("name", ""))):
        problems.append("name must be lowercase letters, digits and dashes")
    repos = {r.get("name"): r for r in manifest.get("repos") or []}
    if not repos:
        problems.append("a programme needs at least one repo")
    for r in repos.values():
        if not str(r.get("url", "")).startswith(("https://", "git@")):
            problems.append(f"{r.get('name')}: url must be an https or ssh Git URL")
    for use in manifest.get("uses") or []:
        for side in ("consumer", "provider"):
            if use.get(side) not in repos:
                problems.append(f"uses: unknown {side} {use.get(side)}")
    if not problems and _cycle(manifest):
        problems.append("uses: providers and consumers form a cycle")
    return problems


def save(manifest: dict[str, Any]) -> dict[str, Any]:
    problems = validate(manifest)
    if problems:
        raise ProgrammeError("; ".join(problems))
    (folder() / f"{manifest['name']}.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    return manifest


def load(name: str) -> dict[str, Any]:
    if not NAME.match(name):
        raise ProgrammeError("bad programme name")
    path = folder() / f"{name}.yaml"
    if not path.is_file():
        raise ProgrammeError(f"No programme '{name}'")
    return dict(yaml.safe_load(path.read_text("utf-8")) or {})


def listing() -> list[dict[str, Any]]:
    return [dict(yaml.safe_load(p.read_text("utf-8")) or {}) for p in sorted(folder().glob("*.yaml"))]


def _edges(manifest: dict[str, Any]) -> dict[str, set[str]]:
    deps: dict[str, set[str]] = {r["name"]: set() for r in manifest.get("repos") or []}
    for use in manifest.get("uses") or []:
        deps.setdefault(use["consumer"], set()).add(use["provider"])
    return deps


def _cycle(manifest: dict[str, Any]) -> bool:
    try:
        order(manifest)
    except ProgrammeError:
        return True
    return False


def order(manifest: dict[str, Any]) -> list[str]:
    deps = {k: set(v) for k, v in _edges(manifest).items()}
    out: list[str] = []
    while deps:
        ready = sorted(k for k, v in deps.items() if not v - set(out))
        if not ready:
            raise ProgrammeError("cycle between repos")
        for k in ready:
            out.append(k)
            deps.pop(k)
    return out


def operations(contract_text: str) -> set[str]:
    """operationIds (and METHOD /path) from an OpenAPI document."""
    try:
        doc = yaml.safe_load(contract_text) or {}
    except yaml.YAMLError:
        return set()
    ops: set[str] = set()
    for path, methods in (doc.get("paths") or {}).items():
        for method, op in (methods or {}).items():
            if isinstance(op, dict):
                if op.get("operationId"):
                    ops.add(str(op["operationId"]))
                ops.add(f"{method.upper()} {path}")
    return ops


def check(manifest: dict[str, Any], contracts: dict[str, str]) -> list[str]:
    """contracts: repo name -> OpenAPI text. Missing operations break a consumer."""
    problems = []
    for use in manifest.get("uses") or []:
        text = contracts.get(use["provider"])
        if text is None:
            problems.append(f"{use['provider']}: no contract to check {use['consumer']}'s calls against")
            continue
        have = operations(text)
        for op in use.get("operations") or []:
            if op not in have:
                problems.append(f"{use['consumer']} calls {use['provider']}.{op}, which the contract no longer has")
    return problems


def impact(manifest: dict[str, Any], repo: str, changed_ops: list[str] | None = None) -> dict[str, Any]:
    """Which repos a change in `repo` affects: direct consumers of the changed operations, then their consumers."""
    affected: dict[str, list[str]] = {}
    frontier = [(repo, set(changed_ops or []))]
    seen = {repo}
    while frontier:
        provider, ops = frontier.pop()
        for use in manifest.get("uses") or []:
            if use["provider"] != provider or use["consumer"] in seen:
                continue
            hit = sorted(set(use.get("operations") or []) & ops) if ops else list(use.get("operations") or [])
            if hit:
                affected[use["consumer"]] = hit
                seen.add(use["consumer"])
                frontier.append((use["consumer"], set()))  # a consumer change may ripple to its consumers
    ordered = [r for r in order(manifest) if r in affected or r == repo]
    return {"changed": repo, "affected": affected, "order": ordered}


def checkout_dir(name: str, repo: str) -> Path:
    return folder() / name / repo


def sync(name: str) -> dict[str, str]:
    """Clone (or refresh) every repo of the programme, read-only, to check contracts across them."""
    import shutil

    manifest = load(name)
    result = {}
    for r in manifest.get("repos") or []:
        dest = checkout_dir(name, r["name"])
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            workspace.clone(r["url"], dest)
            result[r["name"]] = "cloned"
        except workspace.WorkspaceError as exc:
            result[r["name"]] = f"failed: {exc}"
    return result


def contracts_on_disk(name: str) -> dict[str, str]:
    manifest = load(name)
    out = {}
    for r in manifest.get("repos") or []:
        rel = r.get("contract")
        path = checkout_dir(name, r["name"]) / rel if rel else None
        if path is not None and path.is_file():
            out[r["name"]] = path.read_text("utf-8", errors="replace")
    return out

"""Wait nodes: external dependencies and review windows (docs/specs/governance.md §Waits).

A wait node does not use a parallel slot. It is resolved by evidence, never by assertion:

External dependency (params.wait == "external")
    Something another team or vendor must provide (a DNS record, a firewall rule, an API key, a vendor sandbox).
    - fixed asks: the exact list of what is needed, written to docs/external/<id>.md for the other team
    - contract file: docs/external/<id>.yaml, the values they hand back (URL, account id, secret *name*)
    - checker: each ask has a check that proves "done" — file, env (a secret with that name exists), http (the
      endpoint answers), or manual
    - CONFIRM MANUALLY: a manual check can be confirmed by a person, but it is counted as **unproven** and listed
      in the release evidence
    - exchange log: docs/external/exchange-log.md records every request, answer and check result

Review window (params.wait == "review")
    A human looks at findings and either resolves them or defers them to a later release. A deferral is a ledger
    Deviation, so nothing disappears silently.
"""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from . import governance

EXT_DIR = "docs/external"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _log(product: Path, ask_id: str, line: str) -> None:
    path = product / EXT_DIR / "exchange-log.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("# External dependency exchange log\n\nAppend-only. Every request, answer and check.\n\n",
                        encoding="utf-8")
    with path.open("a", encoding="utf-8") as fh:
        fh.write(f"- {_now()} · **{ask_id}** · {line}\n")


def write_request(product: Path, params: dict[str, Any], title: str) -> None:
    """The request the other team receives: fixed asks + where to put the answers."""
    ask_id = str(params.get("ask_id", "EXT-001"))
    asks = params.get("asks") or []
    request = product / EXT_DIR / f"{ask_id}.md"
    if request.exists():
        return
    request.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# {ask_id}: {title}", "", f"Owner: {params.get('owner', 'the providing team')}  ",
             f"Needed by: {params.get('needed_by', 'before deployment')}", "", "## What we need (fixed asks)", ""]
    for i, ask in enumerate(asks, 1):
        lines.append(f"{i}. **{ask.get('id', f'A{i}')}** — {ask.get('ask', '')}  ")
        lines.append(f"   Proven by: `{ask.get('check', {}).get('kind', 'manual')}` "
                     f"{ask.get('check', {}).get('target', '')}".rstrip())
    lines += ["", "## How to answer", "",
              f"Fill in `{EXT_DIR}/{ask_id}.yaml` (values only — never secrets; give the *name* of the secret in the "
              "vault). SpecLoom checks each ask; anything it cannot prove stays open or is marked unproven."]
    request.write_text("\n".join(lines) + "\n", encoding="utf-8")
    contract = product / EXT_DIR / f"{ask_id}.yaml"
    if not contract.exists():
        contract.write_text(yaml.safe_dump({a.get("id", f"A{i}"): None for i, a in enumerate(asks, 1)},
                                           sort_keys=False), encoding="utf-8")
    _log(product, ask_id, f"requested {len(asks)} item(s) from {params.get('owner', 'the providing team')}")
    from . import integrations

    integrations.emit("external.opened", {"ask_id": ask_id, "title": title, "asks": asks, "product": product.name,
                                          "owner": params.get("owner"), "run_id": params.get("run_id")},
                      str(params.get("tenant") or "default"))


def _check(product: Path, ask: dict[str, Any], answers: dict[str, Any], tenant: str) -> tuple[str, str]:
    """-> (state, detail) with state proven | unproven | open."""
    check = ask.get("check") or {"kind": "manual"}
    kind = check.get("kind", "manual")
    value = answers.get(str(ask.get("id")))
    target = str(check.get("target") or value or "")
    if kind == "file":
        return ("proven", f"{target} exists") if target and (product / target).exists() else ("open", f"{target} missing")
    if kind == "env":
        from . import secrets_store

        names = {str(d.get("name")) for d in secrets_store.listing(tenant)} | set(os.environ)
        return ("proven", f"secret {target} is set") if target in names else ("open", f"secret {target} not set")
    if kind == "http":
        if not target.startswith("https://"):
            return "open", "needs an https URL"
        try:
            req = urllib.request.Request(target, method="GET")  # noqa: S310 - https only (checked above)
            with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310  # nosec B310 - https only
                code = resp.status
        except Exception as exc:  # noqa: BLE001 - any failure means not proven yet
            return "open", f"{target}: {exc}"
        return ("proven", f"{target} answered {code}") if code < 500 else ("open", f"{target} answered {code}")
    # manual: a person can confirm it, but it never counts as proven
    confirmed = (answers.get("_confirmed") or {}).get(str(ask.get("id")))
    return ("unproven", f"confirmed manually by {confirmed}") if confirmed else ("open", "CONFIRM MANUALLY")


def evaluate(product: Path, params: dict[str, Any], tenant: str = "default") -> dict[str, Any]:
    ask_id = str(params.get("ask_id", "EXT-001"))
    contract = product / EXT_DIR / f"{ask_id}.yaml"
    answers: dict[str, Any] = {}
    if contract.is_file():
        answers = yaml.safe_load(contract.read_text("utf-8")) or {}
    answers["_confirmed"] = params.get("confirmed") or {}
    results = []
    for i, ask in enumerate(params.get("asks") or [], 1):
        ask = {"id": f"A{i}", **ask}
        state, detail = _check(product, ask, answers, tenant)
        results.append({"id": ask["id"], "ask": ask.get("ask", ""), "state": state, "detail": detail})
    return {"ask_id": ask_id, "results": results,
            "open": [r["id"] for r in results if r["state"] == "open"],
            "unproven": [r["id"] for r in results if r["state"] == "unproven"],
            "proven": [r["id"] for r in results if r["state"] == "proven"]}


def check(run_id: int, node: Any, ctx: dict[str, Any]) -> tuple[bool, str] | None:
    """None while still waiting; (ok, summary) once the wait is over."""
    params = dict(node.params or {})
    resolution = params.get("resolution")
    if resolution:
        return resolution.get("outcome") != "failed", str(resolution.get("summary", "Resolved"))
    if params.get("wait") != "external":
        return None  # review windows are resolved by a person (API), nothing to poll
    product = Path(ctx["product_dir"])
    write_request(product, {**params, "run_id": run_id, "tenant": ctx.get("tenant", "default")}, node.title)
    status = evaluate(product, params, ctx.get("tenant", "default"))
    previous = params.get("last_check")
    snapshot = json.dumps([r["state"] for r in status["results"]])
    if snapshot != previous:
        _log(product, status["ask_id"], "check: " + ", ".join(f"{r['id']}={r['state']}" for r in status["results"]))
        from .runner.engine import RunManager

        RunManager._merge_params(run_id, node.key, {"last_check": snapshot, "evidence": status})
    if status["open"]:
        return None
    summary = f"{len(status['proven'])} proven"
    if status["unproven"]:
        summary += f", {len(status['unproven'])} confirmed manually (UNPROVEN: {', '.join(status['unproven'])})"
    return True, summary


def resolve(product: Path, run_id: int, node: Any, outcome: str, actor: str, note: str,
            confirm: list[str] | None = None) -> dict[str, Any]:
    """A person resolves a wait: confirm manual asks, resolve/fail a review, or defer it (ledger Deviation)."""
    params = dict(node.params or {})
    if confirm:
        params["confirmed"] = {**(params.get("confirmed") or {}), **{a: actor for a in confirm}}
        if params.get("wait") == "external":
            _log(product, str(params.get("ask_id")), f"{actor} confirmed manually: {', '.join(confirm)} (unproven)")
        return params
    params["resolution"] = {"outcome": outcome, "summary": f"{outcome} by {actor}: {note}".strip(": "),
                            "by": actor, "at": _now()}
    if outcome == "deferred":
        governance.append(str(product), "deviation", f"Deferred: {node.title}",
                          detail={"node": node.key, "reason": note, "by": actor}, status="accepted", actor=actor)
    return params

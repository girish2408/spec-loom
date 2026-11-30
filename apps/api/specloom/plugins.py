"""Plugin interface: extend SpecLoom without forking it (docs/specs/integrations.md §Plugins).

A plugin is a normal Python package that declares entry points:

    [project.entry-points."specloom.gates"]
    my_check = "acme_specloom.gates:license_header"        # async def (ctx: GateContext, emit) -> GateResult

    [project.entry-points."specloom.harnesses"]
    acme-llm = "acme_specloom.harness:AcmeHarness"         # a HarnessAdapter class (id, label, available, run)

    [project.entry-points."specloom.integrations"]
    acme-tickets = "acme_specloom.tickets:sync"             # def (event: OutboxEvent, cfg: dict) -> None

Gates are referenced from graphs and packs by name; integrations are enabled per Org Profile under `integrations:`.
Plugins load once at start-up (`SPECLOOM_PLUGINS=off` disables them). A plugin that fails to load is reported on
/meta and in the log, never silently ignored, and never takes SpecLoom down.
"""

from __future__ import annotations

import logging
import os
from importlib.metadata import entry_points
from typing import Any

log = logging.getLogger("specloom.plugins")
GROUPS = ("specloom.gates", "specloom.harnesses", "specloom.integrations")
LOADED: dict[str, list[str]] = {g: [] for g in GROUPS}
ERRORS: list[str] = []
_done = False


def load() -> dict[str, Any]:
    global _done
    if _done or os.environ.get("SPECLOOM_PLUGINS", "on") == "off":
        return status()
    _done = True
    from . import harness, integrations
    from .runner import gates

    for group in GROUPS:
        for ep in entry_points(group=group):
            try:
                obj = ep.load()
                if group == "specloom.gates":
                    if ep.name in gates._GATES:
                        raise ValueError(f"gate '{ep.name}' already exists (plugins cannot replace built-in gates)")
                    gates._GATES[ep.name] = obj
                elif group == "specloom.harnesses":
                    harness.register(obj())
                else:
                    integrations.SYSTEMS[ep.name] = obj
                LOADED[group].append(f"{ep.name} ({ep.value})")
            except Exception as exc:  # noqa: BLE001 - one bad plugin must not stop the platform
                ERRORS.append(f"{group}:{ep.name}: {exc}")
                log.exception("plugin %s failed to load", ep.name)
    return status()


def status() -> dict[str, Any]:
    return {"loaded": {k: list(v) for k, v in LOADED.items()}, "errors": list(ERRORS)}

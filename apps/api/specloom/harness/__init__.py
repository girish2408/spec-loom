"""Harness registry."""

from __future__ import annotations

from .base import HarnessAdapter, TaskEnvelope, TaskResult, render_prompt
from .cli import ClaudeCodeHarness, CodexHarness
from .generic import GenericHarness
from .simulated import SimulatedHarness

_REGISTRY: dict[str, HarnessAdapter] = {
    h.id: h for h in (SimulatedHarness(), ClaudeCodeHarness(), CodexHarness(), GenericHarness())
}


def get_harness(harness_id: str) -> HarnessAdapter:
    if harness_id not in _REGISTRY:
        raise KeyError(f"Unknown harness: {harness_id}")
    return _REGISTRY[harness_id]


def list_harnesses() -> list[dict[str, object]]:
    out = []
    for h in _REGISTRY.values():
        ok, note = h.available()
        out.append({"id": h.id, "label": h.label, "available": ok, "note": note})
    return out


def register(adapter: HarnessAdapter) -> None:
    """Used by tests and plugins to add an adapter."""
    _REGISTRY[adapter.id] = adapter


__all__ = ["HarnessAdapter", "TaskEnvelope", "TaskResult", "get_harness", "list_harnesses", "register",
           "render_prompt"]

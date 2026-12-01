"""Harness registry."""

from __future__ import annotations

from .base import HarnessAdapter, TaskEnvelope, TaskResult, render_prompt
from .cli import ClaudeCodeHarness, CodexHarness, CopilotHarness, CursorHarness, GeminiHarness
from .generic import GenericHarness
from .simulated import SimulatedHarness

_REGISTRY: dict[str, HarnessAdapter] = {
    h.id: h for h in (SimulatedHarness(), ClaudeCodeHarness(), CodexHarness(), GeminiHarness(), CopilotHarness(),
                      CursorHarness(), GenericHarness())
}


def get_harness(harness_id: str) -> HarnessAdapter:
    if harness_id not in _REGISTRY:
        raise KeyError(f"Unknown harness: {harness_id}")
    return _REGISTRY[harness_id]


def list_harnesses() -> list[dict[str, object]]:
    out = []
    for h in _REGISTRY.values():
        ok, note = h.available()
        from .. import signin

        out.append({"id": h.id, "label": h.label, "available": ok, "note": note,
                    "experimental": bool(getattr(h, "experimental", False)),
                    "signin": signin.status(h.id)["methods"] if h.id in signin.METHODS else []})
    return out


def register(adapter: HarnessAdapter) -> None:
    """Used by tests and plugins to add an adapter."""
    _REGISTRY[adapter.id] = adapter


__all__ = ["HarnessAdapter", "TaskEnvelope", "TaskResult", "get_harness", "list_harnesses", "register",
           "render_prompt"]

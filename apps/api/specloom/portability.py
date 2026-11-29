"""Cloud decided later: the portability catalogue and the scan behind the portability gate (portability.md)."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any

import yaml

from .config import get_settings

CLOUD_NAMES = {"azure": "Azure", "aws": "AWS", "gcp": "Google Cloud", "railway": "Railway"}
ALL_CLOUDS = list(CLOUD_NAMES)
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "coverage"}
MAX_FILE_BYTES = 1_000_000


def catalogue() -> dict[str, Any]:
    path = get_settings().packs_dir / "portability" / "catalogue.yaml"
    if not path.is_file():
        return {"capabilities": [], "adapter_paths": ["**/adapters/**", "infra/**"], "sdk_patterns": {}}
    return yaml.safe_load(path.read_text("utf-8")) or {}


def candidates(intake_candidates: list[str], guardrails: dict[str, Any]) -> list[str]:
    """Clouds still in play: the requester's shortlist, narrowed by a provider the guardrails fix."""
    provider = (guardrails.get("cloud") or {}).get("provider")
    if provider and provider != "any":
        return [provider]
    return [c for c in (intake_candidates or ALL_CLOUDS) if c in CLOUD_NAMES]


def table(clouds: list[str]) -> str:
    """The catalogue as a markdown table for the agents, limited to the candidate clouds."""
    cat = catalogue()
    head = "| Need | Use now (portable) | " + " | ".join(CLOUD_NAMES.get(c, c) for c in clouds) + " | Adapter |"
    sep = "|" + "---|" * (len(clouds) + 3)
    rows = [head, sep]
    for cap in cat.get("capabilities", []):
        cells = [cap.get("need", cap["id"]), cap.get("now", "")]
        cells += [(cap.get("clouds") or {}).get(c, "—") for c in clouds]
        cells.append("yes — behind an interface" if cap.get("adapter") else "no")
        rows.append("| " + " | ".join(str(x) for x in cells) + " |")
    rules = "\n".join(f"- **{cap.get('need')}**: {cap['rule']}" for cap in cat.get("capabilities", []) if cap.get("rule"))
    banned = "; ".join(f"{CLOUD_NAMES.get(c, c)}: {', '.join(v)}" for c, v in (cat.get("proprietary_examples") or {}).items())
    paths = ", ".join(f"`{p}`" for p in cat.get("adapter_paths", []))
    return (
        "\n".join(rows)
        + f"\n\nRules per building block:\n{rules}\n\nDo not use services that exist on only one cloud ({banned}).\n"
        f"Cloud-specific code (SDK imports) is allowed only in {paths}; the portability gate checks this."
    )


def _is_adapter_path(rel: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(rel, p.removeprefix("**/")) for p in patterns)


def scan(product_dir: Path) -> list[str]:
    """Cloud SDK imports outside adapter paths, as 'file:line [cloud] text' findings."""
    cat = catalogue()
    patterns = [(cloud, re.compile(p)) for cloud, items in (cat.get("sdk_patterns") or {}).items() for p in items]
    exts = set(cat.get("source_extensions") or [".py", ".ts", ".tsx", ".js"])
    allowed = list(cat.get("adapter_paths") or [])
    findings: list[str] = []
    for path in sorted(product_dir.rglob("*")):
        if not path.is_file() or path.suffix not in exts or any(part in SKIP_DIRS for part in path.parts):
            continue
        rel = path.relative_to(product_dir).as_posix()
        if _is_adapter_path(rel, allowed) or path.stat().st_size > MAX_FILE_BYTES:
            continue
        for no, line in enumerate(path.read_text("utf-8", errors="replace").splitlines(), start=1):
            for cloud, rx in patterns:
                if rx.search(line):
                    findings.append(f"{rel}:{no} [{cloud}] {line.strip()[:160]}")
                    break
    return findings

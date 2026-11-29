"""Weekly framework health check (docs/specs/evolution.md). Run by .github/workflows/framework-health.yml.

Writes framework-health.md and prints `attention=true|false` for the workflow. Needs GITHUB_TOKEN to look up releases.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("SPECLOOM_PACKS_DIR", str(ROOT / "packs"))
sys.path.insert(0, str(ROOT / "apps" / "api"))

from specloom import evolution  # noqa: E402


def latest_release(repo: str, token: str) -> str | None:
    request = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                     headers={"Authorization": f"Bearer {token}",
                                              "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310  # nosec B310 - fixed https URL
            return str(json.load(response).get("tag_name") or "") or None
    except Exception as exc:  # noqa: BLE001 - one missing release must not stop the report
        print(f"warning: {repo}: {exc}", file=sys.stderr)
        return None


def main() -> int:
    standards = yaml.safe_load((ROOT / "packs" / "standards.yaml").read_text("utf-8")) or {}
    tools = standards.get("tools", [])
    pins: dict[str, str] = {}
    for dockerfile in (ROOT / "apps" / "sandbox" / "Dockerfile", ROOT / "Dockerfile", ROOT / "apps" / "api" / "Dockerfile"):
        pins.update(evolution.pinned_versions(dockerfile.read_text("utf-8")))
    token = os.environ.get("GITHUB_TOKEN", "")
    updates, unchecked = None, []
    if token:
        latest = {}
        for tool in (t for t in tools if t.get("arg")):
            version = latest_release(tool["repo"], token)
            if version:
                latest[tool["repo"]] = version
            else:
                unchecked.append(tool["repo"])
        updates = evolution.tool_updates(tools, pins, latest)
    report = evolution.health_report(updates=updates, unchecked=unchecked)
    (ROOT / "framework-health.md").write_text(report, encoding="utf-8")
    attention = evolution.needs_attention(updates=updates, unchecked=unchecked)
    print(f"attention={'true' if attention else 'false'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

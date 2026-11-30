"""Write docs/guide/api.md from the live OpenAPI schema (run in CI before building the docs site)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))
os.environ.setdefault("SPECLOOM_PACKS_DIR", str(ROOT / "packs"))

from specloom.main import app  # noqa: E402


def main() -> None:
    schema = app.openapi()
    out = ROOT / "docs" / "guide"
    out.mkdir(parents=True, exist_ok=True)
    (out / "openapi.json").write_text(json.dumps(schema, indent=1), encoding="utf-8")
    lines = ["# API reference", "",
             f"SpecLoom API {schema['info']['version']}. Every path is also served under `/api` (the portal and SSO "
             "proxy use that). Authenticate with `Authorization: Bearer <token>`, or through the SSO proxy. "
             "Machine-readable schema: [openapi.json](openapi.json); interactive docs at `/docs` on a running server.",
             ""]
    groups: dict[str, list[str]] = {}
    for path, ops in sorted(schema["paths"].items()):
        group = path.strip("/").split("/")[0] or "root"
        for method, op in ops.items():
            summary = (op.get("summary") or "").strip()
            desc = (op.get("description") or "").strip().splitlines()
            text = desc[0] if desc else summary
            groups.setdefault(group, []).append(f"| `{method.upper()}` | `{path}` | {text} |")
    for group, rows in groups.items():
        lines += [f"## {group}", "", "| Method | Path | What it does |", "|---|---|---|", *rows, ""]
    (out / "api.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"{sum(len(r) for r in groups.values())} operations documented")


if __name__ == "__main__":
    main()

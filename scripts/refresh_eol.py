"""Compare packs/standards.yaml → runtimes with endoflife.date, and optionally update it.

    python scripts/refresh_eol.py            # report differences (markdown); exit 0
    python scripts/refresh_eol.py --write    # also rewrite the cycles in packs/standards.yaml
Used by the weekly Framework health workflow; prints `eol_changes=true|false` to $GITHUB_OUTPUT when set.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import date
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
STANDARDS = ROOT / "packs" / "standards.yaml"
API = "https://endoflife.date/api/{}.json"
MIN_CYCLES = 12  # keep the most recent cycles only


def fetch(product: str) -> dict[str, object]:
    resp = httpx.get(API.format(product), timeout=30, follow_redirects=True)
    resp.raise_for_status()
    out: dict[str, object] = {}
    for row in resp.json()[:MIN_CYCLES]:
        eol = row.get("eol")
        out[str(row["cycle"])] = eol if eol is False else date.fromisoformat(str(eol)) if eol is not True else date.today()
    return out


def main() -> int:
    data = yaml.safe_load(STANDARDS.read_text("utf-8"))
    changes: list[str] = []
    updated: dict[str, dict[str, object]] = {}
    for product, info in (data.get("runtimes") or {}).items():
        if "cycles" not in info:
            continue
        try:
            live = fetch(product)
        except (httpx.HTTPError, ValueError) as exc:
            changes.append(f"- ⚠ {product}: could not fetch ({exc})")
            continue
        have = {str(k): v for k, v in info["cycles"].items()}
        for cycle, eol in live.items():
            if cycle not in have:
                changes.append(f"- {product} {cycle}: new cycle (end of life {eol or 'not set'})")
            elif have[cycle] != eol:
                changes.append(f"- {product} {cycle}: end of life changed {have[cycle]} → {eol}")
        merged = {**have, **live}
        updated[product] = dict(sorted(merged.items(), key=lambda kv: [int(x) for x in re.findall(r"\d+", kv[0])]))
    print("## End-of-life data (endoflife.date)\n")
    print("\n".join(changes) if changes else "- packs/standards.yaml matches endoflife.date")
    if "--write" in sys.argv and updated:
        text = STANDARDS.read_text("utf-8")
        for product, cycles in updated.items():
            body = ", ".join(f'"{c}": {str(v).lower() if v is False else v}' for c, v in cycles.items())
            text = re.sub(rf"(?m)^(  {re.escape(product)}:\s*\{{ cycles: \{{)[^}}]*(\}})", rf"\g<1> {body} \g<2>", text)
        text = re.sub(r"(?m)^runtimes_checked: .*$", f"runtimes_checked: {date.today().isoformat()}", text)
        STANDARDS.write_text(text, encoding="utf-8")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"eol_changes={'true' if changes else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Write docs/guide/support-matrix.md from packs/stacks (run after changing a stack pack; CI checks it is current)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))
os.environ.setdefault("SPECLOOM_PACKS_DIR", str(ROOT / "packs"))

from specloom import stackspec  # noqa: E402
from specloom.packs import list_stacks  # noqa: E402

OUT = ROOT / "docs" / "guide" / "support-matrix.md"


def render() -> str:
    return stackspec.matrix_markdown(stackspec.matrix(list_stacks(), ROOT))


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        if not OUT.is_file() or OUT.read_text("utf-8") != text:
            print("docs/guide/support-matrix.md is out of date: run python scripts/gen_support_matrix.py")
            sys.exit(1)
        print("support matrix is current")
    else:
        OUT.write_text(text, encoding="utf-8")
        print(f"wrote {OUT.relative_to(ROOT)}")

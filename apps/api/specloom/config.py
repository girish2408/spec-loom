"""Runtime configuration, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
BUNDLE_DIR = PACKAGE_DIR / "_bundle"  # filled by scripts/build_python_package.sh (packs, portal, sandbox)


def _repo_root() -> Path | None:
    """The source checkout this module runs from, if any (specloom -> api -> apps -> repo)."""
    here = PACKAGE_DIR
    candidate = here.parents[2] if len(here.parents) > 2 else None
    return candidate if candidate and (candidate / "packs").is_dir() and (candidate / "apps").is_dir() else None


def home_dir() -> Path:
    """Where an installed SpecLoom keeps its database, packs, keys and config (`specloom init`)."""
    return Path(os.environ.get("SPECLOOM_HOME", Path.home() / ".specloom")).expanduser().resolve()


def _default_framework_root() -> Path:
    return _repo_root() or PACKAGE_DIR


def _default_packs(framework_root: Path) -> Path:
    order = (framework_root / "packs", home_dir() / "packs") if _repo_root() else (home_dir() / "packs", BUNDLE_DIR / "packs")
    for candidate in order:
        if (candidate / "org-profiles").is_dir():
            return candidate
    return framework_root / "packs"


@dataclass(frozen=True)
class Settings:
    database_url: str
    framework_root: Path
    packs_dir: Path
    workspace_root: Path
    sources_root: Path | None
    max_parallel: int
    cors_origins: list[str] = field(default_factory=list)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    framework_root = Path(os.environ.get("SPECLOOM_FRAMEWORK_ROOT", _default_framework_root())).resolve()
    installed = _repo_root() is None
    packs_dir = Path(os.environ.get("SPECLOOM_PACKS_DIR") or _default_packs(framework_root)).resolve()
    default_ws = Path.home() / "SpecLoomProjects" if installed else framework_root.parent / "SpecLoomProjects"
    workspace_root = Path(os.environ.get("SPECLOOM_WORKSPACE", default_ws)).expanduser().resolve()
    default_db = f"sqlite:///{home_dir() / 'specloom.db'}" if installed else f"sqlite:///{framework_root / 'specloom.db'}"
    sources_env = os.environ.get("SPECLOOM_SOURCES")
    sources_root = Path(sources_env).expanduser().resolve() if sources_env else None
    origins = os.environ.get("SPECLOOM_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    return Settings(
        database_url=os.environ.get("DATABASE_URL", default_db),
        framework_root=framework_root,
        packs_dir=packs_dir,
        workspace_root=workspace_root,
        sources_root=sources_root,
        max_parallel=max(1, int(os.environ.get("SPECLOOM_MAX_PARALLEL", "4"))),
        cors_origins=[o.strip() for o in origins.split(",") if o.strip()],
    )

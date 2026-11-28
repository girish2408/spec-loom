"""Runtime configuration, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _default_framework_root() -> Path:
    # specloom/config.py -> specloom -> api -> apps -> repo root
    here = Path(__file__).resolve()
    candidate = here.parents[3] if len(here.parents) > 3 else here.parent
    return candidate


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
    packs_dir = Path(os.environ.get("SPECLOOM_PACKS_DIR", framework_root / "packs")).resolve()
    workspace_root = Path(
        os.environ.get("SPECLOOM_WORKSPACE", framework_root.parent / "SpecLoomProjects")
    ).expanduser().resolve()
    sources_env = os.environ.get("SPECLOOM_SOURCES")
    sources_root = Path(sources_env).expanduser().resolve() if sources_env else None
    origins = os.environ.get("SPECLOOM_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    return Settings(
        database_url=os.environ.get("DATABASE_URL", f"sqlite:///{framework_root / 'specloom.db'}"),
        framework_root=framework_root,
        packs_dir=packs_dir,
        workspace_root=workspace_root,
        sources_root=sources_root,
        max_parallel=max(1, int(os.environ.get("SPECLOOM_MAX_PARALLEL", "4"))),
        cors_origins=[o.strip() for o in origins.split(",") if o.strip()],
    )

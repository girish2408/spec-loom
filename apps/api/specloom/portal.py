"""Serve the bundled portal from the API process (pip install: one process, one port).

The portal is the Next.js app exported to static files (scripts/build_python_package.sh). It calls the API at /api,
so in bundled mode every path outside /api (and the few operational endpoints) is a portal page or asset.
"""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path

from starlette.responses import FileResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import BUNDLE_DIR, _repo_root

API_ONLY = ("/api/", "/health", "/metrics", "/docs", "/redoc", "/openapi.json")
DYNAMIC = {"runs": "_"}  # /runs/<id> -> the exported /runs/_ page; the page reads the id from the URL


def portal_dir() -> Path | None:
    configured = os.environ.get("SPECLOOM_PORTAL_DIR")
    if not configured and _repo_root() is not None:
        return None  # source checkout: the portal runs from apps/web (npm run dev / docker compose)
    path = Path(configured).expanduser() if configured else BUNDLE_DIR / "portal"
    return path.resolve() if (path / "index.html").is_file() else None


def resolve(root: Path, url_path: str) -> Path | None:
    rel = url_path.lstrip("/")
    if not rel:
        return root / "index.html"
    parts = rel.split("/")
    if len(parts) >= 2 and parts[0] in DYNAMIC:  # dynamic route, page or its RSC payload (.txt)
        tail = parts[1]
        suffix = ".txt" if tail.endswith(".txt") else ""
        parts = [parts[0], DYNAMIC[parts[0]] + suffix, *parts[2:]]
        rel = "/".join(parts)
    for candidate in (rel, f"{rel}.html", f"{rel.rstrip('/')}/index.html"):
        path = (root / candidate).resolve()
        if root in path.parents and path.is_file():
            return path
    return None


class PortalMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.root = portal_dir()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if (self.root is None or scope["type"] != "http" or scope.get("method") not in ("GET", "HEAD")
                or path.startswith(API_ONLY)):
            await self.app(scope, receive, send)
            return
        target = resolve(self.root, path)
        if target is None:
            missing = self.root / "404.html"
            response = (FileResponse(missing, status_code=404, media_type="text/html") if missing.is_file()
                        else PlainTextResponse("Not found", status_code=404))
        else:
            media = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix == ".txt":
                media = "text/x-component"
            cache = "public, max-age=31536000, immutable" if "/_next/static/" in path else "no-cache"
            response = FileResponse(target, media_type=media, headers={
                "Cache-Control": cache, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN",
                "Referrer-Policy": "strict-origin-when-cross-origin"})
        await response(scope, receive, send)

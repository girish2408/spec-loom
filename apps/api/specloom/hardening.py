"""HTTP hardening: security headers and rate limiting (docs/specs/enterprise.md §2.4)."""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict

HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
]


def csp() -> bytes:
    """connect-src also allows the identity provider (single sign-on token exchange) and any extra origins."""
    from urllib.parse import urlparse

    extra = [o for o in os.environ.get("SPECLOOM_CSP_CONNECT_EXTRA", "").split() if o.startswith("https://")]
    issuer = urlparse(os.environ.get("SPECLOOM_OIDC_ISSUER", ""))
    if issuer.scheme == "https" and issuer.netloc:
        extra.append(f"https://{issuer.netloc}")
    connect = " ".join(["'self'", *dict.fromkeys(extra)])
    return (f"default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' "
            f"'unsafe-inline'; connect-src {connect}; frame-ancestors 'none'; base-uri 'self'; "
            f"form-action 'self'").encode()
HSTS = (b"strict-transport-security", b"max-age=31536000; includeSubDomains")


class SecureHeaders:
    """Adds security headers to every HTTP response; HSTS only when served over HTTPS."""

    def __init__(self, inner) -> None:
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.inner(scope, receive, send)
            return
        https = scope.get("scheme") == "https" or any(
            k == b"x-forwarded-proto" and v == b"https" for k, v in scope.get("headers", []))

        async def wrapped(message):
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message.get("headers", [])}
                extra = [h for h in [*HEADERS, (b"content-security-policy", csp())] if h[0] not in present]
                if https:
                    extra.append(HSTS)
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.inner(scope, receive, wrapped)


class _Buckets:
    """Fixed-window counters per key. In-process; put a gateway limit in front for multi-replica deployments."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.counts: dict[tuple[str, int], int] = defaultdict(int)

    def hit(self, key: str, limit: int, window: int = 60) -> tuple[bool, int]:
        slot = int(time.time() // window)
        with self.lock:
            if len(self.counts) > 50_000:  # drop old windows
                self.counts = defaultdict(int, {k: v for k, v in self.counts.items() if k[1] >= slot - 1})
            self.counts[(key, slot)] += 1
            used = self.counts[(key, slot)]
        return used <= limit, window - int(time.time() % window)


BUCKETS = _Buckets()


def _limits() -> tuple[int, int]:
    return (int(os.environ.get("SPECLOOM_RATE_LIMIT_PER_MIN", "600")),
            int(os.environ.get("SPECLOOM_AUTH_RATE_LIMIT_PER_MIN", "20")))


class RateLimit:
    """Per client IP (and per token): general API limit, and a much lower one for sign-in endpoints."""

    def __init__(self, inner) -> None:
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or os.environ.get("SPECLOOM_RATE_LIMIT") == "off":
            await self.inner(scope, receive, send)
            return
        path = scope.get("path", "")
        general, auth = _limits()
        client = (scope.get("client") or ("?", 0))[0]
        token = next((v[-12:].decode(errors="ignore") for k, v in scope.get("headers", []) if k == b"authorization"), "")
        sensitive = path.startswith(("/auth/", "/api/auth/"))
        key = f"{'auth' if sensitive else 'api'}:{client}:{token}"
        ok, retry = BUCKETS.hit(key, auth if sensitive else general)
        if ok:
            await self.inner(scope, receive, send)
            return
        await send({"type": "http.response.start", "status": 429,
                    "headers": [(b"content-type", b"application/json"), (b"retry-after", str(retry).encode())]})
        await send({"type": "http.response.body", "body": b'{"detail":"Too many requests. Try again shortly."}'})

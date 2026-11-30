"""Native single sign-on with OpenID Connect (Entra ID, Okta, Auth0, Keycloak, Google Workspace…).

SPECLOOM_AUTH=oidc. The portal signs in with Authorization Code + PKCE (a public client: no secret in the browser)
and sends the ID token as a bearer token. The API verifies it against the issuer's published keys (JWKS): signature,
issuer, audience, expiry. Roles come from the token's groups claim through the Org Profile `access:` map, exactly as
in proxy mode. SAML-only identity providers: put a SAML-capable proxy in front and use SPECLOOM_AUTH=proxy.

Settings
    SPECLOOM_OIDC_ISSUER        e.g. https://login.microsoftonline.com/<tenant-id>/v2.0
    SPECLOOM_OIDC_CLIENT_ID     the SPA app registration's client id (also the expected audience)
    SPECLOOM_OIDC_AUDIENCE      optional, if tokens carry a different audience
    SPECLOOM_OIDC_GROUPS_CLAIM  default "groups" (Entra: "groups" or "roles"; Okta: "groups")
    SPECLOOM_OIDC_SCOPES        default "openid email profile"
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx
import jwt

_discovery: dict[str, Any] = {}
_discovered_at = 0.0
_jwks: dict[str, jwt.PyJWKClient] = {}
ALGORITHMS = ["RS256", "RS384", "RS512", "ES256", "ES384", "PS256"]


class OidcError(Exception):
    pass


def issuer() -> str:
    value = os.environ.get("SPECLOOM_OIDC_ISSUER", "").rstrip("/")
    if not value.startswith("https://"):
        raise OidcError("SPECLOOM_OIDC_ISSUER must be an https URL")
    return value


def discovery() -> dict[str, Any]:
    global _discovery, _discovered_at
    if _discovery and time.time() - _discovered_at < 3600:
        return _discovery
    resp = httpx.get(f"{issuer()}/.well-known/openid-configuration", timeout=15)
    resp.raise_for_status()
    data = resp.json()
    if data.get("issuer", "").rstrip("/") != issuer():
        raise OidcError("The discovery document's issuer does not match SPECLOOM_OIDC_ISSUER")
    _discovery, _discovered_at = data, time.time()
    return data


def public_config() -> dict[str, Any]:
    """What the portal needs to start the PKCE flow (no secrets)."""
    d = discovery()
    return {"authorization_endpoint": d["authorization_endpoint"], "token_endpoint": d["token_endpoint"],
            "client_id": os.environ.get("SPECLOOM_OIDC_CLIENT_ID", ""),
            "scopes": os.environ.get("SPECLOOM_OIDC_SCOPES", "openid email profile"),
            "end_session_endpoint": d.get("end_session_endpoint")}


def verify(token: str, key_resolver=None) -> dict[str, Any]:
    """Signature, issuer, audience, expiry. `key_resolver(token) -> key` is injectable for tests."""
    audience = os.environ.get("SPECLOOM_OIDC_AUDIENCE") or os.environ.get("SPECLOOM_OIDC_CLIENT_ID")
    if not audience:
        raise OidcError("SPECLOOM_OIDC_CLIENT_ID is not set")
    if key_resolver is None:
        uri = discovery()["jwks_uri"]
        client = _jwks.setdefault(uri, jwt.PyJWKClient(uri, cache_keys=True, lifespan=3600))
        key = client.get_signing_key_from_jwt(token).key
    else:
        key = key_resolver(token)
    try:
        return dict(jwt.decode(token, key, algorithms=ALGORITHMS, audience=audience, issuer=issuer(), leeway=60,
                               options={"require": ["exp", "iat", "iss", "aud"]}))
    except jwt.PyJWTError as exc:
        raise OidcError(f"Invalid sign-in token: {exc}") from exc


def identity(claims: dict[str, Any]) -> tuple[str, list[str]]:
    email = str(claims.get("email") or claims.get("preferred_username") or claims.get("upn") or "").lower()
    if not email:
        raise OidcError("The sign-in token has no email, preferred_username or upn claim")
    raw = claims.get(os.environ.get("SPECLOOM_OIDC_GROUPS_CLAIM", "groups")) or []
    groups = [str(g) for g in (raw if isinstance(raw, list) else [raw])]
    return email, groups

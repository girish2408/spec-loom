"""Model and cloud keys entered in the portal, stored encrypted (enterprise.md §1, installs without a .env).

Sealed-box encryption: the worker holds the private key (derived from SPECLOOM_SECRET_KEY) and publishes only the
public key. The API encrypts a key the admin types in with that public key and stores the ciphertext, so the
control plane can write keys but can never read them back. The worker decrypts at use time.

    X25519 (ephemeral) → HKDF-SHA256 → AES-256-GCM, with the key's name and tenant as associated data.
"""

from __future__ import annotations

import base64
import hashlib
import os
from datetime import UTC, datetime
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import select

from .db import session_scope
from .models import Secret

INFO = b"specloom-secret-v1"
_loaded: dict[str, str] = {}  # names this process put into os.environ from the store (default tenant)


class SecretError(ValueError):
    pass


# ---------------------------------------------------------------------------- which names may be stored


INTEGRATION_KEYS = (
    "GITHUB_TOKEN", "GITLAB_TOKEN", "AZURE_DEVOPS_PAT", "AZURE_DEVOPS_ORG_URL",  # pull requests, Azure Boards
    "JIRA_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "SERVICENOW_URL", "SERVICENOW_USER", "SERVICENOW_PASSWORD",
    "SONAR_HOST_URL", "SONAR_TOKEN", "SNYK_TOKEN", "CX_BASE_URI", "CX_CLIENT_ID", "CX_CLIENT_SECRET", "CX_TENANT",
    "SLACK_BOT_TOKEN", "SLACK_SIGNING_SECRET",
)


def allowed_names() -> list[str]:
    """Only credentials SpecLoom knows how to scope; never arbitrary environment variables (no PATH, no LD_*)."""
    from . import packs
    from .sandbox import BEDROCK_IAM_ENV, MODEL_ENV

    names = {n for group in MODEL_ENV.values() for n in group} | set(BEDROCK_IAM_ENV)
    names |= {"GENERIC_API_KEY", "GENERIC_BASE_URL", "GENERIC_MODEL", "EXPO_TOKEN"}
    names |= set(INTEGRATION_KEYS)
    for cloud in packs.list_clouds():
        for cred in cloud.get("credentials", []):
            names |= {cred, f"DEPLOY_{cred}"}
    return sorted(names)


# ---------------------------------------------------------------------------- crypto


def _private_key() -> X25519PrivateKey:
    secret = os.environ.get("SPECLOOM_SECRET_KEY")
    if not secret:
        raise SecretError("SPECLOOM_SECRET_KEY is not set on the worker, so keys cannot be stored")
    return X25519PrivateKey.from_private_bytes(hashlib.sha256(secret.encode()).digest())


def public_key_b64() -> str | None:
    """Published by the worker (WorkerStatus) so the API can encrypt without being able to decrypt."""
    try:
        raw = _private_key().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    except SecretError:
        return None
    return base64.b64encode(raw).decode()


def _kdf(shared: bytes) -> bytes:
    return HKDF(algorithm=SHA256(), length=32, salt=None, info=INFO).derive(shared)


def seal(public_b64: str, name: str, tenant: str, value: str) -> str:
    peer = X25519PublicKey.from_public_bytes(base64.b64decode(public_b64))
    eph = X25519PrivateKey.generate()
    key = _kdf(eph.exchange(peer))
    nonce = os.urandom(12)
    aad = f"{tenant}/{name}".encode()
    ct = AESGCM(key).encrypt(nonce, value.encode(), aad)
    eph_raw = eph.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(eph_raw + nonce + ct).decode()


def open_sealed(blob: str, name: str, tenant: str) -> str:
    data = base64.b64decode(blob)
    eph, nonce, ct = data[:32], data[32:44], data[44:]
    key = _kdf(_private_key().exchange(X25519PublicKey.from_public_bytes(eph)))
    return AESGCM(key).decrypt(nonce, ct, f"{tenant}/{name}".encode()).decode()


# ---------------------------------------------------------------------------- store


# Values that are clearly the wrong kind of credential for this name (prefix → what to do instead)
WRONG_PLACE = {
    "ANTHROPIC_API_KEY": ("sk-ant-oat", "This is a Claude subscription token (from `claude setup-token`), not an API key: "
                                        "save it as CLAUDE_CODE_OAUTH_TOKEN instead."),
    "CLAUDE_CODE_OAUTH_TOKEN": ("sk-ant-api", "This is an Anthropic API key, not a subscription token: save it as "
                                              "ANTHROPIC_API_KEY instead."),
}


def put(name: str, value: str, actor: str, public_b64: str, tenant: str = "default") -> None:
    if name not in allowed_names():
        raise SecretError(f"{name} is not a key SpecLoom uses")
    if not value or len(value) > 20_000 or "\n" in value.strip():
        raise SecretError("The value must be a single line")
    wrong = WRONG_PLACE.get(name)
    if wrong and value.strip().startswith(wrong[0]):
        raise SecretError(wrong[1])
    blob = seal(public_b64, name, tenant, value.strip())
    with session_scope() as s:
        row = s.scalar(select(Secret).where(Secret.tenant == tenant, Secret.name == name))
        if row is None:
            row = Secret(tenant=tenant, name=name)
            s.add(row)
        row.ciphertext = blob
        row.hint = f"…{value.strip()[-4:]}" if len(value.strip()) >= 12 else "set"
        row.updated_by = actor
        row.updated_at = datetime.now(UTC)


def delete(name: str, tenant: str = "default") -> bool:
    with session_scope() as s:
        row = s.scalar(select(Secret).where(Secret.tenant == tenant, Secret.name == name))
        if row is None:
            return False
        s.delete(row)
        return True


def listing(tenant: str = "default") -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.scalars(select(Secret).where(Secret.tenant == tenant).order_by(Secret.name))
        return [{"name": r.name, "hint": r.hint, "updated_by": r.updated_by, "updated_at": r.updated_at.isoformat()}
                for r in rows]


def names(tenant: str = "default") -> list[str]:
    return [r["name"] for r in listing(tenant)]


def get(name: str, tenant: str = "default") -> str | None:
    """Worker only: one key, from the configured backend (secret_backends.py) or the sealed store."""
    from . import secret_backends

    if secret_backends.backend() != "sealed":
        return secret_backends.get(name, tenant)
    with session_scope() as s:
        row = s.scalar(select(Secret).where(Secret.tenant == tenant, Secret.name == name))
        blob = row.ciphertext if row else None
    if blob is None:
        return None
    try:
        return open_sealed(blob, name, tenant)
    except Exception:  # noqa: BLE001 - wrong SPECLOOM_SECRET_KEY or tampered row
        return None


def load_into_env() -> list[str]:
    """Worker: expose stored default-tenant keys to readiness checks and scoped sandboxes.

    A variable already set in the real environment wins; keys deleted in the portal disappear again.
    """
    if not os.environ.get("SPECLOOM_SECRET_KEY"):
        return []
    current: dict[str, str] = {}
    for name in names():
        value = get(name)
        if value is not None:
            current[name] = value
    for name in list(_loaded):
        if name not in current and os.environ.get(name) == _loaded[name]:
            os.environ.pop(name, None)
            _loaded.pop(name)
    for name, value in current.items():
        if name not in os.environ or _loaded.get(name) == os.environ.get(name):
            os.environ[name] = value
            _loaded[name] = value
    return sorted(current)

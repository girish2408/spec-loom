"""Where keys live: SpecLoom's sealed store, HashiCorp Vault, Azure Key Vault or AWS Secrets Manager.

SPECLOOM_SECRETS_BACKEND
    sealed               (default) keys entered in Settings → Keys, sealed to the worker (secrets_store.py)
    vault                KV v2 at $VAULT_ADDR, mount $SPECLOOM_VAULT_MOUNT (default "secret"), path
                         specloom/<tenant>/<NAME>, field "value". Auth: VAULT_TOKEN, or AppRole (VAULT_ROLE_ID +
                         VAULT_SECRET_ID), or Kubernetes (VAULT_K8S_ROLE + the pod's service-account token)
    azure-keyvault       $SPECLOOM_KEYVAULT_URL, secret "specloom-<tenant>-<name-with-dashes>". Auth: managed
                         identity / workload identity, or AZURE_CLIENT_ID + AZURE_CLIENT_SECRET + AZURE_TENANT_ID
    aws-secretsmanager   secret "specloom/<tenant>/<NAME>" (string). Auth: the worker's IAM role (pip install
                         spec-loom[aws])

Only the worker reads secrets; values are cached for 5 minutes and never logged.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import httpx

TTL = 300
_cache: dict[tuple[str, str, str], tuple[float, str | None]] = {}
_lock = threading.Lock()
_vault_token: tuple[float, str] | None = None
_azure_token: tuple[float, str] | None = None
_transport: httpx.BaseTransport | None = None  # tests


def backend() -> str:
    value = os.environ.get("SPECLOOM_SECRETS_BACKEND", "sealed").lower()
    if value not in ("sealed", "vault", "azure-keyvault", "aws-secretsmanager"):
        raise RuntimeError(f"Unknown SPECLOOM_SECRETS_BACKEND {value}")
    return value


def _http() -> httpx.Client:
    return httpx.Client(timeout=15, transport=_transport) if _transport else httpx.Client(timeout=15)


def _vault_auth(http: httpx.Client, addr: str) -> str:
    global _vault_token
    if os.environ.get("VAULT_TOKEN"):
        return os.environ["VAULT_TOKEN"]
    if _vault_token and _vault_token[0] > time.time():
        return _vault_token[1]
    if os.environ.get("VAULT_ROLE_ID"):
        body = {"role_id": os.environ["VAULT_ROLE_ID"], "secret_id": os.environ.get("VAULT_SECRET_ID", "")}
        path = "approle"
    elif os.environ.get("VAULT_K8S_ROLE"):
        jwt = Path("/var/run/secrets/kubernetes.io/serviceaccount/token").read_text()
        body, path = {"role": os.environ["VAULT_K8S_ROLE"], "jwt": jwt}, "kubernetes"
    else:
        raise RuntimeError("Vault needs VAULT_TOKEN, AppRole (VAULT_ROLE_ID/VAULT_SECRET_ID) or VAULT_K8S_ROLE")
    resp = http.post(f"{addr}/v1/auth/{path}/login", json=body)
    resp.raise_for_status()
    auth = resp.json()["auth"]
    _vault_token = (time.time() + int(auth.get("lease_duration", 3600)) * 0.8, auth["client_token"])
    return _vault_token[1]


def _vault(name: str, tenant: str) -> str | None:
    addr = os.environ.get("VAULT_ADDR", "").rstrip("/")
    if not addr.startswith("https://") and not os.environ.get("SPECLOOM_VAULT_ALLOW_HTTP"):
        raise RuntimeError("VAULT_ADDR must be https")
    mount = os.environ.get("SPECLOOM_VAULT_MOUNT", "secret")
    with _http() as http:
        token = _vault_auth(http, addr)
        headers = {"X-Vault-Token": token}
        if os.environ.get("VAULT_NAMESPACE"):
            headers["X-Vault-Namespace"] = os.environ["VAULT_NAMESPACE"]
        resp = http.get(f"{addr}/v1/{mount}/data/specloom/{tenant}/{name}", headers=headers)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        value = resp.json().get("data", {}).get("data", {}).get("value")
        return str(value) if value is not None else None


def _azure_auth(http: httpx.Client) -> str:
    global _azure_token
    if _azure_token and _azure_token[0] > time.time():
        return _azure_token[1]
    resource = "https://vault.azure.net"
    if os.environ.get("AZURE_CLIENT_SECRET"):
        resp = http.post(f"https://login.microsoftonline.com/{os.environ['AZURE_TENANT_ID']}/oauth2/v2.0/token",
                         data={"grant_type": "client_credentials", "client_id": os.environ["AZURE_CLIENT_ID"],
                               "client_secret": os.environ["AZURE_CLIENT_SECRET"], "scope": f"{resource}/.default"})
    elif os.environ.get("AZURE_FEDERATED_TOKEN_FILE"):  # AKS workload identity
        assertion = Path(os.environ["AZURE_FEDERATED_TOKEN_FILE"]).read_text().strip()
        resp = http.post(f"https://login.microsoftonline.com/{os.environ['AZURE_TENANT_ID']}/oauth2/v2.0/token",
                         data={"grant_type": "client_credentials", "client_id": os.environ["AZURE_CLIENT_ID"],
                               "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                               "client_assertion": assertion, "scope": f"{resource}/.default"})
    else:  # managed identity (IMDS)
        params = {"api-version": "2018-02-01", "resource": resource}
        if os.environ.get("AZURE_CLIENT_ID"):
            params["client_id"] = os.environ["AZURE_CLIENT_ID"]
        resp = http.get("http://169.254.169.254/metadata/identity/oauth2/token", params=params,
                        headers={"Metadata": "true"})
    resp.raise_for_status()
    data = resp.json()
    _azure_token = (time.time() + int(data.get("expires_in", 3600)) * 0.8, data["access_token"])
    return _azure_token[1]


def _azure(name: str, tenant: str) -> str | None:
    url = os.environ.get("SPECLOOM_KEYVAULT_URL", "").rstrip("/")
    if not url.startswith("https://"):
        raise RuntimeError("SPECLOOM_KEYVAULT_URL must be https://<vault>.vault.azure.net")
    secret = f"specloom-{tenant}-{name}".replace("_", "-").lower()[:127]
    with _http() as http:
        resp = http.get(f"{url}/secrets/{secret}", params={"api-version": "7.4"},
                        headers={"Authorization": f"Bearer {_azure_auth(http)}"})
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return str(resp.json().get("value")) if resp.json().get("value") is not None else None


def _aws(name: str, tenant: str) -> str | None:
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("AWS Secrets Manager needs: pip install 'spec-loom[aws]'") from exc
    client = boto3.client("secretsmanager")
    try:
        return str(client.get_secret_value(SecretId=f"specloom/{tenant}/{name}")["SecretString"])
    except client.exceptions.ResourceNotFoundException:
        return None


READERS = {"vault": _vault, "azure-keyvault": _azure, "aws-secretsmanager": _aws}


def get(name: str, tenant: str = "default") -> str | None:
    kind = backend()
    if kind == "sealed":
        raise LookupError("sealed backend")  # secrets_store handles it
    key = (kind, tenant, name)
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
    value = READERS[kind](name, tenant)
    with _lock:
        _cache[key] = (time.time() + TTL, value)
    return value

"""Git hosts: push a branch and open a pull request on GitHub, GitLab or Azure Repos (docs/specs/repos.md §1).

Tokens come from the tenant's sealed keys or the environment, by host:
    github.com / GitHub Enterprise   GITHUB_TOKEN        (GITHUB_API_URL for Enterprise)
    gitlab.com / self-managed GitLab GITLAB_TOKEN        (GITLAB_API_URL for self-managed)
    dev.azure.com / *.visualstudio   AZURE_DEVOPS_PAT

The token is passed to git as an HTTP header for one command only (never written to .git/config) and never logged.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import workspace


class HostError(Exception):
    pass


@dataclass
class Remote:
    host: str  # github | gitlab | azure
    server: str  # e.g. github.com
    owner: str  # org / group path / azure "org/project"
    repo: str
    url: str

    @property
    def token_name(self) -> str:
        return {"github": "GITHUB_TOKEN", "gitlab": "GITLAB_TOKEN", "azure": "AZURE_DEVOPS_PAT"}[self.host]


def parse_remote(url: str) -> Remote:
    """https://github.com/acme/shop(.git) | git@github.com:acme/shop.git | https://gitlab.com/a/b/c |
    https://dev.azure.com/org/project/_git/repo | https://org.visualstudio.com/project/_git/repo"""
    clean = url.strip().removesuffix(".git").rstrip("/")
    if m := re.match(r"^git@([^:]+):(.+)$", clean):
        server, path = m.group(1), m.group(2)
    else:
        parsed = urllib.parse.urlparse(clean)
        if parsed.scheme != "https" or not parsed.hostname:
            raise HostError(f"Use an https or ssh Git URL (got {url})")
        server, path = parsed.hostname, parsed.path.strip("/")
    if server == "dev.azure.com" or server.endswith(".visualstudio.com"):
        parts = path.split("/")
        if "_git" not in parts:
            raise HostError("Azure Repos URLs look like https://dev.azure.com/<org>/<project>/_git/<repo>")
        i = parts.index("_git")
        org = parts[0] if server == "dev.azure.com" else server.split(".")[0]
        project = parts[i - 1]
        return Remote("azure", server, f"{org}/{project}", parts[i + 1], url)
    owner, _, repo = path.rpartition("/")
    if not owner or not repo:
        raise HostError(f"Cannot read owner/repository from {url}")
    host = "gitlab" if "gitlab" in server or os.environ.get("SPECLOOM_GITLAB_HOSTS", "") and server in \
        os.environ.get("SPECLOOM_GITLAB_HOSTS", "").split(",") else "github"
    return Remote(host, server, owner, repo, url)


def _token(remote: Remote, tenant: str) -> str:
    value = os.environ.get(remote.token_name, "")
    if not value:
        try:
            from . import secrets_store

            value = secrets_store.get(remote.token_name, tenant) or ""
        except Exception:  # noqa: BLE001 - no sealed store configured
            value = ""
    if not value:
        raise HostError(f"Add {remote.token_name} in Settings → Keys to push to {remote.server}")
    return value


def _auth_header(remote: Remote, token: str) -> str:
    user = {"github": "x-access-token", "gitlab": "oauth2", "azure": "pat"}[remote.host]
    return "Authorization: Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()


def push(product: Path, branch: str, remote: Remote, tenant: str = "default") -> None:
    token = _token(remote, tenant)
    https = remote.url if remote.url.startswith("https://") else f"https://{remote.server}/{remote.owner}/{remote.repo}.git"
    result = workspace.git(product, "-c", f"http.extraHeader={_auth_header(remote, token)}", "push", https,
                           f"refs/heads/{branch}:refs/heads/{branch}", check=False, timeout=600)
    if result.returncode != 0:
        message = (result.stderr or result.stdout).replace(token, "***")
        raise HostError(f"git push failed: {message.strip()[:500]}")


def _api(method: str, url: str, token: str, body: dict[str, Any], scheme: str) -> dict[str, Any]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if scheme == "bearer":
        headers["Authorization"] = f"Bearer {token}"
    elif scheme == "gitlab":
        headers["PRIVATE-TOKEN"] = token
    else:
        headers["Authorization"] = "Basic " + base64.b64encode(f":{token}".encode()).decode()
    if not url.startswith("https://"):
        raise HostError("Git host API must be https")
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers,  # noqa: S310 - https only
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310  # nosec B310 - https only
            return dict(json.loads(resp.read() or b"{}"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:400]
        raise HostError(f"{method} {url} -> {exc.code}: {detail}") from exc


def pr_request(remote: Remote, branch: str, base: str, title: str, body: str) -> tuple[str, dict[str, Any], str]:
    """-> (url, payload, auth scheme). Separate from the call so it can be tested without a network."""
    if remote.host == "github":
        api = os.environ.get("GITHUB_API_URL") or (
            "https://api.github.com" if remote.server == "github.com" else f"https://{remote.server}/api/v3")
        return (f"{api}/repos/{remote.owner}/{remote.repo}/pulls",
                {"title": title, "head": branch, "base": base, "body": body, "draft": False}, "bearer")
    if remote.host == "gitlab":
        api = os.environ.get("GITLAB_API_URL") or f"https://{remote.server}/api/v4"
        project = urllib.parse.quote(f"{remote.owner}/{remote.repo}", safe="")
        return (f"{api}/projects/{project}/merge_requests",
                {"title": title, "source_branch": branch, "target_branch": base, "description": body,
                 "remove_source_branch": True}, "gitlab")
    org, project = remote.owner.split("/", 1)
    return (f"https://dev.azure.com/{org}/{urllib.parse.quote(project)}/_apis/git/repositories/{remote.repo}"
            "/pullrequests?api-version=7.1",
            {"sourceRefName": f"refs/heads/{branch}", "targetRefName": f"refs/heads/{base}", "title": title,
             "description": body[:3900]}, "basic")


def open_pull_request(product: Path, remote_url: str, branch: str, base: str, title: str, body: str,
                      tenant: str = "default") -> str:
    remote = parse_remote(remote_url)
    push(product, branch, remote, tenant)
    url, payload, scheme = pr_request(remote, branch, base, title, body)
    data = _api("POST", url, _token(remote, tenant), payload, scheme)
    link = data.get("html_url") or data.get("web_url") or (
        f"https://dev.azure.com/{remote.owner}/_git/{remote.repo}/pullrequest/{data.get('pullRequestId')}"
        if data.get("pullRequestId") else "")
    if not link:
        raise HostError(f"The host did not return a pull request link: {str(data)[:300]}")
    return str(link)


def origin(product: Path) -> str | None:
    result = workspace.git(product, "remote", "get-url", "origin", check=False)
    url = result.stdout.strip()
    return url if result.returncode == 0 and url.startswith(("https://", "git@")) else None


def default_branch(product: Path) -> str:
    head = workspace.git(product, "symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False).stdout.strip()
    return head.split("/", 1)[1] if "/" in head else "main"

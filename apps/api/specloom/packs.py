"""Load stack packs, guardrail packs and Org Profiles from the packs directory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .config import get_settings


class PackError(ValueError):
    pass


def _packs_dir() -> Path:
    return get_settings().packs_dir


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise PackError(f"{path} must contain a mapping")
    return data


def list_stacks() -> list[dict[str, Any]]:
    return [_load_yaml(p) for p in sorted((_packs_dir() / "stacks").glob("*.yaml"))]


def get_stack(stack_id: str) -> dict[str, Any]:
    for stack in list_stacks():
        if stack.get("id") == stack_id:
            return stack
    raise PackError(f"Unknown stack pack: {stack_id}")


def list_guardrails() -> list[dict[str, Any]]:
    root = _packs_dir() / "guardrails"
    return [_load_yaml(p / "pack.yaml") for p in sorted(root.iterdir()) if (p / "pack.yaml").exists()]


def get_guardrails(pack_id: str, _seen: set[str] | None = None) -> dict[str, Any]:
    """Return a guardrail pack with `extends` resolved (child values win) and steering text inlined."""
    seen = _seen or set()
    if pack_id in seen:
        raise PackError(f"Circular guardrail extends: {pack_id}")
    seen.add(pack_id)
    folder = _packs_dir() / "guardrails" / pack_id
    if not (folder / "pack.yaml").exists():
        raise PackError(f"Unknown guardrail pack: {pack_id}")
    pack = _load_yaml(folder / "pack.yaml")
    steering = [
        {"file": rel, "text": (folder / rel).read_text(encoding="utf-8")}
        for rel in pack.get("steering", [])
        if (folder / rel).exists()
    ]
    policy_rules: list[dict[str, Any]] = []
    policy_exclude: list[str] = []
    for policy_file in sorted((folder / "policies").glob("*.yaml")) if (folder / "policies").exists() else []:
        policy = _load_yaml(policy_file)
        policy_rules.extend(policy.get("rules", []))
        policy_exclude.extend(policy.get("exclude", []))
    if parent_id := pack.get("extends"):
        parent = get_guardrails(parent_id, seen)
        merged = _deep_merge(parent, pack)
        merged["steering_docs"] = parent.get("steering_docs", []) + steering
        merged["policy_rules"] = parent.get("policy_rules", []) + policy_rules
        merged["policy_exclude"] = sorted(set(parent.get("policy_exclude", []) + policy_exclude))
        return merged
    pack["steering_docs"] = steering
    pack["policy_rules"] = policy_rules
    pack["policy_exclude"] = policy_exclude
    return pack


def list_org_profiles() -> list[dict[str, Any]]:
    return [_load_yaml(p) for p in sorted((_packs_dir() / "org-profiles").glob("*.yaml"))]


def get_org_profile(profile_id: str, _seen: set[str] | None = None) -> dict[str, Any]:
    """A profile may `extends:` another (per-client profiles on top of the company default); child values win."""
    seen = _seen or set()
    if profile_id in seen:
        raise PackError(f"Org profile inheritance cycle at {profile_id}")
    seen.add(profile_id)
    for profile in list_org_profiles():
        if profile.get("id") == profile_id:
            parent_id = profile.get("extends")
            if parent_id:
                merged = _deep_merge(get_org_profile(str(parent_id), seen), profile)
                merged.pop("extends", None)
                return merged
            return profile
    raise PackError(f"Unknown org profile: {profile_id}")


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


# ---------------------------------------------------------------- cloud packs (deployment targets)


def list_clouds() -> list[dict[str, Any]]:
    folder = _packs_dir() / "clouds"
    return [_load_yaml(p) for p in sorted(folder.glob("*.yaml"))] if folder.exists() else []


def get_cloud(cloud_id: str) -> dict[str, Any]:
    for cloud in list_clouds():
        if cloud.get("id") == cloud_id:
            return cloud
    raise PackError(f"Unknown deployment target: {cloud_id}")


def cloud_readiness(cloud: dict[str, Any]) -> dict[str, Any]:
    """Can SpecLoom deploy to this target right now? Lists exactly what is missing."""
    import os
    import shutil

    missing_env = [v for v in cloud.get("credentials", []) if not (os.environ.get(f"DEPLOY_{v}") or os.environ.get(v))]
    cli = cloud.get("cli")
    in_sandbox_image = os.environ.get("SPECLOOM_SANDBOX", "local") == "docker"  # CLIs live in the sandbox image
    missing_cli = [cli] if cli and not in_sandbox_image and not shutil.which(cli) else []
    ready = not missing_env and not missing_cli
    if ready:
        note = "Ready"
    else:
        parts = []
        if missing_env:
            parts.append("set " + ", ".join(missing_env) + " in .env")
        if missing_cli:
            parts.append(f"install the `{cli}` CLI in the API image (see .env.example build options)")
        note = "Not ready: " + "; ".join(parts)
    return {"id": cloud["id"], "name": cloud.get("name"), "ready": ready, "missing_env": missing_env,
            "missing_cli": missing_cli, "note": note, "default_region": cloud.get("default_region")}

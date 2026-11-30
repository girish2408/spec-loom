"""Playbooks: the markdown that tells every task HOW to do its work.

The graph compiler decides WHERE a task sits (wave, lane, dependencies, owned paths). The playbook library decides
WHAT the agent is told: its role, its steps, the templates for the files it writes, the headings its own loop
checks, and its definition of done. A company changes how SpecLoom works by editing markdown, not Python.

    packs/playbooks/<id>.md       one per task (T00..T19, build, CR-*, AD-*, OP-*)
    packs/templates/<name>.md     skeletons for the documents a product gets (brd.md, adr.md, runbook.md, ...)
    packs/roles/<role>.md         who the agent is (business-analyst, solution-architect, ...)
    packs/review-guides/<id>.md   what a human checks at each approval

An Org Profile can overlay any of these: `playbooks: {overlay: overlays/acme}` makes SpecLoom look in
packs/overlays/acme/{playbooks,templates,roles,review-guides}/ first; files there replace the default with the
same id (or file name, for templates). See docs/specs/architecture.md §4.8.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .config import get_settings

KINDS = ("playbooks", "templates", "roles", "review-guides")
_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)
_VAR = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
ROLE_FALLBACK = {"ios-engineer": "mobile-engineer", "android-engineer": "mobile-engineer"}
MAX_TEMPLATE_CHARS = 6000


class PlaybookError(ValueError):
    pass


@dataclass
class Doc:
    id: str
    title: str
    meta: dict[str, Any]
    body: str
    file: str
    source: str = "default"  # default | overlay

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "file": self.file, "source": self.source,
                "meta": self.meta, "body": self.body}


@dataclass
class Library:
    playbooks: dict[str, Doc] = field(default_factory=dict)
    templates: dict[str, Doc] = field(default_factory=dict)
    roles: dict[str, Doc] = field(default_factory=dict)
    guides: dict[str, Doc] = field(default_factory=dict)

    def role(self, role: str) -> Doc | None:
        return self.roles.get(role) or self.roles.get(ROLE_FALLBACK.get(role, ""))

    def guide_for(self, node_key: str) -> Doc | None:
        for doc in self.guides.values():
            if any(fnmatch.fnmatch(node_key, pat) for pat in doc.meta.get("applies_to", [])):
                return doc
        return None


def parse(path: Path, source: str = "default") -> Doc:
    text = path.read_text(encoding="utf-8")
    match = _FRONT.match(text)
    meta: dict[str, Any] = {}
    body = text
    if match:
        meta = yaml.safe_load(match.group(1)) or {}
        if not isinstance(meta, dict):
            raise PlaybookError(f"{path}: front matter must be a mapping")
        body = match.group(2)
    doc_id = str(meta.get("id") or path.stem)
    title = str(meta.get("title") or doc_id)
    return Doc(id=doc_id, title=title, meta=meta, body=body.strip(), file=path.name, source=source)


def _load_kind(folder: Path, kind: str, source: str) -> dict[str, Doc]:
    out: dict[str, Doc] = {}
    if not folder.is_dir():
        return out
    patterns = ("*.md", "*.yml", "*.yaml") if kind == "templates" else ("*.md",)
    for path in sorted(p for pattern in patterns for p in folder.glob(pattern)):
        doc = parse(path, source)
        out[path.name if kind == "templates" else doc.id] = doc
    return out


def _overlay_root(org: dict[str, Any] | None) -> Path | None:
    rel = ((org or {}).get("playbooks") or {}).get("overlay")
    if not rel:
        return None
    packs = get_settings().packs_dir.resolve()
    root = (packs / str(rel)).resolve()
    if root != packs and packs not in root.parents:
        raise PlaybookError(f"Playbook overlay must live inside the packs folder: {rel}")
    if not root.is_dir():
        raise PlaybookError(f"Playbook overlay folder not found: {rel}")
    return root


def library(org: dict[str, Any] | None = None) -> Library:
    """Default library from packs/, with the Org Profile's overlay (if any) winning by id."""
    packs = get_settings().packs_dir
    overlay = _overlay_root(org)
    parts: dict[str, dict[str, Doc]] = {}
    for kind in KINDS:
        merged = _load_kind(packs / kind, kind, "default")
        if overlay is not None:
            merged.update(_load_kind(overlay / kind, kind, "overlay"))
        parts[kind] = merged
    return Library(playbooks=parts["playbooks"], templates=parts["templates"], roles=parts["roles"],
                   guides=parts["review-guides"])


def fingerprint(doc: Doc) -> str:
    """Version of a playbook as used by a task: sha256 of its file (reproducibility, docs/specs/trust.md)."""
    import hashlib

    return hashlib.sha256((repr(sorted(doc.meta.items())) + doc.body).encode()).hexdigest()[:16]


def fill(text: str, values: dict[str, str]) -> str:
    """Replace {{name}} placeholders with known values; unknown placeholders stay visible."""
    return _VAR.sub(lambda m: str(values.get(m.group(1), m.group(0))), text)


def _fill_any(value: Any, values: dict[str, str]) -> Any:
    if isinstance(value, str):
        return fill(value, values)
    if isinstance(value, list):
        return [_fill_any(v, values) for v in value]
    if isinstance(value, dict):
        return {fill(str(k), values): _fill_any(v, values) for k, v in value.items()}
    return value


@dataclass
class Rendered:
    instructions: str
    role: str | None
    sections: dict[str, list[str]]
    done_when: list[str]
    reads: list[str]
    templates: list[str]
    exit_verification: list[str] = field(default_factory=list)


def render(lib: Library, playbook: Doc, context: str, values: dict[str, str], fallback_role: str) -> Rendered:
    """Build the full task instructions: role, context from the graph, playbook steps, templates, done-when."""
    meta = _fill_any(playbook.meta, values)
    role_id = str(meta.get("role") or fallback_role)
    role = lib.role(role_id)
    reads = [str(r) for r in meta.get("reads", [])]
    done = [str(d) for d in meta.get("done_when", [])]
    templates: dict[str, str] = {str(k): str(v) for k, v in (meta.get("templates") or {}).items()}
    sections = {str(k): [str(h) for h in v] for k, v in (meta.get("required_sections") or {}).items()}

    parts: list[str] = []
    if role:
        parts.append(f"## Your role: {role.title}\n{fill(role.body, values)}")
    if context.strip():
        parts.append(f"## This run\n{context.strip()}")
    parts.append(f"## Playbook ({playbook.id}, {playbook.source}: {playbook.file})\n{fill(playbook.body, values)}")
    if reads:
        parts.append("## Read before you start\n" + "\n".join(f"- {r}" for r in reads))
    for target, name in templates.items():
        tpl = lib.templates.get(name)
        if tpl is None:
            continue
        body = fill(tpl.body, values)[:MAX_TEMPLATE_CHARS]
        lang = "yaml" if name.endswith((".yml", ".yaml")) else "markdown"
        parts.append(f"## Template for `{target}`\nFollow this structure and replace every <placeholder>. Add "
                     f"sections if the product needs them; never drop one.\n\n```{lang}\n{body}\n```")
    if sections:
        lines = [f"- `{path}`: " + ", ".join(f"`{h}`" for h in heads) for path, heads in sections.items()]
        parts.append("## Required headings (your own loop checks these, each with real content)\n" + "\n".join(lines))
    if done:
        parts.append("## Definition of done\n" + "\n".join(f"- [ ] {d}" for d in done))
    checks = [str(c) for c in meta.get("exit_verification", [])]
    if checks:
        parts.append("## Exit verification (SpecLoom runs these after you finish; the task fails if one fails)\n"
                     + "\n".join(f"- `{c}`" for c in checks))
    return Rendered(instructions="\n\n".join(parts), role=role_id, sections=sections, done_when=done, reads=reads,
                    templates=list(templates), exit_verification=checks)


def guide_params(lib: Library, node_key: str) -> dict[str, Any] | None:
    doc = lib.guide_for(node_key)
    if doc is None:
        return None
    return {"id": doc.id, "title": doc.title, "checklist": [str(c) for c in doc.meta.get("checklist", [])],
            "read": [str(r) for r in doc.meta.get("read", [])], "note": doc.body, "source": doc.source}


def catalogue(org: dict[str, Any] | None = None) -> dict[str, list[dict[str, Any]]]:
    lib = library(org)
    return {
        "playbooks": [d.public() for d in lib.playbooks.values()],
        "templates": [d.public() | {"id": name} for name, d in lib.templates.items()],
        "roles": [d.public() for d in lib.roles.values()],
        "review_guides": [d.public() for d in lib.guides.values()],
    }

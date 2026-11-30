"""Feature breakdown: one build task per story and lane, from the frozen PRD (docs/specs/architecture.md §Stories).

When the requirements baseline is frozen, the generic "build lane X for features A, B, C" tasks are replaced by one
task per story and lane:

- the story's acceptance criteria are copied **verbatim** into its task (nobody paraphrases the contract)
- the Story map's "Depends on" column becomes edges between story tasks in the same lane
- every story gets a backend -> frontend edge (web/mobile build against the story's finished API)
- each task carries a **feature context pack**: the feature's text, the story's data objects and the titles of the
  stories it depends on, so the agent does not have to read the whole PRD
- the goal gate (`goal_coverage`) later proves no story was dropped silently
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_STORIES = 60
FRONTEND_LANES = ("web", "mobile", "ios", "android")
STORY_HEAD = re.compile(r"^###\s+(US-\d+)\s*\((F\d+)\)\s*(.*)$")
FEATURE_HEAD = re.compile(r"^###\s+(F\d+)\s*:\s*(.*)$")
STORY_ID = re.compile(r"US-\d+")


@dataclass
class Story:
    id: str
    feature: str
    title: str
    criteria: str
    depends: list[str] = field(default_factory=list)
    data: str = ""


@dataclass
class Prd:
    features: dict[str, tuple[str, str]]  # F01 -> (name, text)
    stories: list[Story]
    data_rows: list[str]


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S | re.I)
    return match.group(1) if match else ""


def parse(text: str) -> Prd:
    features: dict[str, tuple[str, str]] = {}
    current: str | None = None
    for line in _section(text, "Features").splitlines():
        if m := FEATURE_HEAD.match(line.strip()):
            current = m.group(1)
            features[current] = (m.group(2).strip(), "")
        elif current and line.strip():
            name, body = features[current]
            features[current] = (name, (body + "\n" + line).strip())
    stories: dict[str, Story] = {}
    block: Story | None = None
    for line in _section(text, "User stories").splitlines():
        if m := STORY_HEAD.match(line.strip()):
            block = Story(m.group(1), m.group(2), m.group(3).strip(), "")
            stories[block.id] = block
        elif block is not None:
            block.criteria = (block.criteria + "\n" + line).strip("\n")
    for row in _section(text, "Story map").splitlines():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) < 4 or not STORY_ID.fullmatch(cells[0]):
            continue
        story = stories.get(cells[0])
        if story:
            story.depends = [d for d in STORY_ID.findall(cells[2]) if d != story.id]
            story.data = cells[3]
    data_rows = [r for r in _section(text, "Data").splitlines() if r.strip().startswith("|")][2:]
    return Prd(features, list(stories.values()), data_rows)


def context_pack(prd: Prd, story: Story) -> str:
    name, body = prd.features.get(story.feature, (story.feature, ""))
    objects = {o.strip().split("(")[0].strip() for o in story.data.split(",") if o.strip() and o.strip() != "—"}
    rows = [r for r in prd.data_rows if any(o and o in r for o in objects)]
    titles = {s.id: s.title for s in prd.stories}
    lines = [f"### Feature {story.feature}: {name}", body or "(see the PRD)"]
    if story.data:
        lines += ["", f"### Data this story touches: {story.data}", *rows]
    if story.depends:
        lines += ["", "### Builds on (already done before this task)",
                  *[f"- {d}: {titles.get(d, '')}" for d in story.depends]]
    return "\n".join(lines)


def instructions(base: str, prd: Prd, story: Story, lane: str) -> str:
    head = (f"## This task: story {story.id} only, {lane} lane\n"
            f"{story.id} ({story.feature}) {story.title}\n\n"
            "Acceptance criteria (verbatim from the frozen PRD — implement and test every line, change none):\n"
            f"{story.criteria or '(none written — stop and report this; a story without criteria cannot pass)'}\n\n"
            f"## Feature context pack\n{context_pack(prd, story)}\n\n"
            "Other stories have their own tasks: do not build them here. Name your tests after the story id.\n")
    return head + "\n" + base


def expansion(prd: Prd, build_nodes: list[dict[str, Any]], lanes_order: list[str]) -> tuple[list[dict[str, Any]],
                                                                                            dict[str, list[str]]]:
    """New per-story node dicts, and old key -> new keys (for rewriting edges)."""
    by_lane: dict[str, list[dict[str, Any]]] = {}
    for n in build_nodes:
        by_lane.setdefault(n["lane"], []).append(n)
    new: list[dict[str, Any]] = []
    keys: dict[tuple[str, str], str] = {}
    for lane in [x for x in lanes_order if x in by_lane]:
        template = by_lane[lane][0]
        prefix = template["key"].rsplit(".", 1)[0]
        for story in prd.stories:
            keys[(lane, story.id)] = f"{prefix}.{story.id.lower()}"
    old_to_new: dict[str, list[str]] = {}
    for lane in [x for x in lanes_order if x in by_lane]:
        template = by_lane[lane][0]
        base_deps = sorted({d for n in by_lane[lane] for d in n["depends_on"]})
        lane_keys = []
        for story in prd.stories:
            key = keys[(lane, story.id)]
            deps = list(base_deps) + [keys[(lane, d)] for d in story.depends if (lane, d) in keys]
            if lane in FRONTEND_LANES and ("backend", story.id) in keys:
                deps.append(keys[("backend", story.id)])  # backend -> frontend edge per story
            feature = prd.features.get(story.feature, (story.feature, ""))[0]
            params = {**template["params"], "story": story.id, "features": [feature], "criteria": story.criteria,
                      "story_depends": story.depends}
            new.append({**template, "key": key, "depends_on": sorted(set(deps)), "params": params,
                        "title": f"Build {lane} · {story.id} {story.title}"[:220],
                        "instructions": instructions(template["instructions"], prd, story, lane),
                        "status": "pending", "attempts": 0})
            lane_keys.append(key)
        for n in by_lane[lane]:
            old_to_new[n["key"]] = lane_keys
    return new, old_to_new


def rewrite_refs(value: Any, mapping: dict[str, list[str]]) -> Any:
    """Replace old task keys with their replacements in any list of keys (depends_on, fix_targets, fix …)."""
    if isinstance(value, list):
        out: list[Any] = []
        for item in value:
            if isinstance(item, str) and item in mapping:
                out.extend(k for k in mapping[item] if k not in out)
            else:
                replaced = rewrite_refs(item, mapping)
                if replaced not in out:
                    out.append(replaced)
        return out
    if isinstance(value, dict):
        return {k: rewrite_refs(v, mapping) for k, v in value.items()}
    return value


def load(product_dir: Path) -> Prd | None:
    path = product_dir / "docs" / "spec" / "prd.md"
    if not path.is_file():
        return None
    return parse(path.read_text("utf-8"))


def coverage(prd: Prd, nodes: list[Any], deferred_ids: set[str]) -> tuple[list[str], list[str]]:
    """-> (stories built, stories dropped). A story is built when every task for it passed."""
    per: dict[str, list[str]] = {}
    for n in nodes:
        sid = (n.params or {}).get("story")
        if sid:
            per.setdefault(sid, []).append(n.status)
    built, dropped = [], []
    for story in prd.stories:
        states = per.get(story.id)
        if states and all(s == "passed" for s in states):
            built.append(story.id)
        elif story.id in deferred_ids or (states and all(s in ("passed", "deferred") for s in states)):
            built.append(f"{story.id} (deferred)")
        else:
            dropped.append(story.id)
    return built, dropped

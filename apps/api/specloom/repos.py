"""Working in other people's repositories (docs/specs/repos.md).

conventions()  read how this repo is built and tested — its own lint and test commands, layout, default branch,
               branch naming and CI — so changes follow the repo, not SpecLoom's defaults
codeowners()   CODEOWNERS rules; owners_for() maps changed or impacted paths to the people who must review them
index()        a lightweight code index (files, languages, symbols) so each task gets only the relevant files
relevant()     rank files for a task by overlap with its words (BM25-style), cheap enough for 100k-file repos
"""

from __future__ import annotations

import fnmatch
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

SKIP = {".git", "node_modules", ".venv", "venv", "dist", "build", "target", "bin", "obj", ".next", "__pycache__",
        ".gradle", ".idea", "vendor", "coverage"}
LANG = {".py": "python", ".ts": "typescript", ".tsx": "typescript", ".js": "javascript", ".jsx": "javascript",
        ".java": "java", ".kt": "kotlin", ".cs": "csharp", ".go": "go", ".rb": "ruby", ".php": "php",
        ".rs": "rust", ".scala": "scala", ".vue": "vue", ".html": "html", ".sql": "sql"}
SYMBOL = re.compile(
    r"^\s*(?:export\s+)?(?:public\s+|private\s+|protected\s+|internal\s+|static\s+|async\s+|abstract\s+|sealed\s+)*"
    r"(?:def|class|function|interface|enum|struct|record|func|type|module|controller)\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.M)
METHOD = re.compile(r"^\s*(?:public|private|protected|internal)\s+(?:static\s+|async\s+|final\s+|override\s+|virtual\s+)*"
                    r"[\w<>\[\],.?]+\s+([a-zA-Z_]\w*)\s*\(", re.M)  # Java / C# / Kotlin-ish methods
WORD = re.compile(r"[A-Za-z][A-Za-z0-9]{2,}")
MAX_INDEX_FILES = 150_000
MAX_READ_BYTES = 200_000


def _walk(root: Path):
    stack = [root]
    while stack:
        here = stack.pop()
        try:
            entries = list(here.iterdir())
        except OSError:
            continue
        for p in entries:
            if p.is_dir():
                if p.name not in SKIP and not p.name.startswith("."):
                    stack.append(p)
            elif p.is_file():
                yield p


# ---------------------------------------------------------------------------- conventions


def _json(path: Path) -> dict[str, Any]:
    try:
        return dict(json.loads(path.read_text("utf-8")))
    except (OSError, ValueError):
        return {}


def conventions(repo: Path) -> dict[str, Any]:
    """Lanes with the repo's own lint/test commands, detected from its build files (first match per folder)."""
    lanes: dict[str, dict[str, Any]] = {}

    def add(name: str, folder: Path, lint: str | None, test: str | None, kind: str) -> None:
        rel = folder.relative_to(repo).as_posix()
        prefix = "" if rel == "." else f"cd {rel} && "
        owns = ["**"] if rel == "." else [f"{rel}/**"]
        key = name if name not in lanes else f"{name}-{rel.replace('/', '-')}"
        lanes[key] = {"owns": owns, "kind": kind, "path": rel,
                      **({"lint": prefix + lint} if lint else {}), **({"test": prefix + test} if test else {})}

    candidates = [repo, *[p for p in sorted(repo.iterdir()) if p.is_dir() and p.name not in SKIP
                          and not p.name.startswith(".")]] if repo.is_dir() else []
    for sub in list(candidates):
        if sub != repo:
            candidates += [p for p in sorted(sub.iterdir()) if p.is_dir() and p.name not in SKIP
                           and not p.name.startswith(".")][:20]
    for folder in candidates:
        if (folder / "package.json").is_file():
            scripts = _json(folder / "package.json").get("scripts", {}) or {}
            runner = "pnpm" if (folder / "pnpm-lock.yaml").exists() else "yarn" if (folder / "yarn.lock").exists() \
                else "npm"
            kind = "web" if any(d in json.dumps(_json(folder / "package.json")) for d in ('"next"', '"react"',
                                                                                         '"@angular/core"', '"vue"')) \
                else "node"
            add(kind, folder, f"{runner} run lint" if "lint" in scripts else None,
                f"{runner} test" if "test" in scripts else None, kind)
        elif (folder / "pom.xml").is_file():
            add("java", folder, "mvn -q -DskipTests verify", "mvn -q test", "java")
        elif (folder / "build.gradle").is_file() or (folder / "build.gradle.kts").is_file():
            gradle = "./gradlew" if (folder / "gradlew").exists() else "gradle"
            add("java", folder, f"{gradle} check -x test", f"{gradle} test", "java")
        elif list(folder.glob("*.sln")) or list(folder.glob("*.csproj")):
            add("dotnet", folder, "dotnet format --verify-no-changes", "dotnet test", "dotnet")
        elif (folder / "pyproject.toml").is_file() or (folder / "setup.py").is_file():
            text = (folder / "pyproject.toml").read_text("utf-8", errors="ignore") if (folder / "pyproject.toml").is_file() else ""
            add("python", folder, "ruff check ." if "ruff" in text else ("flake8" if "flake8" in text else None),
                "pytest -q", "python")
        elif (folder / "go.mod").is_file():
            add("go", folder, "go vet ./...", "go test ./...", "go")
    makefile = repo / "Makefile"
    if makefile.is_file() and not lanes:
        targets = set(re.findall(r"^([a-z][\w-]*):", makefile.read_text("utf-8", errors="ignore"), re.M))
        add("make", repo, "make lint" if "lint" in targets else None, "make test" if "test" in targets else None,
            "make")
    ci = [name for name, path in (("github", ".github/workflows"), ("gitlab", ".gitlab-ci.yml"),
                                  ("azure", "azure-pipelines.yml"), ("jenkins", "Jenkinsfile")) if (repo / path).exists()]
    branch_prefix = "feature/"
    contributing = repo / "CONTRIBUTING.md"
    if contributing.is_file():
        if m := re.search(r"\b(feat|feature|bugfix|fix|topic)/", contributing.read_text("utf-8", errors="ignore")):
            branch_prefix = m.group(0)
    return {"lanes": lanes, "ci": ci, "branch_prefix": branch_prefix,
            "layout": sorted(p.name for p in repo.iterdir() if p.is_dir() and p.name not in SKIP)[:40]
            if repo.is_dir() else []}


def stack_from_repo(repo: Path, base: dict[str, Any]) -> dict[str, Any]:
    """The company stack pack, with lanes replaced by the repo's own (its commands win)."""
    found = conventions(repo)
    if not found["lanes"]:
        return base
    return {**base, "id": f"{base.get('id', 'stack')}+repo", "lanes": {**found["lanes"], "docs": {"owns": ["docs/**"]}},
            "repo_conventions": {k: v for k, v in found.items() if k != "lanes"}}


# ---------------------------------------------------------------------------- CODEOWNERS


def codeowners(repo: Path) -> list[tuple[str, list[str]]]:
    for rel in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS", ".gitlab/CODEOWNERS"):
        path = repo / rel
        if path.is_file():
            rules = []
            for line in path.read_text("utf-8", errors="ignore").splitlines():
                line = line.split("#", 1)[0].strip()
                if not line or line.startswith("["):  # GitLab sections
                    continue
                pattern, *owners = line.split()
                if owners:
                    rules.append((pattern, owners))
            return rules
    return []


def _matches(pattern: str, path: str) -> bool:
    anchored = pattern.startswith("/")
    pat = pattern.lstrip("/")
    if pat.endswith("/"):
        pat += "**"
    if "/" not in pat.rstrip("*").rstrip("/") and not anchored:  # bare name: anywhere in the tree
        return any(fnmatch.fnmatch(part, pat) for part in path.split("/")) or fnmatch.fnmatch(path, f"**/{pat}")
    if pat.endswith("/**"):
        return path.startswith(pat[:-3]) or fnmatch.fnmatch(path, pat)
    return fnmatch.fnmatch(path, pat) or path.startswith(pat.rstrip("/") + "/")


def owners_for(rules: list[tuple[str, list[str]]], paths: list[str]) -> dict[str, list[str]]:
    """Last matching rule wins (GitHub/GitLab semantics). -> owner -> paths they must review."""
    result: dict[str, list[str]] = {}
    for path in paths:
        owners: list[str] = []
        for pattern, who in rules:
            if _matches(pattern, path):
                owners = who
        for owner in owners:
            result.setdefault(owner, []).append(path)
    return result


# ---------------------------------------------------------------------------- code index


def _tokens(text: str) -> list[str]:
    out = []
    for word in WORD.findall(text):
        parts = re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", word)  # camelCase / PascalCase pieces
        out += [p.lower() for p in parts if len(p) > 2] + [word.lower()]
    return out


def index(repo: Path) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    languages: Counter[str] = Counter()
    for path in _walk(repo):
        if len(files) >= MAX_INDEX_FILES:
            break
        lang = LANG.get(path.suffix.lower())
        if not lang:
            continue
        rel = path.relative_to(repo).as_posix()
        try:
            text = path.read_bytes()[:MAX_READ_BYTES].decode("utf-8", errors="ignore")
        except OSError:
            continue
        symbols = list(dict.fromkeys(SYMBOL.findall(text) + METHOD.findall(text)))[:60]
        terms = Counter(_tokens(rel.replace("/", " ") + " " + " ".join(symbols)))
        files.append({"path": rel, "lang": lang, "lines": text.count("\n") + 1, "symbols": symbols,
                      "terms": dict(terms.most_common(40))})
        languages[lang] += 1
    df: Counter[str] = Counter()
    for f in files:
        df.update(f["terms"].keys())
    return {"files": files, "languages": dict(languages), "df": dict(df), "n": len(files)}


def relevant(idx: dict[str, Any], text: str, k: int = 15) -> list[dict[str, Any]]:
    """Top files for a task description (BM25 over path + symbol terms)."""
    query = set(_tokens(text))
    if not query or not idx.get("files"):
        return []
    n, df = idx["n"], idx["df"]
    avg = sum(sum(f["terms"].values()) for f in idx["files"]) / max(1, n)
    scored = []
    for f in idx["files"]:
        length = sum(f["terms"].values()) or 1
        score = 0.0
        for term in query & f["terms"].keys():
            idf = math.log(1 + (n - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5))
            tf = f["terms"][term]
            score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / avg))
        if score > 0:
            scored.append((score, f))
    scored.sort(key=lambda x: -x[0])
    return [{"path": f["path"], "symbols": f["symbols"][:8], "score": round(s, 2)} for s, f in scored[:k]]


def context_block(idx: dict[str, Any], text: str, k: int = 15) -> str:
    hits = relevant(idx, text, k)
    if not hits:
        return ""
    lines = ["## Relevant files (from the code index — start here, read others only if needed)"]
    lines += [f"- `{h['path']}`" + (f" — {', '.join(h['symbols'])}" if h["symbols"] else "") for h in hits]
    return "\n".join(lines)

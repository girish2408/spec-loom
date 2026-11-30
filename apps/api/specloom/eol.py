"""End-of-life check (docs/specs/practices.md §4): block runtimes, frameworks and databases past end of life.

Data: packs/standards.yaml → runtimes (endoflife.date products), refreshed weekly by the framework-health workflow.
Detection reads version declarations in the product: .python-version, pyproject requires-python, package.json
engines and dependencies, go.mod, *.csproj TargetFramework, pom.xml / Gradle, composer.json, Gemfile,
.ruby-version, Dockerfile FROM lines and docker-compose images.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from .packs import _packs_dir

SKIP = {".git", "node_modules", "vendor", ".venv", "venv", "target", "dist", "build", ".next"}
IMAGE_PRODUCTS = {"python": "python", "node": "nodejs", "golang": "go", "php": "php", "ruby": "ruby",
                  "postgres": "postgresql", "eclipse-temurin": "eclipse-temurin",
                  "mcr.microsoft.com/dotnet/aspnet": "dotnet", "mcr.microsoft.com/dotnet/sdk": "dotnet",
                  "mcr.microsoft.com/dotnet/runtime": "dotnet"}
NPM_PRODUCTS = {"@angular/core": "angular"}


def data() -> dict[str, Any]:
    path = _packs_dir() / "standards.yaml"
    raw = yaml.safe_load(path.read_text("utf-8")) if path.is_file() else {}
    return {"checked": str((raw or {}).get("runtimes_checked", "")), "source": (raw or {}).get("runtimes_source", ""),
            "runtimes": (raw or {}).get("runtimes") or {}}


def _files(root: Path, names: tuple[str, ...]) -> list[Path]:
    out = []
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if p.is_file() and not any(part in SKIP for part in rel.parts) and len(rel.parts) <= 5 and \
                any(p.name == n or (n.startswith("*") and p.name.endswith(n[1:])) for n in names):
            out.append(p)
    return out


def _cycle(version: str, product: str) -> str:
    """'3.12.4' -> '3.12' (python, php, ruby, dotnet...), '22.3.0' -> '22' (node, postgres, java, angular)."""
    v = version.strip().lstrip("^~>=v ").split()[0]
    parts = re.findall(r"\d+", v)
    if not parts:
        return ""
    major_only = {"nodejs", "postgresql", "eclipse-temurin", "angular", "laravel"}
    if product == "dotnet" and len(parts) == 1:
        return f"{parts[0]}.0"
    return parts[0] if product in major_only or len(parts) == 1 else f"{parts[0]}.{parts[1]}"


def detect(product: Path) -> list[dict[str, str]]:
    """Every runtime / framework version the product declares: [{product, cycle, file}]."""
    found: list[dict[str, str]] = []

    def add(prod: str, version: str, f: Path) -> None:
        cyc = _cycle(version, prod)
        if cyc:
            found.append({"product": prod, "cycle": cyc, "file": f.relative_to(product).as_posix()})

    for f in _files(product, (".python-version",)):
        add("python", f.read_text("utf-8").strip(), f)
    for f in _files(product, ("pyproject.toml",)):
        m = re.search(r'requires-python\s*=\s*"[^\d]*([\d.]+)', f.read_text("utf-8", errors="ignore"))
        if m:
            add("python", m.group(1), f)
        m = re.search(r'["\']django[><=~^ ]+([\d.]+)', f.read_text("utf-8", errors="ignore"), re.I)
        if m:
            add("django", m.group(1), f)
    for f in _files(product, ("requirements.txt",)):
        m = re.search(r"^django==([\d.]+)", f.read_text("utf-8", errors="ignore"), re.I | re.M)
        if m:
            add("django", m.group(1), f)
    for f in _files(product, (".nvmrc", ".node-version")):
        add("nodejs", f.read_text("utf-8").strip(), f)
    for f in _files(product, ("package.json",)):
        try:
            pkg = json.loads(f.read_text("utf-8"))
        except ValueError:
            continue
        node = (pkg.get("engines") or {}).get("node")
        if node:
            add("nodejs", node, f)
        deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
        for dep, prod in NPM_PRODUCTS.items():
            if dep in deps:
                add(prod, str(deps[dep]), f)
    for f in _files(product, ("go.mod",)):
        m = re.search(r"^go\s+([\d.]+)", f.read_text("utf-8"), re.M)
        if m:
            add("go", m.group(1), f)
    for f in _files(product, ("*.csproj",)):
        for tfm in re.findall(r"<TargetFrameworks?>([^<]+)<", f.read_text("utf-8", errors="ignore")):
            for one in tfm.split(";"):
                m = re.match(r"net(\d+\.\d+)", one.strip())
                if m:
                    add("dotnet", m.group(1), f)
    for f in _files(product, ("pom.xml",)):
        text = f.read_text("utf-8", errors="ignore")
        m = re.search(r"<(?:java\.version|maven\.compiler\.release)>(\d+)<", text)
        if m:
            add("eclipse-temurin", m.group(1), f)
        m = re.search(r"spring-boot-starter-parent</artifactId>\s*<version>([\d.]+)", text)
        if m:
            add("spring-boot", m.group(1), f)
    for f in _files(product, ("build.gradle", "build.gradle.kts")):
        text = f.read_text("utf-8", errors="ignore")
        m = re.search(r"(?:languageVersion\.set\(JavaLanguageVersion\.of\(|jvmToolchain\()(\d+)", text)
        if m:
            add("eclipse-temurin", m.group(1), f)
        m = re.search(r'org\.springframework\.boot["\')]*\s*version\s*["\']([\d.]+)', text)
        if m:
            add("spring-boot", m.group(1), f)
    for f in _files(product, ("composer.json",)):
        try:
            req = json.loads(f.read_text("utf-8")).get("require") or {}
        except ValueError:
            continue
        if req.get("php"):
            add("php", str(req["php"]), f)
        if req.get("laravel/framework"):
            add("laravel", str(req["laravel/framework"]), f)
    for f in _files(product, ("Gemfile",)):
        m = re.search(r"""^\s*gem\s+["']rails["']\s*,\s*["'][~>=\s]*([\d.]+)""", f.read_text("utf-8", errors="ignore"), re.M)
        if m:
            add("rails", m.group(1), f)
    for f in _files(product, (".ruby-version",)):
        add("ruby", f.read_text("utf-8").strip().removeprefix("ruby-"), f)
    for f in _files(product, ("Dockerfile", "*.Dockerfile", "docker-compose.yml", "compose.yaml", "compose.yml")):
        text = f.read_text("utf-8", errors="ignore")
        for image, tag in re.findall(r"(?:^FROM\s+|image:\s*[\"']?)([a-z0-9./-]+):([\w.-]+)", text, re.M | re.I):
            name = image.removeprefix("docker.io/").removeprefix("library/")
            image_prod = IMAGE_PRODUCTS.get(name)
            if image_prod and re.match(r"\d", tag):
                add(image_prod, tag, f)
    return found


def check(found: list[dict[str, str]], today: date | None = None) -> list[dict[str, str]]:
    """Problems: past end of life, non-LTS where only LTS is allowed, unsupported by a 'latest N' policy."""
    today = today or date.today()
    runtimes = data()["runtimes"]
    problems = []
    for item in found:
        info = runtimes.get(item["product"]) or {}
        cyc = item["cycle"]
        why = ""
        cycles = {str(k): v for k, v in (info.get("cycles") or {}).items()}
        if cyc in cycles and cycles[cyc] not in (False, None, "false"):
            eol = cycles[cyc]
            eol = eol if isinstance(eol, date) else date.fromisoformat(str(eol))
            if eol <= today:
                newest = max((c for c in cycles if c in [str(x) for x in info.get("lts") or cycles]),
                             key=lambda c: [int(x) for x in re.findall(r"\d+", c)])
                why = f"{item['product']} {cyc} reached end of life on {eol.isoformat()} — move to {newest}"
        elif cycles and _older_than_all(cyc, cycles):
            why = f"{item['product']} {cyc} is older than every supported cycle"
        if not why and info.get("lts") and info.get("lts_only", True) and item["product"] == "eclipse-temurin" \
                and cyc not in [str(x) for x in info["lts"]]:
            why = f"{item['product']} {cyc} is not an LTS release ({', '.join(map(str, info['lts']))} are)"
        if not why and info.get("even_only") and cyc.isdigit() and int(cyc) % 2:
            why = f"{item['product']} {cyc} is an odd (non-LTS) release"
        if not why and info.get("policy") == "latest-two-minors" and info.get("latest"):
            latest = [int(x) for x in str(info["latest"]).split(".")]
            have = [int(x) for x in cyc.split(".")]
            if len(have) == 2 and have[0] == latest[0] and have[1] < latest[1] - 1:
                why = f"{item['product']} {cyc} is unsupported (only the latest two minors are)"
        if why:
            problems.append({**item, "problem": why})
    return problems


def _older_than_all(cyc: str, cycles: dict[str, Any]) -> bool:
    def key(c: str) -> list[int]:
        return [int(x) for x in re.findall(r"\d+", c)]

    try:
        return key(cyc) < min(key(c) for c in cycles)
    except ValueError:
        return False


def check_stack(stack: dict[str, Any], today: date | None = None) -> list[dict[str, str]]:
    """The stack pack's own declared runtimes (toolchain.<layer>.runtime / versions)."""
    from . import stackspec

    found = []
    for layer, spec in stackspec.resolve(stack).items():
        runtime = spec.get("runtime") or {}
        version = (stack.get("toolchain") or {}).get(layer, {}).get("version") or runtime.get("default")
        if runtime.get("eol") and version and re.match(r"\d", str(version)):
            found.append({"product": runtime["eol"], "cycle": _cycle(str(version), runtime["eol"]),
                          "file": f"packs/stacks/{stack.get('id')}.yaml ({layer})"})
        for prod, ver in ((stack.get("toolchain") or {}).get(layer, {}).get("frameworks") or {}).items():
            found.append({"product": prod, "cycle": _cycle(str(ver), prod),
                          "file": f"packs/stacks/{stack.get('id')}.yaml ({layer})"})
    return check(found, today)

"""Reference capture and visual check (docs/specs/reference.md).

Study: open the reference (a system the requester owns or may use) in a headless browser and record only what a
visitor can see — clean room: rendered text, headings, navigation, buttons, form fields, colours, fonts and a
full-page screenshot at three widths. Nothing from the reference's source files is read or copied.
Check: capture the built app the same way and compare it page by page: are the reference's headings, navigation,
actions and form fields there (structure), and does each page look alike at each width (visual)?
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

WIDTHS = {"mobile": 390, "tablet": 768, "desktop": 1366}
MAX_PAGES = 8
CAPTURE_DIR = "docs/spec/reference"
REPORT_MD = "docs/quality/visual-check.md"
REPORT_JSON = "docs/quality/visual-check.json"
STRUCTURE_WEIGHT = 0.7
PASS_SCORE = 0.8

# Runs inside the page: only what is rendered and visible (clean room).
_EXTRACT = r"""
() => {
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const txt = (el) => (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ');
  const pick = (sel, n) => [...document.querySelectorAll(sel)].filter(vis).map(txt).filter(Boolean).slice(0, n);
  const fields = [...document.querySelectorAll('input, select, textarea')].filter(vis).map((el) => {
    const id = el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
    return { type: el.type || el.tagName.toLowerCase(),
             label: ((id && id.innerText) || el.getAttribute('aria-label') || el.placeholder || el.name || '').trim() };
  }).slice(0, 40);
  const body = getComputedStyle(document.body);
  const primary = [...document.querySelectorAll('button, [role=button], a.button, .btn')].filter(vis)[0];
  const ps = primary ? getComputedStyle(primary) : null;
  return {
    title: document.title,
    lang: document.documentElement.lang || '',
    dir: document.documentElement.dir || getComputedStyle(document.documentElement).direction,
    headings: pick('h1, h2, h3', 40),
    nav: pick('nav a, header a, [role=navigation] a', 30),
    actions: pick('button, [role=button], input[type=submit], a.button, .btn', 40),
    links: [...document.querySelectorAll('a[href]')].filter(vis).map((a) => a.href).slice(0, 200),
    fields,
    images: [...document.querySelectorAll('img, svg, picture')].filter(vis).length,
    style: { background: body.backgroundColor, text: body.color, font: body.fontFamily,
             primary_bg: ps ? ps.backgroundColor : null, primary_text: ps ? ps.color : null,
             radius: ps ? ps.borderRadius : null },
  };
}
"""


@dataclass
class Page:
    path: str
    url: str
    model: dict[str, Any]
    shots: dict[str, str]


class BlockedTarget(ValueError):
    pass


def check_target(url: str) -> None:
    """Refuse cloud metadata / link-local addresses always; loopback and private networks only when allowed
    (SPECLOOM_REFERENCE_ALLOW_PRIVATE=1, e.g. modernising an internal system from a worker inside the network)."""
    import ipaddress
    import socket

    host = urlparse(url).hostname or ""
    if not host:
        raise BlockedTarget(f"No host in {url}")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise BlockedTarget(f"Cannot resolve {host}") from exc
    allow_private = os.environ.get("SPECLOOM_REFERENCE_ALLOW_PRIVATE") == "1"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
            raise BlockedTarget(f"{host} resolves to {ip}, which is never allowed as a reference")
        if (ip.is_loopback or ip.is_private) and not allow_private:
            raise BlockedTarget(f"{host} resolves to a private address ({ip}); an admin can allow internal "
                                "references with SPECLOOM_REFERENCE_ALLOW_PRIVATE=1")


def _browser_args() -> dict[str, Any]:
    exe = os.environ.get("SPECLOOM_CHROME") or shutil.which("google-chrome") or shutil.which("chromium") \
        or shutil.which("chromium-browser")
    return {"executable_path": exe} if exe else {}


def _same_site(base: str, link: str) -> bool:
    a, b = urlparse(base), urlparse(link)
    return a.scheme in ("http", "https") and b.scheme in ("http", "https") and a.netloc == b.netloc


def _page_path(url: str) -> str:
    p = urlparse(url)
    path = p.path.rstrip("/") or "/"
    return path + (f"?{p.query}" if p.query else "")


def _slug(path: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", path).strip("-") or "home"


async def capture_site(start: str, out_dir: Path, max_pages: int = MAX_PAGES, paths: list[str] | None = None,
                       timeout_ms: int = 30000) -> list[Page]:
    """Visit the start page and same-site pages it links to (or exactly `paths`), at every width."""
    from playwright.async_api import async_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    pages: list[Page] = []
    queue = [urljoin(start, p) for p in paths] if paths else [start]
    seen: set[str] = set()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, **_browser_args())
        try:
            while queue and len(pages) < max_pages:
                url = queue.pop(0)
                key = _page_path(url)
                if key in seen:
                    continue
                check_target(url)
                seen.add(key)
                shots: dict[str, str] = {}
                model: dict[str, Any] = {}
                status = 0
                for name, width in WIDTHS.items():
                    ctx = await browser.new_context(viewport={"width": width, "height": 900})
                    page = await ctx.new_page()
                    try:
                        response = await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
                        status = response.status if response else status
                    except Exception:  # noqa: BLE001 - slow pages still render; keep what loaded
                        await page.wait_for_timeout(1000)
                    file = out_dir / f"{_slug(key)}.{name}.png"
                    await page.screenshot(path=str(file), full_page=True)
                    shots[name] = file.name
                    if name == "desktop":
                        model = await page.evaluate(_EXTRACT)
                    await ctx.close()
                if status >= 400 and not paths:
                    continue  # a broken link on the reference is not a screen to rebuild
                pages.append(Page(key, url, {**{k: v for k, v in model.items() if k != "links"}, "status": status},
                                  shots))
                if not paths:
                    for link in model.get("links", []):
                        link = link.split("#")[0]
                        if _same_site(start, link) and _page_path(link) not in seen:
                            queue.append(link)
        finally:
            await browser.close()
    return pages


def _brief(pages: list[Page], sources: list[str]) -> str:
    lines = ["# Reference study (clean room)", "",
             "What a visitor can see on the reference, recorded at 390, 768 and 1366 px. Use it to write the "
             "PRD, UX flows and design tokens: every screen below should exist in the new product unless the spec "
             "says it is deliberately different. Do not copy logos, photos or brand names; use the product's own.", "",
             "Sources: " + ", ".join(sources), ""]
    first = pages[0].model.get("style", {}) if pages else {}
    if first:
        lines += ["## Look", f"- Background {first.get('background')}, text {first.get('text')}",
                  f"- Font: {first.get('font')}",
                  f"- Primary action: {first.get('primary_bg')} on {first.get('primary_text')}, radius {first.get('radius')}",
                  ""]
    for p in pages:
        m = p.model
        lines += [f"## Screen `{p.path}` — {m.get('title') or 'untitled'}",
                  f"Screenshots: {', '.join(p.shots.values())}"]
        for label, key in (("Headings", "headings"), ("Navigation", "nav"), ("Actions", "actions")):
            if m.get(key):
                lines.append(f"- {label}: " + " · ".join(m[key][:15]))
        if m.get("fields"):
            lines.append("- Form fields: " + " · ".join(f"{f['label'] or '(no label)'} [{f['type']}]"
                                                        for f in m["fields"][:15]))
        if m.get("dir") == "rtl" or (m.get("lang") or "").startswith(("ar", "he", "fa", "ur")):
            lines.append(f"- Language {m.get('lang')}, direction {m.get('dir')}")
        lines.append("")
    return "\n".join(lines)


async def study(product: Path, urls: list[str], images: Path | None = None) -> dict[str, Any]:
    """Capture every reference URL (and copy reference screenshots) into docs/spec/reference/."""
    out = product / CAPTURE_DIR
    out.mkdir(parents=True, exist_ok=True)
    pages: list[Page] = []
    for url in urls:
        pages += await capture_site(url, out / "screens")
    copied = []
    if images and images.is_dir():
        for f in sorted(images.iterdir()):
            if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and f.stat().st_size < 15_000_000:
                shutil.copy2(f, out / "screens" / f"upload-{f.name}")
                copied.append(f.name)
    data = {"sources": urls, "uploaded": copied,
            "pages": [{"path": p.path, "url": p.url, "model": p.model, "shots": p.shots} for p in pages]}
    (out / "pages.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    brief = _brief(pages, urls + [f"uploaded screenshot {c}" for c in copied])
    if copied:
        brief += "\n## Uploaded screenshots\n" + "\n".join(f"- screens/upload-{c}" for c in copied) + "\n"
    (out / "summary.md").write_text(brief, encoding="utf-8")
    return data


# ---------------------------------------------------------------------------- comparison

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9؀-ۿ]+", " ", s.lower()).strip()


def _covered(want: list[str], have: list[str]) -> tuple[float, list[str]]:
    """Share of the reference's labels found in the build (exact or contained, case/punctuation-insensitive)."""
    want_n = [w for w in dict.fromkeys(_norm(x) for x in want) if w]
    have_n = [_norm(x) for x in have]
    missing = [w for w in want_n if not any(w == h or (len(w) > 3 and (w in h or h in w) and h) for h in have_n)]
    return (1 - len(missing) / len(want_n)) if want_n else 1.0, missing


def visual_similarity(a: Path, b: Path) -> float:
    """1.0 = identical. Both screenshots are cropped to the shorter height, shrunk and compared in greyscale."""
    from PIL import Image, ImageChops, ImageStat

    with Image.open(a) as ia, Image.open(b) as ib:
        h = min(ia.height, ib.height, 4000)
        w = min(ia.width, ib.width)
        size = (96, max(16, int(96 * h / max(w, 1))))
        sa = ia.convert("L").crop((0, 0, w, h)).resize(size)
        sb = ib.convert("L").crop((0, 0, w, h)).resize(size)
        diff = ImageStat.Stat(ImageChops.difference(sa, sb)).mean[0] / 255
        length = min(ia.height, ib.height) / max(ia.height, ib.height)
    return round(max(0.0, 1 - diff * 2.5) * (0.85 + 0.15 * length), 3)


def compare(reference: dict[str, Any], ref_dir: Path, build: list[Page], build_dir: Path,
            threshold: float = PASS_SCORE) -> dict[str, Any]:
    by_path = {p.path: p for p in build}
    rows = []
    for ref in reference["pages"]:
        got = by_path.get(ref["path"])
        if got is not None and int(got.model.get("status") or 200) >= 400:
            rows.append({"path": ref["path"], "score": 0.0, "structure": 0.0, "visual": {}, "missing":
                         [f"screen {ref['path']} is missing in the build (HTTP {got.model['status']})"]})
            continue
        if got is None:
            rows.append({"path": ref["path"], "score": 0.0, "structure": 0.0, "visual": {}, "missing":
                         [f"screen {ref['path']} does not exist in the build"]})
            continue
        missing: list[str] = []
        parts = []
        for key, label in (("headings", "heading"), ("nav", "navigation item"), ("actions", "action")):
            cov, miss = _covered(ref["model"].get(key, []), got.model.get(key, []))
            parts.append(cov)
            missing += [f"{label} “{m}”" for m in miss[:10]]
        ref_fields = [f["label"] for f in ref["model"].get("fields", []) if f.get("label")]
        cov, miss = _covered(ref_fields, [f["label"] for f in got.model.get("fields", [])])
        parts.append(cov)
        missing += [f"form field “{m}”" for m in miss[:10]]
        structure = round(sum(parts) / len(parts), 3)
        visual = {}
        for width, file in ref["shots"].items():
            mine = got.shots.get(width)
            if mine and (ref_dir / file).is_file() and (build_dir / mine).is_file():
                visual[width] = visual_similarity(ref_dir / file, build_dir / mine)
                if visual[width] < 0.6:
                    missing.append(f"looks different at {width} ({WIDTHS[width]} px): similarity {visual[width]}")
        vis = round(sum(visual.values()) / len(visual), 3) if visual else 0.0
        score = round(STRUCTURE_WEIGHT * structure + (1 - STRUCTURE_WEIGHT) * vis, 3)
        rows.append({"path": ref["path"], "score": score, "structure": structure, "visual": visual,
                     "missing": missing})
    overall = round(sum(r["score"] for r in rows) / len(rows), 3) if rows else 1.0
    return {"score": overall, "threshold": threshold, "passed": overall >= threshold and
            all(r["score"] >= threshold - 0.15 for r in rows), "pages": rows}


def report_markdown(result: dict[str, Any], build_url: str) -> str:
    lines = ["# Visual check against the reference", "",
             f"Built app: {build_url} — overall **{round(result['score'] * 100)}%** "
             f"(pass mark {round(result['threshold'] * 100)}%; structure {round(STRUCTURE_WEIGHT * 100)}% of the "
             "score: headings, navigation, actions and form fields; look the rest: screenshots at 390, 768 and "
             "1366 px).", "", "| Screen | Score | Structure | Mobile | Tablet | Desktop |", "|---|---|---|---|---|---|"]
    for r in result["pages"]:
        v = r["visual"]
        lines.append(f"| `{r['path']}` | {round(r['score'] * 100)}% | {round(r['structure'] * 100)}% | "
                     + " | ".join(f"{round(v[w] * 100)}%" if w in v else "—" for w in WIDTHS) + " |")
    todo = [(r["path"], m) for r in result["pages"] for m in r["missing"]]
    lines += ["", "## What doesn't match yet" if todo else "## Everything in the reference is present", ""]
    lines += [f"- `{p}`: {m}" for p, m in todo[:60]]
    return "\n".join(lines) + "\n"


async def check(product: Path, build_url: str, threshold: float = PASS_SCORE) -> dict[str, Any]:
    ref_dir = product / CAPTURE_DIR
    reference = json.loads((ref_dir / "pages.json").read_text("utf-8"))
    out = product / "docs" / "quality" / "visual-check"
    paths = [p["path"] for p in reference["pages"]]
    build = await capture_site(build_url, out, paths=paths) if paths else []
    result = compare(reference, ref_dir / "screens", build, out, threshold)
    (product / REPORT_JSON).write_text(json.dumps(result, indent=2), encoding="utf-8")
    (product / REPORT_MD).write_text(report_markdown(result, build_url), encoding="utf-8")
    return result


def run(coro: Any) -> Any:
    return asyncio.run(coro)

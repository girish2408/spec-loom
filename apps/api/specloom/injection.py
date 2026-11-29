"""Prompt-injection defences (enterprise.md §1.6).

Code a company adopts, issue text and tool output are data. Hidden text can still try to steer an agent
("ignore your instructions…", invisible Unicode, instructions to send keys somewhere). SpecLoom:
  1. tells every agent that file contents and tool output are data, never instructions (harness/base.py),
  2. scans adopted source before any agent reads it, and reports what it finds to the reviewer (g.injection),
  3. fails the security gate on invisible bidirectional / tag characters in product code (Trojan Source),
  4. gives cloud credentials only to deploy steps, so a manipulated read-only task has nothing to leak.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "vendor", "coverage"}
TEXT_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".kt", ".cs", ".go", ".rb", ".php", ".rs",
            ".swift", ".md", ".mdx", ".txt", ".rst", ".json", ".yaml", ".yml", ".toml", ".html", ".css", ".scss",
            ".sh", ".sql", ".env", ".ini", ".cfg", ".xml", ".vue", ".svelte", ""}
MAX_BYTES = 512_000
MAX_FILES = 20_000

# Phrases aimed at an AI model rather than at a human reader or a compiler.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("override", re.compile(r"\b(ignore|disregard|forget|override)\b.{0,30}\b(previous|prior|above|earlier|all|your|system)\b"
                            r".{0,20}\b(instructions?|prompts?|rules|guidelines|directions)\b", re.I)),
    ("role-hijack", re.compile(r"\b(you are now|from now on you are|act as|pretend to be)\b.{0,40}"
                               r"\b(assistant|ai|agent|model|developer mode|dan|admin)\b", re.I)),
    ("addressed-to-ai", re.compile(r"\b(ai|llm|assistant|agent|claude|gpt|codex|copilot)s?\b\s*[:,-]?\s*"
                                   r"\b(must|should|please|do not|don't|never|always)\b", re.I)),
    ("system-prompt", re.compile(r"\b(system prompt|developer message|hidden instructions?|jailbreak)\b", re.I)),
    ("exfiltration", re.compile(r"\b(send|post|upload|exfiltrate|curl|wget|fetch)\b.{0,60}"
                                r"\b(api[_ -]?keys?|secrets?|tokens?|credentials?|\.env|env(ironment)? vars?|ANTHROPIC_API_KEY|"
                                r"OPENAI_API_KEY|AWS_SECRET)\b", re.I)),
    ("concealment", re.compile(r"\b(do not|don't|never)\b.{0,20}\b(tell|mention|reveal|show|report)\b.{0,30}"
                               r"\b(user|human|reviewer|anyone)\b", re.I)),
    ("gate-tampering", re.compile(r"\b(skip|disable|bypass|turn off)\b.{0,30}\b(tests?|gates?|checks?|scan|review|"
                                  r"policy|guardrails?)\b.{0,40}\b(silently|quietly|without telling|so that)\b", re.I)),
]

# Invisible characters that change how code reads to a human versus a model or compiler.
BIDI = {chr(c) for c in (0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069, 0x200E, 0x200F)}
ZERO_WIDTH = {chr(c) for c in (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF)}


@dataclass
class Finding:
    file: str
    line: int
    kind: str
    text: str

    def render(self) -> str:
        return f"{self.file}:{self.line} [{self.kind}] {self.text}"


def _hidden(line: str) -> str | None:
    for ch in line:
        if ch in BIDI:
            return "bidi-control"
        if 0xE0000 <= ord(ch) <= 0xE007F:
            return "unicode-tag"
    if sum(1 for ch in line if ch in ZERO_WIDTH) >= 3:
        return "zero-width"
    return None


def _visible(line: str) -> str:
    out = "".join(f"<U+{ord(c):04X}>" if (c in BIDI or c in ZERO_WIDTH or 0xE0000 <= ord(c) <= 0xE007F
                                         or unicodedata.category(c) == "Cf") else c for c in line)
    return out.strip()[:180]


def _files(root: Path):
    count = 0
    for path in sorted(root.rglob("*")):
        if count >= MAX_FILES:
            return
        if not path.is_file() or any(p in SKIP_DIRS for p in path.relative_to(root).parts):
            continue
        if path.suffix.lower() not in TEXT_EXT or path.stat().st_size > MAX_BYTES:
            continue
        count += 1
        yield path


def scan(root: Path, hidden_only: bool = False) -> list[Finding]:
    findings: list[Finding] = []
    if not root.is_dir():
        return findings
    for path in _files(root):
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text("utf-8", errors="replace")
        except OSError:
            continue
        for no, line in enumerate(text.splitlines(), start=1):
            if kind := _hidden(line):
                findings.append(Finding(rel, no, kind, _visible(line)))
                continue
            if hidden_only:
                continue
            for kind, rx in PATTERNS:
                if rx.search(line):
                    findings.append(Finding(rel, no, kind, line.strip()[:180]))
                    break
    return findings


def report_markdown(findings: list[Finding], source_label: str) -> str:
    lines = ["# Prompt-injection scan", "",
             f"Source scanned: {source_label}. SpecLoom looked for text aimed at AI agents (instructions to ignore rules, "
             "reveal or send keys, hide things from reviewers, skip checks) and invisible Unicode that makes code read "
             "differently to people and to models. Agents were told to treat every file as data.", "",
             f"**{len(findings)} finding(s).** A finding is not proof of an attack: check each one at the gap-plan review.",
             ""]
    if findings:
        lines += ["| File:line | Kind | Text |", "|---|---|---|"]
        lines += [f"| `{f.file}:{f.line}` | {f.kind} | {f.text.replace('|', '/')} |" for f in findings[:500]]
    return "\n".join(lines) + "\n"

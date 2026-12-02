"""Reference study + visual check (clean room, SSRF guard, scoring) and sign-in options for every coding agent."""

from __future__ import annotations

import asyncio
import http.server
import shutil
import socketserver
import threading
from pathlib import Path

import pytest

from specloom import packs, reference, signin
from specloom.graph import compile_graph
from specloom.harness import list_harnesses
from specloom.harness.base import TaskEnvelope
from specloom.harness.cli import CopilotHarness, CursorHarness, GeminiHarness
from specloom.intake import Intake

BASE = {"door": "new", "name": "QuickNotes", "description": "A tiny notes app to add, list, search and delete notes",
        "platforms": ["web", "api"], "features": ["Add a note", "Search notes"], "stack": "standard"}


# ---------------------------------------------------------------------------- intake + graph

def test_reference_needs_permission_and_http_urls():
    with pytest.raises(ValueError, match="permission"):
        Intake(**BASE, reference_urls=["https://old.example.com"])
    with pytest.raises(ValueError, match="http"):
        Intake(**BASE, reference_urls=["file:///etc/passwd"], reference_permission=True)
    with pytest.raises(ValueError, match="Unknown practice options"):
        Intake(**BASE, practice_options=["reference"])  # set automatically, never by hand
    ok = Intake(**BASE, reference_urls=["https://old.example.com"], reference_permission=True)
    assert ok.reference_check == "enforce"


def test_graph_studies_first_and_checks_after_deploy():
    intake = Intake(**{**BASE, "deploy_target": "railway"}, reference_urls=["https://old.example.com"],
                    reference_permission=True, reference_check="report")
    nodes = compile_graph(intake, packs.get_stack("standard"), packs.get_org_profile("default"),
                          guardrails=packs.get_guardrails("default-secure"), cloud=packs.get_cloud("railway"))
    by = {n.key: n for n in nodes}
    assert by["g.reference"].wave == 0 and by["g.reference"].check == "reference_capture"
    readers = {n.key for n in nodes if "g.reference" in n.depends_on}
    assert {"t01.clarify", "t03.stories", "t04.ux", "t10.tokens"} <= readers
    assert "docs/spec/reference/summary.md" in by["t04.ux"].instructions
    visual = next(n for n in nodes if n.key.startswith("g.visual."))
    assert visual.depends_on[0].startswith("g.dast.") and visual.params["enforce"] is False
    assert all(".web." in k for k in visual.params["fix_targets"])
    plain = compile_graph(Intake(**BASE), packs.get_stack("standard"), packs.get_org_profile("default"),
                          guardrails=packs.get_guardrails("default-secure"), cloud=packs.get_cloud("local"))
    assert not any(n.key in ("g.reference",) or n.key.startswith("g.visual") for n in plain)


# ---------------------------------------------------------------------------- SSRF guard + scoring

def test_reference_targets_are_guarded(monkeypatch):
    monkeypatch.delenv("SPECLOOM_REFERENCE_ALLOW_PRIVATE", raising=False)
    with pytest.raises(reference.BlockedTarget, match="never allowed"):
        reference.check_target("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(reference.BlockedTarget, match="private"):
        reference.check_target("http://127.0.0.1:8080/")
    monkeypatch.setenv("SPECLOOM_REFERENCE_ALLOW_PRIVATE", "1")
    reference.check_target("http://127.0.0.1:8080/")  # allowed for internal modernisation
    with pytest.raises(reference.BlockedTarget):
        reference.check_target("http://169.254.169.254/")  # metadata stays blocked


def _page(path: str, headings: list[str], actions: list[str], status: int = 200) -> reference.Page:
    return reference.Page(path, f"http://x{path}", {"headings": headings, "nav": ["Notes", "About"],
                                                     "actions": actions, "fields": [{"label": "Title", "type": "text"}],
                                                     "status": status}, {})


def test_compare_scores_structure_and_reports_gaps():
    ref = {"pages": [{"path": p.path, "model": p.model, "shots": {}} for p in (
        _page("/", ["Your notes", "Add a note"], ["Save note", "Delete"]), _page("/about", ["About"], []))]}
    same = reference.compare(ref, Path("."), [_page("/", ["Your Notes!", "Add a note"], ["Save note", "Delete"]),
                                              _page("/about", ["About"], [])], Path("."))
    assert same["pages"][0]["structure"] == 1.0 and same["pages"][0]["missing"] == []
    worse = reference.compare(ref, Path("."), [_page("/", ["Your notes"], ["Save note"]),
                                               _page("/about", [], [], status=404)], Path("."))
    assert not worse["passed"]
    gaps = [m for p in worse["pages"] for m in p["missing"]]
    assert "heading “add a note”" in gaps and "action “delete”" in gaps
    assert any("missing in the build (HTTP 404)" in g for g in gaps)
    md = reference.report_markdown(worse, "http://build")
    assert "What doesn't match yet" in md


def _browser_ready() -> bool:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False
    return bool(reference._browser_args()) or shutil.which("chromium") is not None


@pytest.mark.skipif(not _browser_ready(), reason="needs playwright and a Chrome/Chromium browser")
def test_study_and_check_against_real_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("SPECLOOM_REFERENCE_ALLOW_PRIVATE", "1")
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text('<html lang="en"><title>Notes</title><body><nav><a href="/">Notes</a> '
                                     '<a href="/about.html">About</a></nav><h1>Your notes</h1><label for="t">Title'
                                     '</label><input id="t"><button>Save note</button></body></html>')
    (site / "about.html").write_text('<html lang="en"><title>About</title><body><h1>About</h1></body></html>')

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(site), **k)

        def log_message(self, *a):  # noqa: D401
            pass

    with socketserver.TCPServer(("127.0.0.1", 0), Quiet) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_address[1]}/"
        product = tmp_path / "product"
        data = asyncio.run(reference.study(product, [url]))
        assert {p["path"] for p in data["pages"]} == {"/", "/about.html"}
        assert all(len(p["shots"]) == 3 for p in data["pages"])
        brief = (product / reference.CAPTURE_DIR / "summary.md").read_text()
        assert "Save note" in brief and "Title [text]" in brief
        result = asyncio.run(reference.check(product, url))
        srv.shutdown()
    assert result["passed"] and result["score"] > 0.95
    assert (product / reference.REPORT_MD).is_file()


# ---------------------------------------------------------------------------- sign-in options

def test_every_agent_lists_its_signin_options(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CODEX_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY",
                 "COPILOT_GITHUB_TOKEN", "CURSOR_API_KEY", "SPECLOOM_CLI_LOGIN", "CLAUDE_CODE_USE_BEDROCK",
                 "CLAUDE_CODE_USE_VERTEX", "GOOGLE_GENAI_USE_VERTEXAI"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", "/nonexistent-home")
    kinds = {h: {m.id for m in ms} for h, ms in signin.METHODS.items()}
    assert {"subscription", "api_key", "bedrock", "vertex", "cli_login"} <= kinds["claude_code"]
    assert {"chatgpt", "api_key"} <= kinds["codex"]
    assert {"google_login", "api_key", "vertex"} <= kinds["gemini"]
    assert {"github_token", "cli_login"} <= kinds["copilot"]
    assert {"api_key", "cli_login"} <= kinds["cursor"]
    assert not signin.status("claude_code")["ready"]
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "x")
    st = signin.status("claude_code")
    assert st["ready"] and st["active"] == "subscription"
    monkeypatch.setenv("GH_TOKEN", "x")  # a general GitHub token is not counted as Copilot access
    assert not signin.status("copilot")["ready"]
    monkeypatch.setenv("SPECLOOM_CLI_LOGIN", "codex")
    assert signin.status("codex")["active"] == "chatgpt"
    assert "CODEX_API_KEY" in signin.env_names("codex")
    rows = {h["id"]: h for h in list_harnesses()}
    assert {"gemini", "copilot", "cursor"} <= set(rows) and rows["gemini"]["experimental"]
    assert rows["claude_code"]["signin"]


def test_logins_on_the_computer_do_not_count_inside_docker(monkeypatch):
    from specloom import sandbox

    monkeypatch.setenv("SPECLOOM_CLI_LOGIN", "claude_code")
    monkeypatch.setattr(sandbox, "get_sandbox", lambda: type("S", (), {"mode": "docker"})())
    ok, note = signin.ready("claude_code", next(m for m in signin.METHODS["claude_code"] if m.id == "cli_login"))
    assert not ok and "Docker" in note


def _task(**over) -> TaskEnvelope:
    base = dict(node_key="t13.web.f01", title="Build", role="web-engineer", lane="web", instructions="x",
                product={}, stack={}, org={}, owns=[], tier="standard", params={},
                guardrails={"sandbox_guard": {"deny": ["git push:*"]}})
    base.update(over)
    return TaskEnvelope(**base)  # type: ignore[arg-type]


def test_new_agent_commands_use_documented_headless_flags():
    t = _task()
    g = GeminiHarness().argv("do it", "gemini-2.5-pro", t, ["/source"])
    assert g[:3] == ["gemini", "-p", "do it"] and "--approval-mode" in g and "yolo" in g and "-m" in g
    c = CopilotHarness().argv("do it", None, t, ["/source"])
    assert c[:3] == ["copilot", "-p", "do it"] and "--allow-all-tools" in c and "--no-ask-user" in c
    assert "--deny-tool" in c and "shell(git push:*)" in c
    cur = CursorHarness().argv("do it", "gpt-5", t, [])
    assert cur[:3] == ["agent", "-p", "--force"] and cur[-1] == "do it" and "--model" in cur


def test_wrong_kind_of_claude_credential_is_caught(monkeypatch):
    from specloom import secrets_store
    from specloom.runner.engine import signin_error

    with pytest.raises(secrets_store.SecretError, match="CLAUDE_CODE_OAUTH_TOKEN"):
        secrets_store.put("ANTHROPIC_API_KEY", "sk-ant-oat01-abcdefghijklmnop", "me", "unused")
    with pytest.raises(secrets_store.SecretError, match="ANTHROPIC_API_KEY"):
        secrets_store.put("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-api03-abcdefghijklmnop", "me", "unused")
    for name in ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-oat01-abcdefghijklmnop")
    row = next(m for m in signin.status("claude_code")["methods"] if m["id"] == "api_key")
    assert not row["ready"] and "wrong kind" in row["note"]
    assert "Settings → Keys" in (signin_error("Invalid API key · Fix external API key") or "")
    assert "credit" in (signin_error("Your credit balance is too low to access the API") or "")
    assert signin_error("tests failed: 3 errors") is None


def test_sandbox_reads_huge_single_line_output(tmp_path, monkeypatch):
    """Claude Code prints a whole file in one stream-json line; >64 KiB used to crash with
    'Separator is not found, and chunk exceed the limit' (T04 UX, T06 threat model)."""
    import sys

    from specloom import sandbox

    monkeypatch.setenv("SPECLOOM_SANDBOX", "local")
    sb = sandbox.get_sandbox()
    seen: list[int] = []

    async def on_line(line: str) -> None:
        seen.append(len(line))

    script = "import sys; sys.stdout.write('x' * 3_000_000 + '\\n'); print('after'); sys.stdout.write('tail')"
    code, out = asyncio.run(sb.run([sys.executable, "-c", script], tmp_path, env_names=[], timeout=60,
                                   on_line=on_line, label="t"))
    assert code == 0
    assert seen == [3_000_000, 5, 4]
    assert "after" in out and "tail" in out and "[truncated]" in out


def test_specloom_signin_gives_a_working_link_after_the_setup_token_is_used(isolated_env, tmp_path, monkeypatch):
    """Reported while testing: after reinstalling, the tab's token was gone and the setup link was already spent."""
    from fastapi.testclient import TestClient

    from specloom import cli
    from specloom.main import app

    monkeypatch.setenv("SPECLOOM_AUTH", "token")
    monkeypatch.setenv("SPECLOOM_BOOTSTRAP_ADMIN_TOKEN", "slt_setup_" + "x" * 30)
    monkeypatch.setattr(cli, "apply_config", lambda home: {})
    monkeypatch.setattr(cli, "read_config", lambda home: {"SPECLOOM_BOOTSTRAP_ADMIN_TOKEN": "slt_setup_" + "x" * 30})
    with TestClient(app) as client:
        assert cli.local_admin_token(tmp_path) is None  # setup token unused: the link carries it
        assert "slt_setup_" in cli.signin_url("127.0.0.1", 8000, tmp_path)
        r = client.post("/auth/bootstrap", headers={"Authorization": "Bearer slt_setup_" + "x" * 30},
                        json={"subject": "admin"})
        assert r.status_code in (200, 201), r.text
        first = cli.local_admin_token(tmp_path)
        assert first and client.get("/auth/me", headers={"Authorization": f"Bearer {first}"}).status_code == 200
        url = cli.signin_url("127.0.0.1", 8000, tmp_path)
        second = url.split("#token=")[1]
        assert second != first and url.startswith("http://localhost:8000/signin#token=slt_")
        assert client.get("/auth/me", headers={"Authorization": f"Bearer {second}"}).json()["roles"] == ["admin"]
        assert client.get("/auth/me", headers={"Authorization": f"Bearer {first}"}).status_code == 401


def test_claude_tiers_route_to_models_by_default(monkeypatch):
    from specloom.harness.cli import ClaudeCodeHarness

    for k in ("CLAUDE_MODEL", "CLAUDE_MODEL_FRONTIER", "CLAUDE_MODEL_STANDARD", "CLAUDE_MODEL_CHEAP",
              "SPECLOOM_CLAUDE_TIERS"):
        monkeypatch.delenv(k, raising=False)
    h = ClaudeCodeHarness()
    assert (h._model("frontier"), h._model("standard"), h._model("cheap")) == ("opus", "sonnet", "haiku")
    monkeypatch.setenv("CLAUDE_MODEL_STANDARD", "claude-sonnet-4-5")
    assert h._model("standard") == "claude-sonnet-4-5"
    monkeypatch.setenv("SPECLOOM_CLAUDE_TIERS", "off")
    assert h._model("cheap") is None

"""Claude Code CLI runner: hands a task to Claude using the user's logged-in Claude account.

Read-only by default (read files, search the web). File edits only after the user approves.
Used by the Mac's agents and by the home PC worker.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from . import approvals

log = logging.getLogger("jarvis.claude")

CLAUDE_READ_TOOLS = "Read,Grep,Glob,WebSearch,WebFetch"
CLAUDE_EDIT_TOOLS = "Edit,Write,MultiEdit"
CLAUDE_WEB_TOOLS = "WebSearch,WebFetch"
# Everything else Claude Code could use, denied outright for web-only jobs (research). A web page
# can carry hidden instructions, so a job that reads the web must not also be able to read files.
CLAUDE_NON_WEB_TOOLS = "Read,Grep,Glob,LS,Bash,Edit,Write,MultiEdit,NotebookEdit,NotebookRead,Task,Agent"
TIMEOUT_S = 15 * 60


def claude_path() -> str | None:
    home = Path.home()
    candidates = ["/opt/homebrew/bin/claude", str(home / ".claude/local/claude"), str(home / ".local/bin/claude"),
                  str(home / "AppData/Roaming/npm/claude.cmd"), str(home / ".local/bin/claude.exe")]
    return shutil.which("claude") or next((p for p in candidates if Path(p).exists()), None)


REPORTS = Path(__file__).resolve().parents[3] / "documents"  # ~/JARVIS/documents

RESEARCH_SYSTEM = """You are doing a task for the user's personal assistant, Jarvis. Work on your own: the user is not
watching and can't answer questions. Search the web and read sources as needed, check facts across sources,
and finish with a clear Markdown result: a 2-3 sentence summary first, then the details, then a "Sources" list
with links. Never invent numbers; say when something couldn't be confirmed. Market data is information, not
investment advice."""


def research_system() -> str:
    """Claude's instructions, plus the "About me" part of the user's preferences for context."""
    from datetime import datetime

    from .prefs import behavior

    about = behavior().split("# About me", 1)
    extra = f"\n\nAbout the user:{about[1].rstrip()}" if len(about) > 1 else ""
    return f"{RESEARCH_SYSTEM}\nToday is {datetime.now():%A %d %B %Y, %H:%M}.{extra}"


def save_report(title: str, text: str) -> Path:
    """Save a Claude result as a Markdown file in ~/JARVIS/documents."""
    import re
    from datetime import datetime

    REPORTS.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^\w\s-]", "", title).strip()[:60] or "Report"
    path = REPORTS / f"{datetime.now():%Y-%m-%d %H%M} {slug}.md"
    path.write_text(f"# {title}\n\n_{datetime.now():%d %b %Y, %H:%M}_\n\n{text}\n", encoding="utf-8")
    return path


def default_folder() -> Path:
    return Path.home() / "Documents"


def safe_folder(folder: str | None) -> Path:
    """Claude may only work in ordinary folders inside your home folder: never hidden folders
    (.ssh, .config…), Library/AppData, or Jarvis's own folder (which holds secrets in .env)."""
    from .config import ROOT

    where = Path(os.path.expanduser(folder)).resolve() if folder else default_folder().resolve()
    home = Path.home().resolve()
    if not where.is_dir():
        raise ValueError(f"Folder not found: {where}")
    if where == home or home not in where.parents:
        raise ValueError(f"Claude can only work in a folder inside your home folder (not {where}).")
    rel = where.relative_to(home).parts
    if any(p.startswith(".") for p in rel) or rel[0] in ("Library", "AppData"):
        raise ValueError(f"Claude isn't allowed in {where} (system or hidden folder).")
    if where == ROOT.resolve() or ROOT.resolve() in where.parents:
        raise ValueError("Claude isn't allowed in the Jarvis folder (it holds your secrets).")
    return where


async def run_claude(task: str, folder: str | None = None, allow_edits: bool = False,
                     step: Callable[[str], None] = lambda s: None, source: str = "jarvis",
                     system: str | None = None, extra_tools: str = "", resume: bool = False,
                     trusted_folder: bool = False, web_only: bool = False) -> str:
    exe = claude_path()
    if not exe:
        raise RuntimeError("Claude Code isn't installed on this computer.")
    where = Path(folder) if trusted_folder else safe_folder(folder)
    tools = CLAUDE_WEB_TOOLS if web_only else CLAUDE_READ_TOOLS
    if allow_edits and web_only:
        raise ValueError("A web-only Claude job can't edit files.")
    if allow_edits:
        step("Waiting for your approval")
        ok = await approvals.ask("Let Claude edit files", f"Task: {task}\n\nClaude may create and change files in:\n{where}", source)
        if not ok:
            raise RuntimeError("You didn't approve file edits, so Claude didn't run.")
        tools = f"{CLAUDE_READ_TOOLS},{CLAUDE_EDIT_TOOLS}"
    step("Claude is working…")
    if extra_tools:
        tools = f"{tools},{extra_tools}"
    args = [exe, "-p", task, "--output-format", "json", "--allowedTools", tools]
    if web_only:
        # Allowlist, not just a denylist: only the built-in web tools exist for this run, no MCP
        # servers or plugins are loaded, and your own Claude settings can't widen permissions.
        args += ["--tools", CLAUDE_WEB_TOOLS, "--strict-mcp-config", "--setting-sources", "",
                 "--disallowedTools", f"{CLAUDE_NON_WEB_TOOLS},mcp__*"]
    if system:
        args += ["--append-system-prompt", system]
    if resume:
        args.append("--continue")  # carry on the previous conversation in this folder
    # Make this project's own commands (e.g. jarvis-tool) findable by Claude.
    env = {**os.environ, "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")])}
    # Claude Code uses your Claude login (subscription). An API key in Jarvis's .env would take over
    # and bill the API instead, so keep it out of Claude Code's environment.
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        env.pop(k, None)
    # If Jarvis itself was started from a Claude session, its markers would confuse this Claude Code run.
    for k in [k for k in env if k == "CLAUDECODE" or k.startswith(("CLAUDE_CODE_", "CLAUDE_AGENT_SDK"))]:
        env.pop(k)
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(where), env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), TIMEOUT_S)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("Claude took longer than 15 minutes, so it was stopped.") from None
    except asyncio.CancelledError:
        proc.kill()
        raise
    approvals.log("claude", task, folder=str(where), edits=allow_edits, code=proc.returncode, source=source)
    failed = proc.returncode != 0
    try:
        data = json.loads(out.decode())
        text = (data.get("result") or "").strip()
        failed = failed or bool(data.get("is_error"))
    except ValueError:
        text = out.decode(errors="replace").strip()
    if not text:  # a crash: the useful line is at the end, after any code listing
        raw = re.sub(r"\x1b\[[0-9;]*m", "", err.decode(errors="replace")).strip()
        if failed:
            log.warning("Claude Code exited with %s:\n%s", proc.returncode, raw[-4000:])
        lines = [ln for ln in raw.splitlines() if ln.strip() and not re.match(r"^\s*\d+\s*\|", ln)]
        text = ("\n".join(lines[-4:]) or "Claude returned nothing.")[:400]
    if failed or "authentication_error" in text or "Failed to authenticate" in text:
        if "authenticat" in text.lower() or "login" in text.lower():
            raise RuntimeError("Claude Code isn't logged in on this computer. Open a terminal, run `claude`, and type /login.")
        raise RuntimeError(text)
    return text

"""Background agents: web research (Agno + DuckDuckGo) and Claude (Claude Code CLI).

Agents run as background jobs so Jarvis stays responsive. Each job is shown in the Agents
window; when it finishes its result is posted to the chat and saved as a note.
"""

from __future__ import annotations

import asyncio
import os
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any


from .config import settings
from .netsafe import BlockedURL, safe_get
from .store import workspace

os.environ.setdefault("AGNO_TELEMETRY", "false")
log = logging.getLogger("jarvis.agents")

Finished = Callable[[dict[str, Any]], Awaitable[None]]
_on_finish: Finished | None = None
_tasks: dict[str, asyncio.Task] = {}
MAX_JOBS_SHOWN = 12


def _research_model():
    """The local model, used for research only when Claude Code isn't installed."""
    from agno.models.ollama import Ollama

    from .prefs import prefs

    local = (prefs.get("brain") or {}).get("provider", "local") == "local"
    return Ollama(id=settings.model, host=settings.ollama_url, request_params={"think": False},
                  keep_alive="30m" if local else "2m")  # cloud brain: free the model soon after


def setup(on_finish: Finished) -> None:
    global _on_finish
    _on_finish = on_finish


# ── job bookkeeping (shown in the Agents window) ────────────────────────
def _jobs() -> list[dict[str, Any]]:
    return workspace.extra.setdefault("jobs", [])


def _update(job: dict[str, Any], **changes: Any) -> None:
    job.update(changes)
    workspace.changed()


def start(kind: str, title: str, work: Callable[[dict[str, Any]], Awaitable[str]], meta: dict[str, Any] | None = None) -> dict[str, Any]:
    job = {"id": uuid.uuid4().hex[:8], "kind": kind, "title": title, "status": "running", "step": "Starting…",
           "started": time.time(), "finished": None, "result": None, **(meta or {})}
    jobs = _jobs()
    jobs.insert(0, job)
    del jobs[MAX_JOBS_SHOWN:]
    workspace.changed()

    async def run() -> None:
        try:
            result = await work(job)
            _update(job, status="done", step="Done", result=result, finished=time.time())
        except asyncio.CancelledError:
            _update(job, status="cancelled", step="Cancelled", finished=time.time())
            raise
        except Exception as exc:  # noqa: BLE001 - shown to the user
            log.exception("job %s failed", job["id"])
            _update(job, status="failed", step=str(exc) or type(exc).__name__, finished=time.time())
        finally:
            _tasks.pop(job["id"], None)
        if _on_finish:
            await _on_finish(job)

    _tasks[job["id"]] = asyncio.create_task(run())
    return job


def track(kind: str, job_id: str, title: str, step: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Show a job that runs somewhere else (the home PC) in the Agents window."""
    job = {"id": job_id, "kind": kind, "title": title, "status": "running", "step": step,
           "started": time.time(), "finished": None, "result": None, **(meta or {})}
    jobs = _jobs()
    jobs.insert(0, job)
    del jobs[MAX_JOBS_SHOWN:]
    workspace.changed()
    return job


def find(job_id: str) -> dict[str, Any] | None:
    return next((j for j in _jobs() if j["id"] == job_id), None)


def step(job: dict[str, Any], text: str) -> None:
    _update(job, step=text)


async def finish(job: dict[str, Any], ok: bool, text: str) -> None:
    """A tracked (remote) job ended: update the window and post the result."""
    if ok:
        _update(job, status="done", step="Done", result=text, finished=time.time())
    else:
        _update(job, status="failed", step=text, finished=time.time())
    if _on_finish:
        await _on_finish(job)


def cancel(job_id: str) -> bool:
    t = _tasks.get(job_id)
    if t:
        t.cancel()
        return True
    return False


def status_text() -> str:
    jobs = _jobs()
    if not jobs:
        return "No agent jobs yet."
    return "\n".join(f"- [{j['status']}] {j['kind']}: {j['title']} ({j['step']})" for j in jobs[:8])


# ── web research (Agno) ─────────────────────────────────────────────────
def _read_page(url: str) -> str:
    """Fetch a web page and return its main text (first ~6000 characters).

    Args:
        url: The full web address to read.
    """
    import trafilatura

    try:
        html = safe_get(url)
        text = trafilatura.extract(html, include_comments=False, include_tables=True) or ""
    except BlockedURL as exc:
        return f"Not allowed to read {url}: {exc}"
    except Exception as exc:  # noqa: BLE001
        return f"Couldn't read {url}: {type(exc).__name__}"
    text = text.strip()
    return (text[:6000] + "…") if len(text) > 6000 else (text or f"No readable text on {url}.")


RESEARCH_INSTRUCTIONS = [
    "You are Jarvis's research agent. Today's date is in your context.",
    "1. Search the web (use web_search; use search_news for current events).",
    "2. Read the 2-4 most relevant results with read_page. Prefer primary and reputable sources.",
    "3. Write a clear, well-structured answer: a 2-3 sentence summary first, then key points.",
    "End with a 'Sources' list of the URLs you actually read. Never invent facts or URLs.",
    "If sources disagree or information is uncertain, say so.",
    "Only state facts found in the search results or pages you read, never from memory. If the tools fail "
    "or find nothing useful, say plainly that you couldn't find it.",
]


async def research(question: str) -> dict[str, Any]:
    """Research jobs go to Claude Code on your Claude subscription (never the API key).
    Without Claude Code installed, the local model does it."""
    from .claude import claude_path, research_system, run_claude

    if claude_path():
        # An empty folder of its own: research needs no files, and macOS privacy rules can block
        # Documents/Desktop, which makes Claude Code crash on start.
        where = Path.home() / "Library" / "Application Support" / "Jarvis" / "research"
        where.mkdir(parents=True, exist_ok=True)

        async def by_claude(job: dict[str, Any]) -> str:
            return await run_claude(question, str(where), False, lambda s: _update(job, step=s), "research",
                                    system=research_system(), trusted_folder=True, web_only=True)

        return start("research", question, by_claude, {"by": "claude-code"})
    return await _research_local(question)


async def _research_local(question: str) -> dict[str, Any]:
    from agno.agent import Agent
    from ddgs import DDGS

    async def work(job: dict[str, Any]) -> str:
        used = {"searches": 0, "pages": 0}

        def _fmt(results: list[dict[str, Any]]) -> str:
            return json.dumps([{"title": r.get("title"), "url": r.get("href") or r.get("url"),
                                "snippet": r.get("body") or r.get("excerpt"), "date": r.get("date")} for r in results], indent=1)

        def web_search(query: str) -> str:
            """Search the web. Returns titles, URLs and snippets.

            Args:
                query: What to search for.
            """
            _update(job, step=f"Searching the web: {query[:80]}")
            try:
                res = DDGS(timeout=15).text(query, max_results=6)
            except Exception as exc:  # noqa: BLE001
                return f"Search failed: {type(exc).__name__}"
            used["searches"] += bool(res)
            return _fmt(res) if res else "No results."

        def search_news(query: str) -> str:
            """Search recent news articles. Returns titles, URLs, dates and snippets.

            Args:
                query: What to search for.
            """
            _update(job, step=f"Searching the news: {query[:80]}")
            try:
                res = DDGS(timeout=15).news(query, max_results=6)
            except Exception as exc:  # noqa: BLE001
                return f"News search failed: {type(exc).__name__}"
            used["searches"] += bool(res)
            return _fmt(res) if res else "No results."

        def read_page(url: str) -> str:
            """Fetch a web page and return its main text (first ~6000 characters).

            Args:
                url: The full web address to read.
            """
            _update(job, step=f"Reading {url[:90]}")
            text = _read_page(url)
            if not text.startswith(("Couldn't read", "No readable text")):
                used["pages"] += 1
            return text

        agent = Agent(
            telemetry=False,  # Agno otherwise reports each run to its makers' server
            model=_research_model(),
            tools=[web_search, search_news, read_page], instructions=RESEARCH_INSTRUCTIONS,
            add_datetime_to_context=True, markdown=True, tool_call_limit=10,
        )
        _update(job, step="Planning searches")
        resp = await agent.arun(question)
        text = (getattr(resp, "content", None) or "").strip()
        if not used["searches"]:
            raise RuntimeError("Couldn't reach web search, so there's no researched answer.")
        if not text:
            raise RuntimeError("The research agent returned nothing.")
        return text

    return start("research", question, work)


# ── Claude ──────────────────────────────────────────────────────────────
async def ask_claude(task: str, folder: str | None = None, allow_edits: bool = False, source: str = "jarvis",
                     name: str = "") -> dict[str, Any]:
    from .claude import claude_path, research_system, run_claude, safe_folder

    if not claude_path():
        raise RuntimeError("Claude Code isn't installed on this computer.")
    where = str(safe_folder(folder))

    async def work(job: dict[str, Any]) -> str:
        return await run_claude(task, where, allow_edits, lambda s: _update(job, step=s), source, system=research_system())

    return start("claude", name or task, work, {"folder": where, "source": source})

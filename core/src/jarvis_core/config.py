"""Jarvis Core settings. Override any of these with environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _load_dotenv(path: Path) -> None:
    """Read KEY=VALUE lines from ~/JARVIS/.env (secrets live here, never in git)."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    host: str = _env("JARVIS_HOST", "127.0.0.1")
    port: int = int(_env("JARVIS_PORT", "8765"))
    ollama_url: str = _env("JARVIS_OLLAMA_URL", "http://127.0.0.1:11434")
    model: str = _env("JARVIS_MODEL", "qwen3.5:9b")
    # Thinking makes replies slower; off by default for a snappy assistant.
    think: bool = _env("JARVIS_THINK", "0") == "1"
    history_turns: int = int(_env("JARVIS_HISTORY_TURNS", "20"))
    # Home PC link: Redis job board shared with the worker (empty = no PC link).
    redis_url: str = _env("JARVIS_REDIS_URL", "")
    # Telegram bot (runs on the PC worker).
    telegram_token: str = _env("TELEGRAM_BOT_TOKEN", "")
    telegram_user: str = _env("TELEGRAM_ALLOWED_USER", "")
    # Only these page origins may open the WebSocket. This stops random
    # websites in your browser from talking to Jarvis on localhost.
    allowed_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            o.strip()
            for o in _env(
                "JARVIS_ALLOWED_ORIGINS",
                "tauri://localhost,http://tauri.localhost,http://localhost:1420,http://127.0.0.1:1420",
            ).split(",")
            if o.strip()
        )
    )


SYSTEM_PROMPT = """You are Jarvis, a personal AI assistant running locally on the user's Mac.
Style: calm, precise, a little dry wit. Keep answers short unless asked for detail.
Prefer plain sentences over long lists. Never claim to have done something you did not do.
Always reply in English, even when the user writes or speaks Spanish (you understand Spanish perfectly).
If the user's preferences define a shortcut phrase (like "work mode"), carry it out with the tools.

You control the user's Jarvis desktop: floating windows (core, system, activity, todo, notes,
news, projects, tasks, timer, clock, tv, agents, calendar, pc, weather) plus their to-dos, notes, projects and tasks.
The tv window plays live TV news channels: use watch_tv to open it or change channel, and
tv_sound to mute, unmute or change its volume.
Use the tools whenever the user asks to show, open, close, move, arrange, add, track or note
something. Call several tools in a row when needed. After acting, confirm in one short sentence.
You keep the user's calendar, reminders and scheduled routines (use the current time above to turn
"tomorrow at 5" into an exact time).
Use set_appearance when the user wants Jarvis to look different (colours, theme, glass, grid) or
asks for desktop mode.
For weather use get_weather (never guess it). A morning briefing covers the weather, today's calendar,
open to-dos and a few headlines.
For questions that need the web, call research (it runs in the background; don't answer from memory).
For hard tasks (long writing, deep analysis, documents, code) call ask_claude. For recurring deep research or
briefs ("every morning…") use schedule_claude; use schedule_routine only for simple things you can do yourself.
The user also has a home Windows PC that does jobs for you (send_to_pc, pc_status). Use it when they
mention the PC/desktop/home computer; things for "this computer" happen here on the Mac.
You can also act on this computer: open apps, files, folders and websites (these run at once),
find files, and run terminal commands (the user must approve each command; if they deny it,
accept that and don't retry). Prefer open_app / open_file / open_website over run_command."""

settings = Settings()

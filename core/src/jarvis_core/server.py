"""Jarvis Core: the one server the desktop app talks to.

WebSocket protocol (/ws), JSON messages:
  app -> core   {"type":"chat","id":str,"text":str}
                {"type":"cancel"} | {"type":"reset"}
                {"type":"action","action":str, ...}   desktop changes made by the user
                {"type":"voice","action":"listen"|"stop"|"cancel"|"shush"|"settings", ...}
  core -> app   {"type":"hello","model":str}
                {"type":"state","state":"idle"|"thinking"|"speaking"}
                {"type":"delta","id":str,"text":str}
                {"type":"tool","id":str,"name":str,"args":{},"status":"running"|"done"|"error","result"?:str}
                {"type":"done","id":str,"stats":{...}}
                {"type":"error","id":str|None,"message":str}
                {"type":"workspace","state":{windows, todos, notes, projects, news, layouts, ...}}
                {"type":"user","id","text","voice"}  a message was sent (typed or spoken)
                {"type":"voice","state","wake","speak","error"} | {"type":"level","source","value"}
                {"type":"heard","text","lang"} | {"type":"speaking","on":bool} | {"type":"reset"}
                {"type":"stats", ...system stats every 2s}
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from typing import Any

import psutil
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from . import __version__
from .brain import CLAIM, FUTURE, PROMISE, Brain, asserts
from .config import settings
from .speech import Speaker
from .store import DATA_DIR, workspace
from . import agents, approvals, channels, schedule
from . import prefs as P
from .homepc import homepc
from .tools import TOOLS, refresh_news, refresh_weather, run_tool, tune
from .voice import Listener

log = logging.getLogger("jarvis.core")
brain = Brain()
sessions: set[Session] = set()
_broadcast_pending = False


def schedule_broadcast() -> None:
    """Called on every workspace change; sends one update per event-loop tick."""
    global _broadcast_pending
    if _broadcast_pending:
        return
    _broadcast_pending = True

    async def go() -> None:
        global _broadcast_pending
        _broadcast_pending = False
        msg = {"type": "workspace", "state": workspace.public()}
        for s in list(sessions):
            with contextlib.suppress(Exception):
                await s.send(msg)

    with contextlib.suppress(RuntimeError):
        asyncio.get_running_loop().create_task(go())


workspace.listeners.append(schedule_broadcast)


@asynccontextmanager
async def lifespan(_: FastAPI):
    psutil.cpu_percent(None)  # prime the CPU counter
    LOOP["loop"] = asyncio.get_running_loop()
    approvals.setup(broadcast)
    P.ui_listeners.append(emit_threadsafe)
    _brain_kind["last"] = (P.prefs.get("brain") or {}).get("provider", "local")
    P.ui_listeners.append(_on_pref_event)
    agents.setup(job_finished)
    if os.environ.get("JARVIS_VOICE", "1") == "1":
        listener.start()
        speaker.preload()
    warm = asyncio.create_task(brain.match_brain())
    news_task = asyncio.create_task(refresh_news("world"))
    workspace.extra["tv"] = channels.public()
    tv_task = asyncio.create_task(_resume_tv())
    sched_task = asyncio.create_task(scheduler_loop())
    pc_task = asyncio.create_task(homepc.run(broadcast, answer_for_pc))
    weather_task = asyncio.create_task(weather_loop())
    notifiers.append(lambda title, text: homepc.to_phone(f"⏰ {title}: {text}"))  # reminders reach your phone too
    yield
    warm.cancel()
    news_task.cancel()
    tv_task.cancel()
    sched_task.cancel()
    pc_task.cancel()
    weather_task.cancel()
    await brain.close()


async def weather_loop() -> None:
    while True:
        with contextlib.suppress(Exception):
            await refresh_weather()
        await asyncio.sleep(900)


async def _resume_tv() -> None:
    """Look up the live video for a Live TV window left open last time."""
    for w in workspace.windows:
        if w["type"] == "tv" and w["props"].get("channel") in channels.CHANNELS:
            await channels.resolve(w["props"]["channel"])
    workspace.extra["tv"] = channels.public()
    workspace.changed()


app = FastAPI(title="Jarvis Core", version=__version__, lifespan=lifespan)


async def system_stats() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    loaded = await brain.loaded_models()
    return {
        "type": "stats",
        "cpu": round(psutil.cpu_percent(None)),
        "ram": round(vm.percent),
        "ram_used_gb": round(vm.used / 1e9, 1),
        "ollama": await brain.ollama_up(),
        "model": brain.model_label(),
        "model_loaded": (P.prefs.get("brain") or {}).get("provider", "local") != "local" or any(m.get("name") == settings.model for m in loaded),
        "tps": brain.last_tps,
    }


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "ollama": await brain.ollama_up(), "model": settings.model}


@app.get("/status")
async def status() -> dict[str, Any]:
    return await system_stats()


async def apply_action(a: dict[str, Any]) -> None:
    """Desktop changes the user makes by hand (drag, click, type)."""
    ws, act = workspace, a.get("action")
    if act == "move":
        ws.set_geometry(a["id"], float(a["x"]), float(a["y"]), float(a["w"]), float(a["h"]))
    elif act == "focus":
        ws.focus(a["id"])
    elif act == "close":
        ws.close_window(a["id"])
    elif act == "open":
        if a.get("kind") == "news":
            await refresh_news((a.get("props") or {}).get("source", "world"))
        if a.get("kind") == "tv":
            await tune((a.get("props") or {}).get("channel"))
        elif a.get("kind") == "timer":
            ws.set_timer(float(a.get("minutes", 5)), a.get("label") or "Timer")
        else:
            ws.open_window(a["kind"], props=a.get("props") or {})
    elif act == "arrange":
        ws.arrange(a.get("layout", "grid"))
    elif act == "reset_layout":
        ws.snapshot()
        ws.default_layout()
    elif act == "undo":
        ws.undo()
    elif act == "redo":
        ws.redo()
    elif act == "save_layout":
        ws.save_layout(a["name"])
    elif act == "load_layout":
        ws.load_layout(a["name"])
    elif act == "delete_layout":
        ws.state["layouts"].pop(a["name"], None)
        ws.changed()
    elif act == "todo_add":
        ws.add_todo(a["text"], a.get("list") or "Today")
    elif act == "todo_toggle":
        todo = next((t for t in ws.state["todos"] if t["id"] == a["id"]), None)
        if todo:
            ws.set_todo(a["id"], done=not todo["done"])
    elif act == "todo_remove":
        ws.set_todo(a["id"], remove=True)
    elif act == "todo_clear_done":
        ws.clear_done_todos()
    elif act == "note_new":
        note = ws.write_note("Untitled", "", open_it=False)
        win = next((w for w in ws.windows if w["id"] == a.get("window")), None)
        if win:
            win["props"] = {"note_id": note["id"]}
            win["title"] = note["title"]
            ws.changed()
        else:
            ws.open_window("notes", title=note["title"], props={"note_id": note["id"]})
    elif act == "note_select":
        win = next((w for w in ws.windows if w["id"] == a["window"]), None)
        note = next((n for n in ws.state["notes"] if n["id"] == a.get("note_id")), None)
        if win:
            win["props"] = {"note_id": note["id"]} if note else {}
            win["title"] = note["title"] if note else "Notes"
            ws.changed()
    elif act == "note_edit":
        ws.edit_note(a["id"], a.get("title"), a.get("content"))
    elif act == "note_delete":
        ws.delete_note(a["id"])
    elif act == "task_toggle":
        for p in ws.state["projects"]:
            for t in p["tasks"]:
                if t["id"] == a["id"]:
                    ws.set_task(p["id"], t["id"], done=not t["done"])
                    return
    elif act == "task_add":
        ws.add_task(a["project"], a["text"])
    elif act == "project_add":
        ws.create_project(a["name"])
    elif act == "timer_extend":
        win = next((w for w in ws.windows if w["id"] == a["id"]), None)
        if win:
            win["props"]["ends_at"] = int(win["props"]["ends_at"]) + int(a.get("seconds", 60)) * 1000
            win["props"]["duration_s"] = int(win["props"]["duration_s"]) + int(a.get("seconds", 60))
            ws.changed()
    elif act == "tv_channel":
        await tune(a.get("channel"), win_id=a.get("id"))
    elif act == "tv_sound":
        ws.set_tv(muted=a.get("muted"), volume=a.get("volume"), win_id=a.get("id"), snap=False)
    elif act == "tv_retry":
        await channels.resolve(a["channel"], force=True)
        ws.extra["tv"] = channels.public()
        ws.changed()
    elif act == "schedule_cancel":
        schedule.cancel(a["id"])
    elif act == "event_remove":
        schedule.remove_event(a["id"])
    elif act == "job_cancel":
        if not agents.cancel(a["id"]):
            await homepc.cancel(a["id"])
    elif act == "weather_refresh":
        await refresh_weather(force=True)
    elif act == "weather_home":
        from . import weather
        workspace.state["home"] = await weather.geocode(str(a["place"]))
        await refresh_weather(force=True)
    elif act == "news_refresh":
        await refresh_news(a.get("source", "world"), force=True)
    else:
        raise ValueError(f"unknown action {act}")


def _uid() -> str:
    return uuid.uuid4().hex[:10]


async def broadcast(msg: dict[str, Any]) -> None:
    for s in list(sessions):
        with contextlib.suppress(Exception):
            await s.send(msg)


def emit_threadsafe(msg: dict[str, Any]) -> None:
    """Send an event to every app window from a background (audio) thread."""
    loop = LOOP.get("loop")
    if loop and not loop.is_closed():
        loop.call_soon_threadsafe(lambda: loop.create_task(broadcast(msg)))


class SpeechFeed:
    """Speaks a reply sentence by sentence while it is still being written.

    A sentence that claims an action ("I've opened…") is held back until the reply is final,
    so the honesty guard can still retract it before anything false is said out loud.
    """

    BOUNDARY = re.compile(r"[.!?…](?=\s)|\n")
    # The first piece may also end at a comma: shorter audio to generate, so the voice starts sooner.
    FIRST_BOUNDARY = re.compile(r"[.!?…,;:](?=\s)|\n")
    MIN_CHARS = 24  # don't start on a tiny fragment like "Sure."

    def __init__(self, lang: str) -> None:
        self.lang = lang
        self.tools_ran = False
        self.finished = False
        self.started = False
        self.new_round()

    def new_round(self) -> None:
        self.text, self.said_to, self.hold = "", 0, False

    def delta(self, t: str) -> None:
        self.text += t
        if self.hold:
            return
        rx = self.BOUNDARY if self.started else self.FIRST_BOUNDARY
        ends = [m.end() for m in rx.finditer(self.text, self.said_to)]
        if not self.started:  # first piece: stop at the first boundary past the minimum length
            ends = [e for e in ends if len(self.text[self.said_to : e].strip()) >= self.MIN_CHARS][:1]
        if not ends or len(self.text[self.said_to : ends[-1]].strip()) < self.MIN_CHARS:
            return
        chunk = self.text[self.said_to : ends[-1]]
        if (not self.tools_ran and (asserts(CLAIM, chunk) or asserts(PROMISE, chunk))) or asserts(FUTURE, chunk):
            self.hold = True
            return
        speaker.say(chunk, self.lang, end=False)
        self.said_to = ends[-1]
        self.started = True

    def final(self, content: str) -> None:
        rest = content[self.said_to :] if content.startswith(self.text[: self.said_to]) else content
        self.finished = True
        speaker.say(rest, self.lang, end=True)


# ── notifications and the scheduler ────────────────────────────────────
notifiers: list[Any] = []  # extra channels (e.g. Telegram): async fn(title, text)


async def notify(title: str, text: str, speak: bool = True) -> None:
    """Pop-up + sound in every Jarvis window, spoken aloud, and sent to other channels."""
    await broadcast({"type": "notify", "title": title, "text": text})
    if speak and prefs.get("speak", "voice") != "never":
        speaker.say(f"{title}: {text}")
    for fn in notifiers:
        with contextlib.suppress(Exception):
            await fn(title, text)


async def scheduler_loop() -> None:
    waiting: list[dict[str, Any]] = []  # routines due while Jarvis was busy talking
    while True:
        try:
            for item in schedule.due():
                if item["kind"] == "reminder":
                    await notify("Reminder", item["text"])
                elif item["kind"] == "claude":
                    await run_claude_routine(item)
                elif item.get("approved") == schedule.task_hash(item["text"]):
                    waiting.append(item)
                else:
                    name = item.get("name") or item["text"][:40]
                    await notify("Routine skipped", f"“{name}” isn't approved (or changed since). Schedule it again.")
            if waiting and not conversation.busy:
                item = waiting.pop(0)
                await conversation.start(item["text"], speak=True, source=f"routine: {item.get('name') or 'scheduled'}")
        except Exception:  # noqa: BLE001 - the scheduler must keep running
            log.exception("scheduler tick failed")
        await asyncio.sleep(10)


async def run_claude_routine(item: dict[str, Any]) -> None:
    """A scheduled Claude job. It runs without asking because you approved this exact task when you
    scheduled it; if the task text no longer matches what you approved, it doesn't run."""
    name = item.get("name") or item["text"][:40]
    if item.get("approved") != schedule.task_hash(item["text"]):
        await notify("Claude routine skipped", f"“{name}” changed since you approved it. Schedule it again.")
        return
    try:
        await agents.ask_claude(item["text"], item.get("folder") or None, False, source=f"routine: {name}", name=name)
    except Exception as exc:  # noqa: BLE001
        await notify("Claude routine failed", f"{name}: {exc}")


async def answer_for_pc(text: str, source: str) -> str:
    """The home PC asked the Mac something (e.g. a Telegram message). Answer it with the full
    brain and tools, separately from your own conversation, and show it in the chat."""
    msg_id = _uid()
    who = "Home PC" + (f" · {source}" if source and source != "pc" else "")
    await broadcast({"type": "user", "id": msg_id, "text": text, "voice": False, "source": who})
    final = ""
    async for ev in brain.chat([{"role": "user", "content": text}], workspace.summary(), TOOLS, run_tool):
        if ev["type"] == "delta":
            await broadcast({"type": "delta", "id": msg_id, "text": ev["text"]})
        elif ev["type"] == "retract":
            await broadcast({"type": "retract", "id": msg_id})
        elif ev["type"] == "tool":
            await broadcast({"type": "tool", "id": msg_id, **ev})
        elif ev["type"] == "trail" and ev["message"]["role"] == "assistant" and "tool_calls" not in ev["message"]:
            final = ev["message"]["content"]
        elif ev["type"] == "done":
            await broadcast({"type": "done", "id": msg_id, "stats": ev["stats"]})
    conversation.turns.append([{"role": "user", "content": f"[{who}] {text}"}, {"role": "assistant", "content": final}])
    return final or "Done."


JOB_LABEL = {"research": "Research", "claude": "Claude", "pc": "Home PC"}


async def job_finished(job: dict[str, Any]) -> None:
    """A background agent finished: post the result to the chat, save it, and tell the user."""
    label = JOB_LABEL.get(job["kind"], job["kind"].title())
    if job["status"] == "done" and not job.get("save", True):  # quick PC jobs: one line, no note
        first = job["result"].split("\n")[0][:200]
        text, spoken = f"**{label}** — {job['result']}", f"The PC says: {first}"
    elif job["status"] == "done":
        topic = re.sub(rf"^(?:{label}|research|look up|find out|search(?: for)?)\b[:\s]*", "", job["title"], flags=re.I).strip() or job["title"]
        note = workspace.add_note(f"{label}: {topic[:1].upper() + topic[1:70]}", job["result"])
        workspace.show_note(note["id"])
        text = f"**{label} finished** — {job['title']}\n\n{job['result']}\n\n_Saved to your notes as “{note['title']}”._"
        spoken = f"{label} is done: {job['title'][:80]}. I've put the result in the chat and saved it to your notes."
    elif job["status"] == "cancelled":
        text, spoken = f"**{label} cancelled** — {job['title']}", ""
    else:
        text = f"**{label} couldn't finish** — {job['title']}\n\n{job['step']}"
        spoken = f"{label} couldn't finish. {job['step']}"
    msg_id = _uid()
    await broadcast({"type": "delta", "id": msg_id, "text": text})
    await broadcast({"type": "done", "id": msg_id, "stats": {"job": job["kind"]}})
    conversation.turns.append([
        {"role": "user", "content": f"[background {label} job finished: {job['title']}]"},
        {"role": "assistant", "content": text},
    ])
    if spoken and prefs.get("speak", "voice") != "never":
        speaker.say(spoken)


_ES = re.compile(r"[ñ¿¡áéíóú]|\b(?:hola|qué|que|el|la|los|las|de|del|por|para|cómo|como|mañana|hoy|abre|pon|quiero|puedes|tengo|está|es|y|en|mi)\b", re.I)


def looks_spanish(text: str) -> bool:
    return len(_ES.findall(text)) >= 2


class Conversation:
    """The one ongoing conversation with Jarvis, shared by every window, typed or spoken."""

    def __init__(self) -> None:
        self.turns: list[list[dict[str, Any]]] = []  # each turn: user msg + assistant/tool messages
        self.task: asyncio.Task | None = None

    async def cancel(self) -> None:
        speaker.stop()
        if self.task and not self.task.done():
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self.task
        self.task = None

    @property
    def busy(self) -> bool:
        return bool(self.task and not self.task.done())

    async def start(self, text: str, voice_lang: str | None = None, msg_id: str | None = None,
                    speak: bool | None = None, source: str = "you") -> None:
        await self.cancel()
        msg_id = msg_id or _uid()
        await broadcast({"type": "user", "id": msg_id, "text": text, "voice": voice_lang is not None, "source": source})
        self.task = asyncio.create_task(self.run(msg_id, text, voice_lang, speak))

    def should_speak(self, voice_lang: str | None, speak: bool | None = None) -> bool:
        mode = prefs.get("speak", "voice")
        if mode == "never":
            return False
        return bool(speak) or mode == "always" or (mode == "voice" and voice_lang is not None)

    async def run(self, msg_id: str, text: str, voice_lang: str | None, speak: bool | None = None) -> None:
        content = text
        if prefs.get("reply_language", "en") == "en" and (voice_lang not in (None, "en") or looks_spanish(text)):
            # The local model tends to answer in the language it's spoken to; remind it, invisibly.
            content = f"{text}\n\n[Reply in English. Use tools for any actions.]"
        turn: list[dict[str, Any]] = [{"role": "user", "content": content}]
        history = [m for t in self.turns[-settings.history_turns :] for m in t] + turn
        await broadcast({"type": "state", "state": "thinking"})
        feed: SpeechFeed | None = None
        try:
            speaking = False
            reply_lang = prefs.get("reply_language", "en")
            speak_lang = (voice_lang or "en") if reply_lang == "auto" else reply_lang
            feed = SpeechFeed(speak_lang) if self.should_speak(voice_lang, speak) else None
            async for ev in brain.chat(history, workspace.summary(), TOOLS, run_tool):
                if ev["type"] == "delta":
                    if not speaking and ev["text"].strip():
                        speaking = True
                        await broadcast({"type": "state", "state": "speaking"})
                    await broadcast({"type": "delta", "id": msg_id, "text": ev["text"]})
                    if feed:
                        feed.delta(ev["text"])
                elif ev["type"] == "retract":
                    await broadcast({"type": "retract", "id": msg_id})
                    if feed:
                        feed.new_round()
                elif ev["type"] == "trail":
                    turn.append(ev["message"])
                    m = ev["message"]
                    if feed and m["role"] == "assistant":
                        if "tool_calls" in m:
                            feed.tools_ran = True
                            feed.new_round()
                        else:
                            feed.final(m["content"])
                elif ev["type"] == "tool":
                    await broadcast({"type": "tool", "id": msg_id, **ev})
                elif ev["type"] == "done":
                    await broadcast({"type": "done", "id": msg_id, "stats": ev["stats"]})
        except asyncio.CancelledError:
            await broadcast({"type": "done", "id": msg_id, "stats": {"cancelled": True}})
            raise
        except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
            log.exception("chat failed")
            await broadcast({"type": "error", "id": msg_id, "message": str(exc) or exc.__class__.__name__})
        finally:
            if feed and not feed.finished:
                speaker.end()  # reply cut short: let the voice finish what it has and go quiet
            if len(turn) > 1 and turn[-1]["role"] == "assistant" and "tool_calls" not in turn[-1]:
                self.turns.append(turn)  # keep only complete turns
            with contextlib.suppress(Exception):
                await broadcast({"type": "state", "state": "idle"})


# ── voice wiring ────────────────────────────────────────────────────────
prefs = P.prefs
save_prefs = P.save
LOOP: dict[str, asyncio.AbstractEventLoop] = {}
conversation = Conversation()
speaker = Speaker(emit_threadsafe)


def _heard(text: str, lang: str) -> None:
    loop = LOOP.get("loop")
    if loop:
        asyncio.run_coroutine_threadsafe(conversation.start(text, voice_lang=lang), loop)


def _barge_in() -> None:
    speaker.stop()
    loop = LOOP.get("loop")
    if loop:
        asyncio.run_coroutine_threadsafe(conversation.cancel(), loop)


listener = Listener(emit_threadsafe, _heard, lambda: speaker.speaking, _barge_in,
                    echo_until=speaker.echo_until, is_echo=speaker.is_echo, saying_wake_word=speaker.saying_wake_word)
listener.wake_enabled = bool(prefs.get("wake", True))
listener.end_silence = float(prefs.get("pause", P.DEFAULT_PAUSE))


_brain_kind: dict[str, str] = {}


def _on_pref_event(ev: dict[str, Any]) -> None:
    kind = (ev.get("brain") or {}).get("provider")
    if kind and _brain_kind.get("last") != kind:  # brain switched: load or free the local model
        _brain_kind["last"] = kind
        loop = LOOP.get("loop")
        if loop and not loop.is_closed():
            loop.call_soon_threadsafe(lambda: loop.create_task(brain.match_brain()))
    if ev.get("type") == "pause_changed":  # changed by voice ("give me more time to talk")
        listener.end_silence = float(ev["pause"])
        emit_threadsafe(voice_status())


def voice_status() -> dict[str, Any]:
    return {"type": "voice", "state": listener.state, "wake": listener.wake_enabled, "error": listener.error,
            "speak": prefs.get("speak", "voice"), "pause": listener.end_silence}


async def apply_voice(msg: dict[str, Any]) -> None:
    act = msg.get("action")
    if act == "listen":
        speaker.stop()
        listener.listen()
    elif act == "stop":
        listener.stop()
    elif act == "cancel":
        listener.cancel()
    elif act == "shush":
        speaker.stop()
    elif act == "settings":
        if "wake" in msg:
            prefs["wake"] = bool(msg["wake"])
            listener.set_wake(prefs["wake"])
        if msg.get("pause") is not None:
            listener.end_silence = P.set_pause(msg["pause"])
        if msg.get("speak") in ("voice", "always", "never"):
            prefs["speak"] = msg["speak"]
            if prefs["speak"] == "never":
                speaker.stop()
        save_prefs()
        await broadcast(voice_status())


def apply_ui(msg: dict[str, Any]) -> None:
    """Appearance changes from the theme editor."""
    act = msg.get("action")
    if act == "set":
        P.set_theme(msg.get("theme") or {})
    elif act == "save":
        P.save_theme(str(msg.get("name", "")))
    elif act == "load":
        P.load_theme(str(msg.get("name", "")))
    elif act == "delete":
        P.delete_theme(str(msg.get("name", "")))
    elif act == "reset":
        P.set_theme(dict(P.DEFAULT_THEME))
    elif act == "brain":
        P.set_brain(str(msg.get("provider", "local")), str(msg.get("model") or ""), msg.get("effort"))
    elif act == "tts":
        P.set_tts(str(msg.get("engine", "local")), str(msg.get("voice") or ""))
    elif act == "tts_test":
        speaker.say("Good day, sir. This is how I sound now.")
    elif act == "brain_models":
        asyncio.get_running_loop().create_task(_send_openai_models())


async def _send_openai_models() -> None:
    from . import providers

    try:
        models, err = await providers.openai_models(), None
    except Exception as exc:  # noqa: BLE001
        models, err = [], f"Couldn't list OpenAI models: {exc}"
    await broadcast({"type": "openai_models", "models": models, "error": err})


class Session:
    """One connected app window."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.send_lock = asyncio.Lock()

    async def send(self, msg: dict[str, Any]) -> None:
        async with self.send_lock:
            await self.ws.send_json(msg)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    origin = ws.headers.get("origin")
    if origin not in settings.allowed_origins:
        log.warning("rejected websocket from origin %r", origin)
        await ws.close(code=4403)
        return
    await ws.accept()
    s = Session(ws)
    sessions.add(s)
    await s.send({"type": "hello", "model": settings.model, "version": __version__})
    await s.send({"type": "workspace", "state": workspace.public()})
    for req in approvals.pending():
        await s.send({"type": "approval", **req})
    await s.send(voice_status())
    await s.send(P.ui_status())

    async def stats_loop() -> None:
        while True:
            await s.send(await system_stats())
            await asyncio.sleep(2)

    stats_task = asyncio.create_task(stats_loop())
    try:
        while True:
            msg = await ws.receive_json()
            kind = msg.get("type")
            if kind == "chat":
                text = str(msg.get("text", "")).strip()
                if text:
                    await conversation.start(text, msg_id=str(msg.get("id") or _uid()))
            elif kind == "cancel":
                await conversation.cancel()
            elif kind == "reset":
                await conversation.cancel()
                conversation.turns.clear()
                await broadcast({"type": "reset"})
            elif kind == "approve":
                if not approvals.answer(str(msg.get("id")), bool(msg.get("ok"))):
                    await homepc.answer_approval(str(msg.get("id")), bool(msg.get("ok")))
            elif kind == "voice":
                await apply_voice(msg)
            elif kind == "ui":
                try:
                    apply_ui(msg)
                except Exception as exc:  # noqa: BLE001
                    await s.send({"type": "error", "id": None, "message": str(exc)})
            elif kind == "action":
                try:
                    await apply_action(msg)
                except Exception as exc:  # noqa: BLE001
                    log.warning("action failed: %s", exc)
                    await s.send({"type": "error", "id": None, "message": f"Action failed: {exc}"})
    except WebSocketDisconnect:
        pass
    finally:
        sessions.discard(s)
        stats_task.cancel()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()

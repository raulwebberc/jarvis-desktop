"""The Mac's side of the home-PC link.

- Sends jobs to the PC and follows its reports (shown in the Agents window and the Home PC window).
- Shows the PC's Approve / Deny requests here and sends your answer back.
- Answers questions the PC asks the Mac ("ask the Mac when needed", e.g. from Telegram).
- Publishes a heartbeat so the PC knows whether the Mac is online.

Everything is optional: without JARVIS_REDIS_URL, Jarvis simply runs without a PC link.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Any

from . import agents, bus
from .config import settings
from .store import workspace

log = logging.getLogger("jarvis.homepc")
GROUP = "mac"
CONSUMER = socket.gethostname()

Broadcast = Callable[[dict[str, Any]], Awaitable[None]]
AskBrain = Callable[[str, str], Awaitable[str]]


class HomePC:
    def __init__(self) -> None:
        self.r = None
        self.broadcast: Broadcast | None = None
        self.ask_brain: AskBrain | None = None
        self.remote_approvals: set[str] = set()

    @property
    def linked(self) -> bool:
        return bool(settings.redis_url)

    @property
    def connected(self) -> bool:
        return self.r is not None

    def _status(self, **changes: Any) -> None:
        pc = workspace.extra.setdefault("pc", {"linked": self.linked, "connected": False, "online": False})
        pc.update(changes)
        workspace.changed()

    # ── sending ─────────────────────────────────────────────────────────
    async def send_job(self, type_: str, target: str = "", title: str = "", **extra: Any) -> dict[str, Any]:
        if not self.linked:
            raise RuntimeError("No home PC is linked. Set JARVIS_REDIS_URL in ~/JARVIS/.env (see SETUP-PC.md).")
        if not self.r:
            raise RuntimeError("Can't reach the job board right now (is Tailscale on, and the PC awake?).")
        if type_ not in bus.JOB_TYPES:
            raise ValueError(f"Unknown PC job type '{type_}'.")
        jid = bus.new_id()
        title = title or (f"{type_.replace('_', ' ')}: {target}" if target else type_)
        online = bool(await self.r.exists(bus.PC_ALIVE))
        await bus.send(self.r, bus.PC_JOBS, {"id": jid, "type": type_, "target": target, "title": title, "from": "mac", **extra})
        return agents.track("pc", jid, title, "Sent to the PC" if online else "Waiting — the PC is offline; it'll run when it's back",
                            {"save": type_ == "task", "pc_type": type_})

    async def cancel(self, job_id: str) -> None:
        if self.r:
            await bus.send(self.r, bus.PC_CONTROL, {"action": "cancel", "job": job_id})

    async def answer_approval(self, rid: str, ok: bool) -> bool:
        if rid not in self.remote_approvals or not self.r:
            return False
        await bus.send(self.r, bus.PC_CONTROL, {"action": "approve", "id": rid, "ok": ok})
        self.remote_approvals.discard(rid)
        return True

    # ── receiving ───────────────────────────────────────────────────────
    async def _on_report(self, rep: dict[str, Any]) -> None:
        status = rep.get("status")
        if status == "approval":
            self.remote_approvals.add(rep["id"])
            if self.broadcast:
                await self.broadcast({"type": "approval", "id": rep["id"], "title": rep.get("title", "Approve?"),
                                      "detail": rep.get("detail", ""), "source": "pc", "at": time.time(),
                                      "expires": rep.get("expires", time.time() + 180)})
            return
        if status == "approval_done":
            self.remote_approvals.discard(rep.get("id"))
            if self.broadcast:
                await self.broadcast({"type": "approval_done", "id": rep.get("id")})
            return
        jid = str(rep.get("job", ""))
        job = agents.find(jid)
        if job is None:  # a job started elsewhere (e.g. from Telegram): show it too
            if status in ("started", "progress"):
                job = agents.track("pc", jid, rep.get("text") or "PC job", "Running on the PC", {"save": False})
            elif status in ("done", "failed"):
                job = agents.track("pc", jid, "PC job", "", {"save": False})
            else:
                return
        if status == "started":
            agents.step(job, "Running on the PC")
        elif status == "progress":
            agents.step(job, rep.get("text") or "Working…")
        elif status in ("done", "failed") and job["status"] == "running":
            await agents.finish(job, status == "done", rep.get("text") or ("Done." if status == "done" else "Failed."))

    async def _on_ask(self, ask: dict[str, Any]) -> None:
        """The PC wants the Mac's help (bigger model, your to-dos and calendar)."""
        text = str(ask.get("text", ""))
        try:
            answer = await self.ask_brain(text, ask.get("source", "pc")) if self.ask_brain else "The Mac can't answer right now."
        except Exception as exc:  # noqa: BLE001
            answer = f"The Mac couldn't answer: {exc}"
        key = bus.answer_key(str(ask.get("id")))
        await self.r.rpush(key, answer)
        await self.r.expire(key, 300)

    async def to_phone(self, text: str) -> None:
        """Send a message to the user's phone through the PC's Telegram bot."""
        if self.r:
            await bus.send(self.r, bus.TELEGRAM_OUT, {"text": text})

    async def _spawn_ask(self, ask: dict[str, Any]) -> None:
        asyncio.create_task(self._on_ask(ask))  # answer in the background; keep reading

    async def _read(self, stream: str, handler: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        # Catch up on anything not yet handled (e.g. reports sent while the Mac was off), then follow live.
        first = True
        while True:
            res = await self.r.xreadgroup(GROUP, CONSUMER, {stream: "0" if first else ">"}, count=50, block=None if first else 5000)
            if first and not any(entries for _, entries in res or []):
                first = False
                continue
            for _, entries in res or []:
                for msg_id, fields in entries:
                    try:
                        await handler(bus.unpack(fields))
                    except Exception:  # noqa: BLE001
                        log.exception("handling %s failed", stream)
                    await self.r.xack(stream, GROUP, msg_id)

    async def _heartbeat(self) -> None:
        while True:
            await self.r.set(bus.MAC_ALIVE, json.dumps({"host": CONSUMER, "at": time.time()}), ex=bus.ALIVE_TTL)
            raw = await self.r.get(bus.PC_ALIVE)
            pc = json.loads(raw) if raw else None
            self._status(connected=True, online=bool(pc), info=pc, checked=time.time())
            await asyncio.sleep(5)

    async def run(self, broadcast: Broadcast, ask_brain: AskBrain) -> None:
        self.broadcast, self.ask_brain = broadcast, ask_brain
        self._status(linked=self.linked)
        if not self.linked:
            return
        delay = 2
        while True:
            try:
                self.r = await bus.connect(settings.redis_url)
                for stream in (bus.PC_REPORTS, bus.MAC_ASKS):
                    await bus.ensure_group(self.r, stream, GROUP)
                log.info("Linked to the home PC job board")
                delay = 2
                await asyncio.gather(self._heartbeat(), self._read(bus.PC_REPORTS, self._on_report),
                                     self._read(bus.MAC_ASKS, self._spawn_ask))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep retrying quietly
                log.warning("Home PC link down (%s); retrying in %ss", type(exc).__name__, delay)
            with contextlib.suppress(Exception):
                if self.r:
                    await self.r.aclose()
            self.r = None
            self._status(connected=False, online=False)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)


homepc = HomePC()

"""Approve / Deny prompts for risky actions, plus a log of everything Jarvis did on the computer.

A risky action calls `await ask(...)`. Every open Jarvis window (and later Telegram) shows the
request; the first answer wins. No answer within the timeout counts as "deny".
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from .store import DATA_DIR

LOG_FILE = DATA_DIR / "actions.log"
TIMEOUT_S = 180

Broadcast = Callable[[dict[str, Any]], Awaitable[None]]
_broadcast: Broadcast | None = None
_pending: dict[str, dict[str, Any]] = {}
_listeners: list[Callable[[dict[str, Any]], Awaitable[None]]] = []  # e.g. Telegram


def setup(broadcast: Broadcast) -> None:
    global _broadcast
    _broadcast = broadcast


def on_request(fn: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
    """Also notify another channel (e.g. Telegram) about new approval requests."""
    _listeners.append(fn)


def can_ask() -> bool:
    """False in a process with nowhere to show the Approve/Deny card (e.g. the jarvis-tool CLI)."""
    return _broadcast is not None or bool(_listeners)


def pending() -> list[dict[str, Any]]:
    return [{k: v for k, v in p.items() if k != "future"} for p in _pending.values()]


async def ask(title: str, detail: str, source: str = "jarvis") -> bool:
    """Ask the user to approve something. Returns True only on an explicit yes."""
    rid = uuid.uuid4().hex[:8]
    fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
    req = {"id": rid, "title": title, "detail": detail, "source": source, "at": time.time(), "expires": time.time() + TIMEOUT_S}
    _pending[rid] = {**req, "future": fut}
    if _broadcast:
        await _broadcast({"type": "approval", **req})
    for fn in _listeners:
        try:
            await fn(req)
        except Exception:  # noqa: BLE001 - a broken channel must not block the request
            pass
    try:
        ok = await asyncio.wait_for(fut, TIMEOUT_S)
    except asyncio.TimeoutError:
        ok = False
    finally:
        _pending.pop(rid, None)
        if _broadcast:
            await _broadcast({"type": "approval_done", "id": rid})
    log("approval", f"{title}: {detail}", ok=ok, source=source)
    return ok


def answer(rid: str, ok: bool) -> bool:
    p = _pending.get(rid)
    if not p or p["future"].done():
        return False
    p["future"].set_result(bool(ok))
    return True


def log(kind: str, text: str, **extra: Any) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, "text": text, **extra}) + "\n")

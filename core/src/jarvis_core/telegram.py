"""Telegram bot, run by the home-PC worker. Message Jarvis from your phone.

- Only TELEGRAM_ALLOWED_USER (your numeric Telegram ID) is served. Anyone else just sees their ID.
- Plain messages go to Claude on the PC, which can act on the PC (via jarvis-tool) and asks the
  Mac's Jarvis for anything about your to-dos, calendar, notes, reminders or the laptop.
- /run <command> runs a PowerShell command on the PC after you tap Approve.
- Approve / Deny requests for the PC also arrive here as buttons.
- Every exchange is reported to the Mac so its Jarvis knows what happened.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING, Any

import httpx

from . import approvals, bus
from .config import ROOT, settings

if TYPE_CHECKING:
    from .worker import Worker

log = logging.getLogger("jarvis.telegram")
API = "https://api.telegram.org/bot{token}/{method}"
CHAT_DIR = ROOT / "data" / "telegram"

SYSTEM = """You are Jarvis, the user's personal assistant, replying to a Telegram message on their phone.
You are running on their home Windows PC. Keep replies short and phone-friendly: plain text, no tables.

You can act on this PC with the `jarvis-tool` command (run it with Bash):
  jarvis-tool open-app "Name"      open an app on the PC
  jarvis-tool open-file "query"    open a file or folder (path, folder name like Downloads, or a name)
  jarvis-tool open-url "https://…" open a website on the PC
  jarvis-tool find "name"          find files by name
  jarvis-tool status               the PC's CPU, memory, disk
  jarvis-tool ask-mac "question"   ask the main Jarvis on the user's Mac laptop

ALWAYS use ask-mac for anything about the user's to-dos, calendar, events, notes, reminders,
routines, projects, or anything on the Mac/laptop. Write the request fully, e.g.
ask-mac "Add 'buy milk' to my to-do list" or ask-mac "What's on my calendar tomorrow?".
The Mac can also do things there (add events, set reminders, open apps on the Mac).
If ask-mac says the Mac is offline, tell the user plainly.

You can also search the web and read files. Never claim you did something you didn't.
To run other commands on the PC, tell the user to send: /run <command> (they must approve it)."""

HELP = """I'm Jarvis, running on your home PC.

Just message me: questions, research, "open Spotify on the PC", "add milk to my to-dos", "what's on tomorrow?".
I'll ask your Mac when it's about your to-dos, calendar, notes or the laptop.

/status – PC and Mac status, running jobs
/run <command> – run a command on the PC (you approve first)
/mac <message> – send straight to the Mac's Jarvis
/new – start a fresh conversation
/help – this message"""


class TelegramBot:
    def __init__(self, worker: Worker) -> None:
        self.worker = worker
        self.token = settings.telegram_token
        self.owner = settings.telegram_user.strip()
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=45.0))
        self.offset = 0
        self.resume = True
        self.told: set[str] = set()  # strangers already told their ID
        self.approval_msgs: dict[str, int] = {}
        self.lock = asyncio.Lock()  # one Claude conversation at a time
        approvals.on_request(self.approval_request)  # PC approvals also arrive as buttons
        self.greeted = False

    # ── Telegram API ────────────────────────────────────────────────────
    async def call(self, method: str, **params: Any) -> Any:
        r = await self.http.post(API.format(token=self.token, method=method), json=params)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method}: {data.get('description')}")
        return data["result"]

    async def send(self, chat: str | int, text: str, **extra: Any) -> dict | None:
        text = text.strip() or "(empty)"
        msg = None
        for i in range(0, len(text), 4000):  # Telegram's limit is 4096 characters
            msg = await self.call("sendMessage", chat_id=chat, text=text[i : i + 4000], disable_web_page_preview=True,
                                  **(extra if i + 4000 >= len(text) else {}))
        return msg

    async def send_owner(self, text: str, **extra: Any) -> dict | None:
        if self.owner:
            return await self.send(self.owner, text, **extra)
        return None

    # ── events from the worker ──────────────────────────────────────────
    async def job_report(self, job: dict[str, Any], status: str, text: str) -> None:
        await self.send_owner(("✅ " if status == "done" else "⚠️ ") + text)

    async def approval_request(self, req: dict[str, Any]) -> None:
        msg = await self.send_owner(
            f"🔐 {req['title']}\n\n{req['detail']}\n\n(asked by {req.get('source', 'pc')}; expires in 3 min)",
            reply_markup={"inline_keyboard": [[{"text": "✅ Approve", "callback_data": f"ap:{req['id']}:1"},
                                               {"text": "❌ Deny", "callback_data": f"ap:{req['id']}:0"}]]})
        if msg:
            self.approval_msgs[req["id"]] = msg["message_id"]

    # ── handling messages ───────────────────────────────────────────────
    async def on_callback(self, cb: dict[str, Any]) -> None:
        user = str(cb.get("from", {}).get("id"))
        data = cb.get("data", "")
        if user != self.owner or not data.startswith("ap:"):
            await self.call("answerCallbackQuery", callback_query_id=cb["id"], text="Not allowed.")
            return
        _, rid, ok = data.split(":")
        done = approvals.answer(rid, ok == "1")
        await self.call("answerCallbackQuery", callback_query_id=cb["id"], text=("Approved" if ok == "1" else "Denied") if done else "Already answered or expired")
        with contextlib.suppress(Exception):
            m = cb.get("message", {})
            await self.call("editMessageText", chat_id=m["chat"]["id"], message_id=m["message_id"],
                            text=m.get("text", "") + ("\n\n→ Approved" if ok == "1" else "\n\n→ Denied") if done else m.get("text", "") + "\n\n→ (expired)")

    async def on_message(self, msg: dict[str, Any]) -> None:
        user = str(msg.get("from", {}).get("id"))
        chat = msg["chat"]["id"]
        text = (msg.get("text") or "").strip()
        if not self.owner or user != self.owner:
            if user not in self.told:
                self.told.add(user)
                await self.send(chat, f"This is a private assistant. Your Telegram user ID is {user}." +
                                ("\nTo make this bot yours, put TELEGRAM_ALLOWED_USER=" + user + " in ~/JARVIS/.env on the PC and restart the worker."
                                 if not self.owner else ""))
            log.warning("Ignored a message from Telegram user %s", user)
            return
        if not text:
            await self.send(chat, "I can only read text messages for now.")
            return
        cmd, _, arg = text.partition(" ")
        cmd = cmd.lower().split("@")[0]
        if cmd in ("/start", "/help"):
            await self.send(chat, HELP)
        elif cmd == "/new":
            self.resume = False
            await self.send(chat, "Fresh start. What's up?")
        elif cmd == "/status":
            await self.send(chat, await self.status())
        elif cmd == "/run":
            if not arg.strip():
                await self.send(chat, "Usage: /run <command>")
                return
            job = {"id": bus.new_id(), "type": "run_command", "target": arg.strip(), "title": f"run: {arg.strip()[:60]}",
                   "reason": "Requested from Telegram", "from": "telegram"}
            await self.send(chat, "Asking for approval…")
            asyncio.create_task(self.worker.run_job(None, job))
        elif cmd == "/mac":
            await self.reply_via_mac(chat, arg.strip())
        else:
            await self.reply(chat, text)

    async def status(self) -> str:
        from .worker import status_text

        mac = "online" if await self.worker.mac_online() else "offline"
        jobs = "\n".join(f"• {v['job'].get('title') or v['job'].get('type')} — {v['step']}" for v in self.worker.running.values())
        return f"PC: {status_text()}\nMac: {mac}\n" + (f"Running:\n{jobs}" if jobs else "Nothing running.")

    async def typing(self, chat: int) -> None:
        while True:
            with contextlib.suppress(Exception):
                await self.call("sendChatAction", chat_id=chat, action="typing")
            await asyncio.sleep(4.5)

    async def reply_via_mac(self, chat: int, text: str) -> None:
        if not text:
            await self.send(chat, "Usage: /mac <message>")
            return
        t = asyncio.create_task(self.typing(chat))
        try:
            ans = await self.worker.ask_mac(text, source="telegram")
        finally:
            t.cancel()
        await self.send(chat, ans if ans is not None else "The Mac is offline right now.")

    async def reply(self, chat: int, text: str) -> None:
        from .claude import claude_path, run_claude

        t = asyncio.create_task(self.typing(chat))
        try:
            async with self.lock:
                if not claude_path():
                    answer = await self.worker.ask_mac(text, source="telegram") or \
                        "Claude Code isn't installed on the PC and the Mac is offline, so I can't answer that right now."
                else:
                    CHAT_DIR.mkdir(parents=True, exist_ok=True)
                    try:
                        answer = await run_claude(text, str(CHAT_DIR), system=SYSTEM, extra_tools="Bash(jarvis-tool:*)",
                                                  resume=self.resume, source="telegram", trusted_folder=True)
                    except RuntimeError as exc:
                        if self.resume and "conversation" in str(exc).lower():
                            answer = await run_claude(text, str(CHAT_DIR), system=SYSTEM, extra_tools="Bash(jarvis-tool:*)", source="telegram", trusted_folder=True)
                        else:
                            mac = await self.worker.ask_mac(text, source="telegram")
                            answer = mac if mac is not None else f"Sorry — {exc}"
                    self.resume = True
        finally:
            t.cancel()
        await self.send(chat, answer)
        # Let the Mac's Jarvis know what happened.
        await bus.send(self.worker.r, bus.PC_REPORTS, {"job": bus.new_id(), "status": "done", "via": "telegram",
                                                        "text": f"Telegram — you: “{text[:200]}” · Jarvis: {answer[:400]}"})

    # ── main loop ───────────────────────────────────────────────────────
    async def run(self) -> None:
        me = await self.call("getMe")
        log.info("Telegram bot @%s is running%s", me.get("username"), "" if self.owner else " (no TELEGRAM_ALLOWED_USER yet: message it to get your ID)")
        if self.owner and not self.greeted:
            self.greeted = True
            with contextlib.suppress(Exception):
                await self.send_owner("Jarvis on the home PC is online. Send /help to see what I can do.")
        while True:
            try:
                updates = await self.call("getUpdates", offset=self.offset, timeout=30, allowed_updates=["message", "callback_query"])
            except (httpx.HTTPError, RuntimeError) as exc:
                log.warning("Telegram poll failed (%s); retrying", exc)
                await asyncio.sleep(5)
                continue
            for u in updates:
                self.offset = u["update_id"] + 1
                try:
                    if "callback_query" in u:
                        await self.on_callback(u["callback_query"])
                    elif "message" in u:
                        asyncio.create_task(self.on_message(u["message"]))
                except Exception:  # noqa: BLE001
                    log.exception("Telegram update failed")

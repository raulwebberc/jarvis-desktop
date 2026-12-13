"""Jarvis home-PC worker.

Runs on the always-on home PC. It does jobs that the Mac's Jarvis (or you, via Telegram) send it,
and reports everything it does back to the Mac through the Redis job board (see bus.py).

Start it with:  uv run jarvis-worker
Needs JARVIS_REDIS_URL in ~/JARVIS/.env (and optionally TELEGRAM_BOT_TOKEN / TELEGRAM_ALLOWED_USER).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import platform
import socket
import time
from typing import Any

import psutil

from . import actions, approvals, bus
from .claude import run_claude
from .config import settings

log = logging.getLogger("jarvis.worker")
GROUP = "worker"
CONSUMER = socket.gethostname()
MAX_PARALLEL = 3


class Worker:
    def __init__(self) -> None:
        self.r = None
        self.running: dict[str, dict[str, Any]] = {}  # job id -> {"job", "task", "step"}
        self.sem = asyncio.Semaphore(MAX_PARALLEL)
        self.telegram = None  # set by the Telegram bot so reports can be mirrored there

    # ── reporting ───────────────────────────────────────────────────────
    async def report(self, job_id: str, status: str, text: str = "", **extra: Any) -> None:
        """Tell the Mac (and Telegram, if the job came from there) what's happening."""
        msg = {"job": job_id, "status": status, "text": text, "host": CONSUMER, **extra}
        await bus.send(self.r, bus.PC_REPORTS, msg)
        log.info("[%s] %s %s", job_id, status, text[:120])
        if self.telegram and status in ("done", "failed") and self.running.get(job_id, {}).get("job", {}).get("from") == "telegram":
            with contextlib.suppress(Exception):
                await self.telegram.job_report(self.running[job_id]["job"], status, text)

    async def _approval_bridge(self, ev: dict[str, Any]) -> None:
        """approvals.ask() on the PC -> show the Approve/Deny card on the Mac (and Telegram)."""
        if ev.get("type") == "approval":
            await bus.send(self.r, bus.PC_REPORTS, {"status": "approval", **{k: ev[k] for k in ("id", "title", "detail", "source", "expires")}})
        elif ev.get("type") == "approval_done":
            await bus.send(self.r, bus.PC_REPORTS, {"status": "approval_done", "id": ev["id"]})

    # ── doing jobs ──────────────────────────────────────────────────────
    async def do(self, job: dict[str, Any]) -> str:
        kind, target = job.get("type"), str(job.get("target") or "")
        jid = job["id"]

        def step(s: str) -> None:
            self.running.get(jid, {})["step"] = s
            asyncio.create_task(self.report(jid, "progress", s))

        if kind == "open_app":
            return await actions.open_app(target)
        if kind == "open_file":
            return await actions.open_path(target, source="pc")
        if kind == "open_website":
            return await actions.open_url(target)
        if kind == "run_command":
            return await actions.run_command(target, job.get("reason", ""), job.get("folder"), source="pc")
        if kind == "task":
            return await run_claude(target, job.get("folder"), bool(job.get("allow_edits")), step, source="pc")
        if kind == "status":
            return status_text()
        raise ValueError(f"Unknown job type '{kind}'. Known: {', '.join(bus.JOB_TYPES)}")

    async def run_job(self, msg_id: str | None, job: dict[str, Any]) -> None:
        """Run one job and report on it. msg_id is the job-board entry (None for jobs from Telegram)."""
        jid = job.get("id") or bus.new_id()
        job["id"] = jid
        async with self.sem:
            self.running[jid] = {"job": job, "step": "Starting"}
            self.running[jid]["task"] = asyncio.current_task()
            await self.report(jid, "started", job.get("title") or f"{job.get('type')}: {job.get('target', '')}"[:120])
            try:
                result = await self.do(job)
                await self.report(jid, "done", result)
            except asyncio.CancelledError:
                await self.report(jid, "failed", "Cancelled.")
            except Exception as exc:  # noqa: BLE001 - reported to the user
                await self.report(jid, "failed", str(exc) or type(exc).__name__)
            finally:
                self.running.pop(jid, None)
                if msg_id:
                    await self.r.xack(bus.PC_JOBS, GROUP, msg_id)

    async def jobs_loop(self) -> None:
        # Jobs that were in progress when the worker stopped are not re-run (a command could run twice).
        stale = await self.r.xreadgroup(GROUP, CONSUMER, {bus.PC_JOBS: "0"}, count=100)
        for _, entries in stale or []:
            for msg_id, fields in entries:
                job = bus.unpack(fields)
                await self.report(job.get("id", "?"), "failed", "The PC restarted before this job finished. Send it again if still needed.")
                await self.r.xack(bus.PC_JOBS, GROUP, msg_id)
        while True:
            res = await self.r.xreadgroup(GROUP, CONSUMER, {bus.PC_JOBS: ">"}, count=5, block=5000)
            for _, entries in res or []:
                for msg_id, fields in entries:
                    asyncio.create_task(self.run_job(msg_id, bus.unpack(fields)))

    async def control_loop(self) -> None:
        while True:
            res = await self.r.xreadgroup(GROUP, CONSUMER, {bus.PC_CONTROL: ">"}, count=10, block=5000)
            for _, entries in res or []:
                for msg_id, fields in entries:
                    c = bus.unpack(fields)
                    if c.get("action") == "approve":
                        approvals.answer(str(c.get("id")), bool(c.get("ok")))
                    elif c.get("action") == "cancel":
                        t = self.running.get(str(c.get("job")), {}).get("task")
                        if t:
                            t.cancel()
                    await self.r.xack(bus.PC_CONTROL, GROUP, msg_id)

    # ── asking the Mac ──────────────────────────────────────────────────
    async def mac_online(self) -> bool:
        return bool(await self.r.exists(bus.MAC_ALIVE))

    async def ask_mac(self, text: str, source: str = "telegram", timeout: float = 120) -> str | None:
        """Ask the Mac's Jarvis (bigger model, your to-dos/calendar). None if the Mac is offline."""
        return await ask_mac(self.r, text, source, timeout)

    async def phone_loop(self) -> None:
        """Messages the Mac wants on your phone (reminders etc.)."""
        while True:
            res = await self.r.xreadgroup(GROUP, CONSUMER, {bus.TELEGRAM_OUT: ">"}, count=10, block=5000)
            for _, entries in res or []:
                for msg_id, fields in entries:
                    if self.telegram:
                        with contextlib.suppress(Exception):
                            await self.telegram.send_owner(bus.unpack(fields).get("text", ""))
                    await self.r.xack(bus.TELEGRAM_OUT, GROUP, msg_id)

    # ── heartbeat ───────────────────────────────────────────────────────
    async def heartbeat(self) -> None:
        psutil.cpu_percent(None)
        while True:
            vm = psutil.virtual_memory()
            info = {"host": CONSUMER, "os": f"{platform.system()} {platform.release()}", "cpu": round(psutil.cpu_percent(None)),
                    "ram": round(vm.percent), "jobs": [{"id": k, "title": v["job"].get("title") or v["job"].get("type"), "step": v["step"]}
                                                     for k, v in self.running.items()],
                    "telegram": bool(self.telegram), "at": time.time()}
            await self.r.set(bus.PC_ALIVE, bus.pack(info)["data"], ex=bus.ALIVE_TTL)
            await asyncio.sleep(10)

    # ── main ────────────────────────────────────────────────────────────
    async def run(self) -> None:
        if not settings.redis_url:
            raise SystemExit("JARVIS_REDIS_URL is not set. Add it to ~/JARVIS/.env (see SETUP-PC.md).")
        delay = 2
        while True:
            try:
                self.r = await bus.connect(settings.redis_url)
                for stream in (bus.PC_JOBS, bus.PC_CONTROL, bus.TELEGRAM_OUT):
                    await bus.ensure_group(self.r, stream, GROUP)
                approvals.setup(self._approval_bridge)
                log.info("Connected to the job board as '%s'. Waiting for jobs…", CONSUMER)
                delay = 2
                tasks = [self.jobs_loop(), self.control_loop(), self.phone_loop(), self.heartbeat()]
                if settings.telegram_token:
                    if not self.telegram:
                        from .telegram import TelegramBot

                        self.telegram = TelegramBot(self)
                    tasks.append(self.telegram.run())
                await asyncio.gather(*tasks)
            except (OSError, ConnectionError) as exc:
                log.warning("Job board unreachable (%s). Retrying in %ss…", exc, delay)
            except Exception as exc:  # noqa: BLE001 - keep the worker alive
                if "Connection" not in type(exc).__name__ and "Timeout" not in type(exc).__name__:
                    log.exception("Worker error")
                else:
                    log.warning("Job board connection lost (%s). Retrying in %ss…", type(exc).__name__, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)


async def ask_mac(r, text: str, source: str = "pc", timeout: float = 120) -> str | None:
    """Ask the Mac's Jarvis a question through the job board. None if the Mac is offline or slow."""
    if not await r.exists(bus.MAC_ALIVE):
        return None
    qid = bus.new_id()
    await bus.send(r, bus.MAC_ASKS, {"id": qid, "text": text, "source": source})
    waited = 0
    while waited < timeout:  # short rounds: each must finish inside the connection's 30 s timeout
        res = await r.blpop(bus.answer_key(qid), timeout=20)
        if res:
            return res[1]
        waited += 20
    return None


def status_text() -> str:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("C:\\" if platform.system() == "Windows" else "/")
    up = time.time() - psutil.boot_time()
    return (f"{CONSUMER} ({platform.system()} {platform.release()}): CPU {psutil.cpu_percent(interval=0.5):.0f}%, "
            f"memory {vm.percent:.0f}% of {vm.total / 2**30:.0f} GB, disk {disk.percent:.0f}% used "
            f"({disk.free / 2**30:.0f} GB free), up {up / 3600:.1f} h.")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(Worker().run())


if __name__ == "__main__":
    main()

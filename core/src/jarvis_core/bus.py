"""The job board between the Mac (Jarvis) and the home PC (worker), on Redis.

Redis streams keep messages until they're read, so nothing is lost while one side is off:

  jarvis:pc:jobs      Mac -> PC   jobs to do                    (PC reads as group "worker")
  jarvis:pc:reports   PC  -> Mac  started / progress / done ... (Mac reads as group "mac")
  jarvis:pc:control   Mac -> PC   approve / deny / cancel        (PC reads as group "worker")
  jarvis:mac:asks     PC  -> Mac  "ask the Mac" questions        (Mac reads as group "mac")
  jarvis:mac:answer:<id>  Mac -> PC   the answer to one question (a list; the asker waits on it)
  jarvis:telegram:out Mac -> PC   messages to send to your phone (PC reads as group "worker")

  jarvis:pc:alive / jarvis:mac:alive   heartbeat keys that expire after 30 s
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

PC_JOBS = "jarvis:pc:jobs"
PC_REPORTS = "jarvis:pc:reports"
PC_CONTROL = "jarvis:pc:control"
MAC_ASKS = "jarvis:mac:asks"
TELEGRAM_OUT = "jarvis:telegram:out"


def answer_key(qid: str) -> str:
    return f"jarvis:mac:answer:{qid}"
PC_ALIVE = "jarvis:pc:alive"
MAC_ALIVE = "jarvis:mac:alive"
ALIVE_TTL = 30
MAXLEN = 2000  # keep streams from growing forever

# Job types the PC understands.
JOB_TYPES = {
    "open_app": "Open an app on the PC (target = app name)",
    "open_file": "Open a file or folder on the PC (target = path, folder name, or name to search)",
    "open_website": "Open a website on the PC (target = URL)",
    "run_command": "Run a PowerShell command on the PC (target = command; asks the user first)",
    "task": "A task in plain words for Claude on the PC: research, writing, reading files (target = instructions)",
    "status": "Report the PC's status: CPU, memory, disk, uptime",
}


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def pack(d: dict[str, Any]) -> dict[str, str]:
    return {"data": json.dumps(d), "at": str(time.time())}


def unpack(fields: dict[Any, Any]) -> dict[str, Any]:
    raw = fields.get("data") or fields.get(b"data") or "{}"
    if isinstance(raw, bytes):
        raw = raw.decode()
    try:
        return json.loads(raw)
    except ValueError:
        return {}


async def connect(url: str):
    import redis.asyncio as redis

    # Reads block for up to 5 s waiting for news, so the socket timeout must be longer than that.
    r = redis.from_url(url, decode_responses=True, socket_connect_timeout=5, socket_timeout=30,
                       socket_keepalive=True, health_check_interval=15)
    await r.ping()
    return r


async def ensure_group(r, stream: str, group: str) -> None:
    """Create the consumer group (reading from the start, so nothing sent while offline is missed)."""
    try:
        await r.xgroup_create(stream, group, id="0", mkstream=True)
    except Exception as exc:  # noqa: BLE001 - BUSYGROUP means it already exists
        if "BUSYGROUP" not in str(exc):
            raise


async def send(r, stream: str, data: dict[str, Any]) -> str:
    return await r.xadd(stream, pack(data), maxlen=MAXLEN, approximate=True)

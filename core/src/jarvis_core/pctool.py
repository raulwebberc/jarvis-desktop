"""`jarvis-tool`: the commands Claude can use on the home PC when answering Telegram.

  jarvis-tool open-app "Spotify"
  jarvis-tool open-file "Downloads"        (path, folder name, or a name to search for)
  jarvis-tool open-url "https://…"
  jarvis-tool find "resume"
  jarvis-tool status
  jarvis-tool ask-mac "What's on my calendar tomorrow?"   (to-dos, calendar, notes, reminders, the laptop)

Every action is reported to the Mac's Jarvis so it knows what happened.
Running arbitrary commands is deliberately NOT here: that goes through /run in Telegram (with approval).
"""

from __future__ import annotations

import asyncio
import sys

from . import actions, bus
from .config import settings

USAGE = __doc__ or ""


async def _report(text: str) -> None:
    if not settings.redis_url:
        return
    try:
        r = await bus.connect(settings.redis_url)
        await bus.send(r, bus.PC_REPORTS, {"job": bus.new_id(), "status": "done", "text": text, "via": "telegram"})
        await r.aclose()
    except Exception:  # noqa: BLE001 - reporting is best-effort
        pass


async def run(argv: list[str]) -> str:
    if len(argv) < 1 or argv[0] in ("-h", "--help", "help"):
        return USAGE
    cmd, arg = argv[0], " ".join(argv[1:]).strip()
    if cmd == "open-app":
        out = await actions.open_app(arg)
    elif cmd == "open-file":
        out = await actions.open_path(arg)
    elif cmd == "open-url":
        out = await actions.open_url(arg)
    elif cmd == "find":
        return await actions.find_files(arg)
    elif cmd == "status":
        from .worker import status_text

        return status_text()
    elif cmd == "ask-mac":
        from .worker import ask_mac

        if not settings.redis_url:
            return "No job board configured."
        r = await bus.connect(settings.redis_url)
        try:
            ans = await ask_mac(r, arg, source="telegram")
        finally:
            await r.aclose()
        return ans if ans is not None else "The Mac is offline (or didn't answer in time), so I can't check that right now."
    else:
        return f"Unknown command '{cmd}'.\n{USAGE}"
    await _report(f"(from Telegram) {out}")
    return out


def main() -> None:
    try:
        print(asyncio.run(run(sys.argv[1:])))
    except Exception as exc:  # noqa: BLE001 - print a plain error for Claude to read
        print(f"Error: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()

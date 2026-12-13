"""Jarvis's own calendar, reminders and scheduled routines.

- Events live in the calendar (optionally with a reminder before they start).
- Reminders fire once or on a repeat: a pop-up, a sound, spoken aloud (and on Telegram later).
- Routines run a prompt through Jarvis on a schedule, e.g. a weekday morning briefing.

Times are local wall-clock ISO strings like "2026-11-14T17:30".
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta
from typing import Any

from .store import _best, workspace

REPEATS = ["none", "hourly", "daily", "weekdays", "weekly", "monthly"]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _id() -> str:
    return uuid.uuid4().hex[:10]


def parse(when: str) -> datetime:
    """Accept '2026-11-14T17:30', '2026-11-14 17:30', '2026-11-14' or '17:30' (today, or tomorrow if past)."""
    w = (when or "").strip().replace(" ", "T", 1) if len((when or "").strip()) > 5 else (when or "").strip()
    try:
        if len(w) <= 5 and ":" in w:
            hh, mm = (int(x) for x in w.split(":"))
            dt = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
            return dt if dt > datetime.now() else dt + timedelta(days=1)
        return datetime.fromisoformat(w[:16]) if "T" in w else datetime.fromisoformat(w)
    except ValueError:
        raise ValueError(f"Couldn't understand the time '{when}'. Use a format like 2026-11-14T17:30.") from None


def fmt(dt: datetime) -> str:
    today = datetime.now().date()
    day = "today" if dt.date() == today else "tomorrow" if dt.date() == today + timedelta(days=1) else f"{dt.strftime('%a %b')} {dt.day}"
    return f"{day} {dt.strftime('%H:%M')}"


def next_after(dt: datetime, repeat: str) -> datetime | None:
    if repeat == "hourly":
        return dt + timedelta(hours=1)
    if repeat == "daily":
        return dt + timedelta(days=1)
    if repeat == "weekdays":
        nxt = dt + timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += timedelta(days=1)
        return nxt
    if repeat == "weekly":
        return dt + timedelta(weeks=1)
    if repeat == "monthly":
        month = dt.month % 12 + 1
        year = dt.year + (dt.month == 12)
        for day in (dt.day, 30, 29, 28):
            try:
                return dt.replace(year=year, month=month, day=day)
            except ValueError:
                continue
    return None


def _roll_forward(dt: datetime, repeat: str) -> datetime:
    """For repeating items whose first time is already past, move to the next future slot."""
    if repeat == "weekdays":
        while dt.weekday() >= 5:
            dt += timedelta(days=1)
    while dt <= datetime.now() and repeat != "none":
        nxt = next_after(dt, repeat)
        if not nxt:
            break
        dt = nxt
    return dt


# ── calendar ────────────────────────────────────────────────────────────
def add_event(title: str, start: str, end: str | None = None, notes: str = "", remind_minutes: float | None = None) -> dict:
    s = parse(start)
    e = parse(end) if end else s + timedelta(hours=1)
    if e <= s:
        e = s + timedelta(hours=1)
    workspace.snapshot()
    ev = {"id": _id(), "title": title.strip(), "start": s.isoformat(timespec="minutes"), "end": e.isoformat(timespec="minutes"),
          "notes": notes, "created": time.time()}
    workspace.state["events"].append(ev)
    workspace.state["events"].sort(key=lambda x: x["start"])
    if remind_minutes is not None and remind_minutes >= 0:
        at = s - timedelta(minutes=float(remind_minutes))
        if at > datetime.now():
            _add_schedule("reminder", f"{ev['title']} at {s.strftime('%H:%M')}", at, "none", event_id=ev["id"], snap=False)
    workspace.changed()
    return ev


def remove_event(query: str) -> dict:
    ev = next((e for e in workspace.state["events"] if e["id"] == query), None) or _best(workspace.state["events"], "title", query)
    if not ev:
        raise ValueError(f"No event matches '{query}'.")
    workspace.snapshot()
    workspace.state["events"].remove(ev)
    workspace.state["schedules"] = [x for x in workspace.state["schedules"] if x.get("event_id") != ev["id"]]
    workspace.changed()
    return ev


def events_between(a: datetime, b: datetime) -> list[dict]:
    return [e for e in workspace.state["events"] if e["end"] >= a.isoformat(timespec="minutes") and e["start"] < b.isoformat(timespec="minutes")]


def agenda_text(days: int = 7, start: str | None = None) -> str:
    a = parse(start).replace(hour=0, minute=0) if start else datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    evs = events_between(a, a + timedelta(days=max(1, days)))
    if not evs:
        return "No events in that period."
    return "\n".join(f"- {fmt(datetime.fromisoformat(e['start']))}–{e['end'][11:]} {e['title']}" + (f" ({e['notes']})" if e["notes"] else "") for e in evs)


# ── reminders and routines ──────────────────────────────────────────────
def _add_schedule(kind: str, text: str, at: datetime, repeat: str, snap: bool = True, **extra: Any) -> dict:
    if repeat not in REPEATS:
        raise ValueError(f"Repeat must be one of: {', '.join(REPEATS)}")
    at = _roll_forward(at, repeat) if at <= datetime.now() else at
    if at <= datetime.now():
        raise ValueError("That time has already passed.")
    if snap:
        workspace.snapshot()
    item = {"id": _id(), "kind": kind, "text": text.strip(), "next": at.isoformat(timespec="minutes"), "repeat": repeat,
            "enabled": True, "last_run": None, "created": time.time(), **extra}
    workspace.state["schedules"].append(item)
    workspace.state["schedules"].sort(key=lambda x: x["next"])
    if snap:
        workspace.changed()
    return item


def remind(text: str, at: str, repeat: str = "none") -> dict:
    return _add_schedule("reminder", text, parse(at), repeat or "none")


def routine(prompt: str, at: str, repeat: str = "daily", name: str = "") -> dict:
    """An instruction Jarvis carries out on a schedule. You approve its exact text once, when it's created."""
    return _add_schedule("routine", prompt, parse(at), repeat or "daily", name=name.strip() or prompt[:40],
                         approved=task_hash(prompt))


def task_hash(task: str) -> str:
    import hashlib
    return hashlib.sha256(task.strip().encode()).hexdigest()[:16]


def claude_routine(task: str, at: str, repeat: str = "daily", name: str = "", folder: str = "") -> dict:
    """A Claude job on a schedule. You approve its exact task once, when it's created."""
    return _add_schedule("claude", task, parse(at), repeat or "daily", name=name.strip() or task[:40],
                         folder=folder, approved=task_hash(task))


def cancel(query: str) -> dict:
    items = workspace.state["schedules"]
    item = next((x for x in items if x["id"] == query), None) or _best(items, "text", query) or _best(
        [x for x in items if x.get("name")], "name", query)
    if not item:
        raise ValueError(f"Nothing scheduled matches '{query}'.")
    workspace.snapshot()
    items.remove(item)
    workspace.changed()
    return item


def schedule_text() -> str:
    items = workspace.state["schedules"]
    if not items:
        return "Nothing scheduled."
    return "\n".join(
        f"- [{x['kind']}] {x.get('name') or x['text']} — next {fmt(datetime.fromisoformat(x['next']))}"
        + (f", repeats {x['repeat']}" if x["repeat"] != "none" else "") for x in items)


def due() -> list[dict]:
    """Items whose time has come. Advances repeating ones and removes one-off ones."""
    now = datetime.now().isoformat(timespec="minutes")
    fired = [x for x in workspace.state["schedules"] if x["enabled"] and x["next"] <= now]
    if not fired:
        return []
    for x in fired:
        x["last_run"] = time.time()
        nxt = next_after(datetime.fromisoformat(x["next"]), x["repeat"])
        if nxt:
            x["next"] = _roll_forward(nxt, x["repeat"]).isoformat(timespec="minutes")
        else:
            workspace.state["schedules"].remove(x)
    workspace.state["schedules"].sort(key=lambda x: x["next"])
    workspace.changed()
    return fired

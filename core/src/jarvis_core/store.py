"""The workspace: every window on the Jarvis desktop plus the data they show.

All positions are fractions (0..1) of the free desktop area, so layouts adapt to
any screen size. Every change can be undone. State is saved to data/workspace.json.
"""

from __future__ import annotations

import copy
import difflib
import json
import math
import os
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("JARVIS_DATA_DIR", Path(__file__).resolve().parents[3] / "data"))
STATE_FILE = DATA_DIR / "workspace.json"

# Default size (w, h) for each window type, as fractions of the desktop.
WINDOW_TYPES: dict[str, tuple[float, float]] = {
    "core": (0.30, 0.46),
    "system": (0.20, 0.34),
    "activity": (0.26, 0.34),
    "todo": (0.22, 0.44),
    "notes": (0.26, 0.46),
    "news": (0.27, 0.56),
    "projects": (0.27, 0.46),
    "tasks": (0.23, 0.44),
    "timer": (0.17, 0.24),
    "clock": (0.20, 0.22),
    "tv": (0.34, 0.40),
    "agents": (0.26, 0.42),
    "calendar": (0.26, 0.48),
    "pc": (0.22, 0.38),
    "weather": (0.25, 0.52),
}
TITLES = {
    "core": "Core", "system": "System", "activity": "Activity", "todo": "To-do", "notes": "Notes",
    "news": "News", "projects": "Projects", "tasks": "Tasks", "timer": "Timer", "clock": "Clock",
    "tv": "Live TV", "agents": "Agents", "calendar": "Calendar", "pc": "Home PC", "weather": "Weather",
}
POSITIONS = ["center", "left", "right", "top", "bottom", "top-left", "top-right", "bottom-left", "bottom-right"]
SIZES = {"small": 0.75, "medium": 1.0, "large": 1.45}
LAYOUTS = ["grid", "columns", "focus", "stack"]
M = 0.015  # margin between windows and edges

Listener = Callable[[], None]


def _id() -> str:
    return uuid.uuid4().hex[:8]


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _best(items: list[dict], key: str, query: str) -> dict | None:
    """Find the item whose `key` best matches `query` (id, exact, substring, then fuzzy)."""
    q = query.strip().lower()
    if not q:
        return None
    for it in items:
        if it.get("id") == query:
            return it
    for it in items:
        if str(it.get(key, "")).lower() == q:
            return it
    for it in items:
        if q in str(it.get(key, "")).lower():
            return it
    names = [str(it.get(key, "")).lower() for it in items]
    match = difflib.get_close_matches(q, names, n=1, cutoff=0.5)
    return items[names.index(match[0])] if match else None


def _empty() -> dict[str, Any]:
    return {"windows": [], "todos": [], "notes": [], "projects": [], "layouts": {}, "events": [], "schedules": []}


class Workspace:
    def __init__(self) -> None:
        self.state = _empty()
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self.listeners: list[Listener] = []
        self.extra: dict[str, Any] = {}  # live data not saved to disk (e.g. news)
        self._last_snap: dict[str, float] = {}
        self.load()

    # ── persistence & notifications ─────────────────────────────────────
    def load(self) -> None:
        try:
            data = json.loads(STATE_FILE.read_text())
            self.state = {**_empty(), **data}
        except (OSError, ValueError):
            self.state = _empty()
        if not self.state["windows"]:
            self.default_layout()

    _save_lock = threading.Lock()

    def save(self) -> None:
        """Write the state safely; research jobs save from other threads, so saves take turns."""
        with self._save_lock:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = STATE_FILE.with_name(f"workspace.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(self.state, indent=1))
            tmp.replace(STATE_FILE)

    def changed(self) -> None:
        self.save()
        for fn in list(self.listeners):
            fn()

    def snapshot(self, key: str | None = None, min_gap: float = 0.0) -> None:
        """Remember the current state for undo. `key`+`min_gap` coalesce rapid edits."""
        now = time.time()
        if key and now - self._last_snap.get(key, 0) < min_gap:
            self._last_snap[key] = now
            return
        if key:
            self._last_snap[key] = now
        snap = {k: copy.deepcopy(v) for k, v in self.state.items() if k != "layouts"}
        self.undo_stack.append(snap)
        del self.undo_stack[:-60]
        self.redo_stack.clear()

    def _restore(self, src: list[dict], dst: list[dict]) -> bool:
        if not src:
            return False
        dst.append({k: copy.deepcopy(v) for k, v in self.state.items() if k != "layouts"})
        self.state.update(src.pop())
        self.changed()
        return True

    def undo(self) -> bool:
        return self._restore(self.undo_stack, self.redo_stack)

    def redo(self) -> bool:
        return self._restore(self.redo_stack, self.undo_stack)

    def public(self) -> dict[str, Any]:
        return {
            **{k: v for k, v in self.state.items() if k != "layouts"},
            "layouts": sorted(self.state["layouts"].keys()),
            "can_undo": bool(self.undo_stack),
            "can_redo": bool(self.redo_stack),
            **self.extra,
        }

    # ── windows ─────────────────────────────────────────────────────────
    @property
    def windows(self) -> list[dict]:
        return self.state["windows"]

    def _top_z(self) -> int:
        return max((w["z"] for w in self.windows), default=0) + 1

    def find_window(self, query: str) -> dict | None:
        q = query.strip().lower()
        for w in sorted(self.windows, key=lambda w: -w["z"]):
            if w["id"] == query or w["type"] == q:
                return w
        return _best(self.windows, "title", query)

    @staticmethod
    def _place(position: str, w: float, h: float) -> tuple[float, float]:
        cx, cy = (1 - w) / 2, (1 - h) / 2
        left, right, top, bottom = M, 1 - w - M, M, 1 - h - M
        return {
            "center": (cx, cy), "left": (left, cy), "right": (right, cy), "top": (cx, top), "bottom": (cx, bottom),
            "top-left": (left, top), "top-right": (right, top), "bottom-left": (left, bottom), "bottom-right": (right, bottom),
        }.get(position, (cx, cy))

    def _free_spot(self, w: float, h: float) -> tuple[float, float]:
        """Pick the candidate spot that overlaps existing windows the least."""
        best, best_overlap = (M, M), math.inf
        steps = 12
        for i in range(steps + 1):
            for j in range(steps + 1):
                x, y = M + (1 - w - 2 * M) * i / steps, M + (1 - h - 2 * M) * j / steps
                ov = sum(
                    max(0, min(x + w, o["x"] + o["w"]) - max(x, o["x"])) * max(0, min(y + h, o["y"] + o["h"]) - max(y, o["y"]))
                    for o in self.windows
                )
                if ov < best_overlap - 1e-6:
                    best, best_overlap = (x, y), ov
        return best

    def open_window(self, type_: str, position: str | None = None, size: str | None = None,
                    title: str | None = None, props: dict | None = None, snap: bool = True) -> dict:
        if type_ not in WINDOW_TYPES:
            raise ValueError(f"unknown window type '{type_}'. Types: {', '.join(WINDOW_TYPES)}")
        props = props or {}
        # Re-use an existing window showing the same thing instead of duplicating it.
        for win in self.windows:
            if win["type"] == type_ and win["props"] == props and type_ not in ("timer",):
                if snap:
                    self.snapshot()
                if position or size:
                    self._move(win, position or "keep", size)
                win["z"] = self._top_z()
                self.changed()
                return win
        if snap:
            self.snapshot()
        dw, dh = WINDOW_TYPES[type_]
        k = SIZES.get(size or "medium", 1.0)
        w, h = _clamp(dw * k, 0.12, 1 - 2 * M), _clamp(dh * k, 0.14, 1 - 2 * M)
        x, y = self._place(position, w, h) if position in POSITIONS else self._free_spot(w, h)
        win = {"id": _id(), "type": type_, "title": title or TITLES[type_], "x": x, "y": y, "w": w, "h": h,
               "z": self._top_z(), "props": props}
        self.windows.append(win)
        self.changed()
        return win

    def _move(self, win: dict, position: str, size: str | None) -> None:
        if size in SIZES:
            dw, dh = WINDOW_TYPES[win["type"]]
            win["w"] = _clamp(dw * SIZES[size], 0.12, 1 - 2 * M)
            win["h"] = _clamp(dh * SIZES[size], 0.14, 1 - 2 * M)
        if position in POSITIONS:
            win["x"], win["y"] = self._place(position, win["w"], win["h"])
        win["x"] = _clamp(win["x"], 0, 1 - win["w"])
        win["y"] = _clamp(win["y"], 0, 1 - win["h"])

    def move_window(self, query: str, position: str | None = None, size: str | None = None) -> dict:
        win = self.find_window(query)
        if not win:
            raise ValueError(f"no open window matches '{query}'")
        self.snapshot()
        self._move(win, position or "keep", size)
        win["z"] = self._top_z()
        self.changed()
        return win

    def set_geometry(self, win_id: str, x: float, y: float, w: float, h: float) -> None:
        """User dragged or resized a window."""
        win = next((w_ for w_ in self.windows if w_["id"] == win_id), None)
        if not win:
            return
        self.snapshot()
        win["w"], win["h"] = _clamp(w, 0.1, 1), _clamp(h, 0.12, 1)
        win["x"], win["y"] = _clamp(x, 0, 1 - win["w"]), _clamp(y, 0, 1 - win["h"])
        self.changed()

    def focus(self, win_id: str) -> None:
        win = next((w for w in self.windows if w["id"] == win_id), None)
        if win and win["z"] != self._top_z() - 1:
            win["z"] = self._top_z()
            self.changed()

    def close_window(self, query: str) -> list[str]:
        if query.strip().lower() == "all":
            closed = [w["title"] for w in self.windows]
            self.snapshot()
            self.windows.clear()
        else:
            win = self.find_window(query)
            if not win:
                raise ValueError(f"no open window matches '{query}'")
            self.snapshot()
            self.windows.remove(win)
            closed = [win["title"]]
        self.changed()
        return closed

    def arrange(self, layout: str, focus: str | None = None) -> None:
        wins = sorted(self.windows, key=lambda w: w["z"])
        if not wins:
            return
        self.snapshot()
        n = len(wins)
        if layout == "focus":
            main = self.find_window(focus) if focus else next((w for w in wins if w["type"] == "core"), wins[-1])
            main = main or wins[-1]
            others = [w for w in wins if w is not main]
            side = 0.26 if others else 0
            main.update(x=M, y=M, w=1 - side - 2 * M - (M if others else 0), h=1 - 2 * M)
            for i, w in enumerate(others):
                hh = (1 - M * (len(others) + 1)) / len(others)
                w.update(x=1 - side - M, y=M + i * (hh + M), w=side, h=hh)
        elif layout == "stack":
            for i, w in enumerate(wins):
                dw, dh = WINDOW_TYPES[w["type"]]
                w.update(w=dw, h=dh, x=_clamp(0.08 + i * 0.035, 0, 1 - dw), y=_clamp(0.05 + i * 0.05, 0, 1 - dh))
        else:  # grid / columns
            cols = n if layout == "columns" else math.ceil(math.sqrt(n * 1.6))
            rows = math.ceil(n / cols)
            cw, rh = (1 - M * (cols + 1)) / cols, (1 - M * (rows + 1)) / rows
            for i, w in enumerate(wins):
                r, c = divmod(i, cols)
                w.update(x=M + c * (cw + M), y=M + r * (rh + M), w=cw, h=rh)
        self.changed()

    def default_layout(self) -> None:
        self.state["windows"] = []
        self.open_window("core", "left", snap=False)
        self.open_window("system", "top-right", snap=False)
        self.open_window("activity", "bottom-right", snap=False)
        self.open_window("todo", "center", snap=False)

    def save_layout(self, name: str) -> None:
        self.state["layouts"][name.strip()] = copy.deepcopy(self.windows)
        self.changed()

    def load_layout(self, name: str) -> str:
        names = [{"id": k, "name": k} for k in self.state["layouts"]]
        hit = _best(names, "name", name)
        if not hit:
            raise ValueError(f"no saved layout called '{name}'. Saved: {', '.join(self.state['layouts']) or 'none'}")
        self.snapshot()
        self.state["windows"] = copy.deepcopy(self.state["layouts"][hit["id"]])
        self.changed()
        return hit["id"]

    def ensure_open(self, type_: str, props: dict | None = None) -> None:
        if not any(w["type"] == type_ and (props is None or w["props"] == props) for w in self.windows):
            self.open_window(type_, props=props or {}, snap=False)

    # ── todos ───────────────────────────────────────────────────────────
    def add_todo(self, text: str, list_: str = "Today") -> dict:
        self.snapshot()
        item = {"id": _id(), "text": text.strip(), "done": False, "list": list_ or "Today", "created": time.time()}
        self.state["todos"].append(item)
        self.ensure_open("todo")
        self.changed()
        return item

    def set_todo(self, query: str, done: bool | None = None, remove: bool = False) -> dict:
        todos = self.state["todos"]
        item = _best([t for t in todos if not t["done"]] or todos, "text", query) or _best(todos, "text", query)
        if not item:
            raise ValueError(f"no to-do matches '{query}'")
        self.snapshot()
        if remove:
            todos.remove(item)
        elif done is not None:
            item["done"] = done
        self.changed()
        return item

    def clear_done_todos(self) -> int:
        before = len(self.state["todos"])
        self.snapshot()
        self.state["todos"] = [t for t in self.state["todos"] if not t["done"]]
        self.changed()
        return before - len(self.state["todos"])

    # ── notes ───────────────────────────────────────────────────────────
    def add_note(self, title: str, content: str) -> dict:
        """Always create a new note (used for agent results, so nothing gets overwritten)."""
        self.snapshot()
        note = {"id": _id(), "title": title.strip() or "Untitled", "content": content, "updated": time.time()}
        self.state["notes"].append(note)
        self.changed()
        return note

    def show_note(self, note_id: str) -> None:
        """Show a note in the Notes window (opening one if needed)."""
        note = next((n for n in self.state["notes"] if n["id"] == note_id), None)
        if not note:
            return
        win = next((w for w in self.windows if w["type"] == "notes"), None)
        if win:
            win["props"], win["title"] = {"note_id": note_id}, note["title"]
            win["z"] = self._top_z()
            self.changed()
        else:
            self.open_window("notes", title=note["title"], props={"note_id": note_id}, snap=False)

    def write_note(self, title: str, content: str, append: bool = False, open_it: bool = True) -> dict:
        self.snapshot()
        note = _best(self.state["notes"], "title", title) if title else None
        if note and append:
            note["content"] = (note["content"].rstrip() + "\n" + content).strip()
        elif note:
            note["content"] = content
        else:
            note = {"id": _id(), "title": title.strip() or "Untitled", "content": content}
            self.state["notes"].append(note)
        note["updated"] = time.time()
        if open_it:
            self.ensure_open("notes", {"note_id": note["id"]})
            for w in self.windows:
                if w["props"].get("note_id") == note["id"]:
                    w["title"] = note["title"]
        self.changed()
        return note

    def edit_note(self, note_id: str, title: str | None, content: str | None) -> None:
        note = next((n for n in self.state["notes"] if n["id"] == note_id), None)
        if not note:
            return
        self.snapshot(key=f"note:{note_id}", min_gap=8)
        if title is not None:
            note["title"] = title
            for w in self.windows:
                if w["props"].get("note_id") == note_id:
                    w["title"] = title or "Untitled"
        if content is not None:
            note["content"] = content
        note["updated"] = time.time()
        self.changed()

    def delete_note(self, note_id: str) -> None:
        self.snapshot()
        self.state["notes"] = [n for n in self.state["notes"] if n["id"] != note_id]
        self.state["windows"] = [w for w in self.windows if w["props"].get("note_id") != note_id]
        self.changed()

    # ── projects & tasks ────────────────────────────────────────────────
    def create_project(self, name: str, description: str = "") -> dict:
        existing = _best(self.state["projects"], "name", name)
        if existing and existing["name"].lower() == name.strip().lower():
            return existing
        self.snapshot()
        p = {"id": _id(), "name": name.strip(), "description": description, "status": "active", "tasks": []}
        self.state["projects"].append(p)
        self.ensure_open("projects")
        self.changed()
        return p

    def project(self, query: str) -> dict:
        p = _best(self.state["projects"], "name", query)
        if not p:
            names = ", ".join(x["name"] for x in self.state["projects"]) or "none"
            raise ValueError(f"no project matches '{query}'. Projects: {names}")
        return p

    def add_task(self, project: str, text: str, due: str | None = None) -> dict:
        p = self.project(project) if self.state["projects"] else self.create_project(project)
        self.snapshot()
        t = {"id": _id(), "text": text.strip(), "done": False, "due": due or None}
        p["tasks"].append(t)
        self.ensure_open("tasks")
        self.changed()
        return t

    def set_task(self, project: str | None, query: str, done: bool | None = None, remove: bool = False) -> dict:
        projects = [self.project(project)] if project else self.state["projects"]
        pairs = [(p, t) for p in projects for t in p["tasks"]]
        hit = _best([dict(t, _p=i) for i, (_, t) in enumerate(pairs)], "text", query)
        if not hit:
            raise ValueError(f"no task matches '{query}'")
        p, t = pairs[hit["_p"]]
        self.snapshot()
        if remove:
            p["tasks"].remove(t)
        elif done is not None:
            t["done"] = done
        self.changed()
        return t

    def set_project_status(self, project: str, status: str) -> dict:
        p = self.project(project)
        self.snapshot()
        p["status"] = status
        self.changed()
        return p

    # ── timers ──────────────────────────────────────────────────────────
    def set_timer(self, minutes: float, label: str = "Timer") -> dict:
        secs = int(_clamp(minutes, 0.1, 24 * 60) * 60)
        return self.open_window(
            "timer", title=label or "Timer",
            props={"ends_at": int((time.time() + secs) * 1000), "duration_s": secs, "label": label or "Timer"},
        )

    # ── live TV ─────────────────────────────────────────────────────────
    def set_tv(self, channel: str | None = None, name: str | None = None, muted: bool | None = None,
               volume: float | None = None, position: str | None = None, size: str | None = None,
               win_id: str | None = None, snap: bool = True) -> dict:
        """Open the Live TV window, or change what the existing one plays."""
        win = next((w for w in self.windows if w["type"] == "tv" and (win_id is None or w["id"] == win_id)), None)
        if not win:
            win = self.open_window("tv", position, size, title=name, props={"channel": channel or "dw", "muted": True, "volume": 0.8}, snap=snap)
            return win
        if snap:
            self.snapshot()
        if channel:
            win["props"]["channel"] = channel
            win["title"] = name or win["title"]
        if muted is not None:
            win["props"]["muted"] = bool(muted)
        if volume is not None:
            win["props"]["volume"] = _clamp(float(volume), 0, 1)
        if position or size:
            self._move(win, position or "keep", size)
        win["z"] = self._top_z()
        self.changed()
        return win

    # ── summary for the AI's context ────────────────────────────────────
    def summary(self) -> str:
        lines = ["Open windows (top-most last):"]
        for w in sorted(self.windows, key=lambda w: w["z"]):
            lines.append(f"- {w['title']} [{w['type']}, id {w['id']}] at x={w['x']:.2f} y={w['y']:.2f} size {w['w']:.2f}x{w['h']:.2f}")
        if not self.windows:
            lines.append("- (none)")
        open_todos = [t for t in self.state["todos"] if not t["done"]]
        lines.append(f"To-dos open: {len(open_todos)}" + (": " + "; ".join(t["text"] for t in open_todos[:12]) if open_todos else ""))
        if self.state["projects"]:
            lines.append("Projects: " + "; ".join(
                f"{p['name']} ({sum(t['done'] for t in p['tasks'])}/{len(p['tasks'])} tasks done, {p['status']})"
                for p in self.state["projects"]))
        if self.state["notes"]:
            lines.append("Notes: " + "; ".join(n["title"] for n in self.state["notes"][:15]))
        if self.state["layouts"]:
            lines.append("Saved layouts: " + ", ".join(self.state["layouts"]))
        soon = [e for e in self.state.get("events", []) if e["start"][:10] <= time.strftime("%Y-%m-%d", time.localtime(time.time() + 2 * 86400))
                and e["end"] >= time.strftime("%Y-%m-%dT%H:%M")]
        if soon:
            lines.append("Calendar (next 2 days): " + "; ".join(f"{e['start'].replace('T', ' ')} {e['title']}" for e in soon[:10]))
        from . import weather
        if line := weather.brief(self.extra.get("weather")):
            lines.append(line)
        elif not self.state.get("home"):
            lines.append("Home location for weather: not set (ask the user's city, then call set_home_location).")
        if self.state.get("schedules"):
            lines.append(f"Scheduled reminders/routines: {len(self.state['schedules'])} (use list_schedule for details)")
        return "\n".join(lines)


workspace = Workspace()

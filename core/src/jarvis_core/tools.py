"""Tools the AI can call to control the desktop and manage your data."""

from __future__ import annotations

from typing import Any

from . import actions, agents, approvals, bus, channels, news, schedule, weather
from . import prefs as P
from .store import LAYOUTS, POSITIONS, SIZES, WINDOW_TYPES, workspace


def _fn(name: str, desc: str, props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required or []}}}


S = {"type": "string"}
POS = {"type": "string", "enum": POSITIONS, "description": "Where on the desktop"}
SIZE = {"type": "string", "enum": list(SIZES), "description": "Window size"}

TOOLS: list[dict[str, Any]] = [
    _fn("open_window", "Open (or bring forward) a window on the desktop.", {
        "type": {"type": "string", "enum": list(WINDOW_TYPES)}, "position": POS, "size": SIZE,
        "news_source": {"type": "string", "enum": list(news.FEEDS), "description": "Only for news windows"},
    }, ["type"]),
    _fn("close_window", "Close a window by its type, title or id. Use 'all' to close everything.", {"window": S}, ["window"]),
    _fn("move_window", "Move and/or resize an open window.", {"window": S, "position": POS, "size": SIZE}, ["window"]),
    _fn("arrange_windows", "Rearrange all open windows into a layout.", {
        "layout": {"type": "string", "enum": LAYOUTS}, "focus": {"type": "string", "description": "Window to make biggest (focus layout)"},
    }, ["layout"]),
    _fn("save_layout", "Save the current window arrangement under a name.", {"name": S}, ["name"]),
    _fn("load_layout", "Restore a saved window arrangement.", {"name": S}, ["name"]),
    _fn("undo", "Undo the last change to the desktop or data.", {}),
    _fn("add_todo", "Add an item to the to-do list.", {"text": S, "list": {"type": "string", "description": "List name, default Today"}}, ["text"]),
    _fn("complete_todo", "Mark a to-do as done (or not done).", {"text": S, "done": {"type": "boolean"}}, ["text"]),
    _fn("remove_todo", "Delete a to-do item.", {"text": S}, ["text"]),
    _fn("write_note", "Create or update a note and show it.", {"title": S, "content": S, "append": {"type": "boolean"}}, ["title", "content"]),
    _fn("create_project", "Create a project.", {"name": S, "description": S}, ["name"]),
    _fn("add_task", "Add a task to a project.", {"project": S, "text": S, "due": {"type": "string", "description": "Optional due date, e.g. 2026-11-20"}}, ["project", "text"]),
    _fn("complete_task", "Mark a project task as done.", {"project": S, "text": S}, ["text"]),
    _fn("set_timer", "Start a countdown timer window.", {"minutes": {"type": "number"}, "label": S}, ["minutes"]),
    _fn("get_news", "Fetch current headlines and show the news window.", {"source": {"type": "string", "enum": list(news.FEEDS)}}),
    _fn("watch_tv", "Open the Live TV window or switch its live news channel. Starts muted unless you set muted=false.", {
        "channel": {"type": "string", "enum": list(channels.CHANNELS),
                    "description": "; ".join(f"{k} = {c['name']}" for k, c in channels.CHANNELS.items())},
        "position": POS, "size": SIZE,
        "muted": {"type": "boolean", "description": "false to turn the sound on"},
        "volume": {"type": "number", "description": "0 to 100"},
    }),
    _fn("open_app", "Open (launch) an app installed on this computer, e.g. Spotify, Safari, Notes.", {"name": S}, ["name"]),
    _fn("open_file", "Open a file or folder with its default app. Accepts a path, a folder like Downloads, or a name to search for.", {"query": S}, ["query"]),
    _fn("find_files", "Search the user's folders for files or folders by name, without opening them.", {"query": S}, ["query"]),
    _fn("open_website", "Open a web address in the browser.", {"url": S}, ["url"]),
    _fn("run_command", "Run a terminal command on this computer. The user must approve it first; only use when no other tool fits.", {
        "command": S, "reason": {"type": "string", "description": "One sentence: why this command"},
        "folder": {"type": "string", "description": "Folder to run in (default: home)"},
    }, ["command", "reason"]),
    _fn("research", "Start a background web-research job (searches and reads pages, ~20-60 s). Use for questions needing current or factual info from the web. The answer arrives later in the chat and is saved as a note.", {
        "question": {"type": "string", "description": "The full question, with any context the user gave"},
    }, ["question"]),
    _fn("ask_claude", "Hand a hard task to Claude (a much stronger AI) in the background: deep research, writing, analysing documents, code. The result arrives later in the chat and is saved as a note.", {
        "task": {"type": "string", "description": "Complete instructions for Claude"},
        "folder": {"type": "string", "description": "Folder Claude may read (default ~/Documents)"},
        "allow_edits": {"type": "boolean", "description": "True only if the user wants Claude to create or change files (asks for approval)"},
    }, ["task"]),
    _fn("agent_status", "List background agent jobs (research, Claude, PC jobs) and what they're doing.", {}),
    _fn("cancel_agent", "Stop a running background agent job.", {"job": {"type": "string", "description": "Job id or part of its title"}}, ["job"]),
    _fn("add_event", "Add an event to Jarvis's calendar.", {
        "title": S, "start": {"type": "string", "description": "Local start time, ISO like 2026-11-14T17:30"},
        "end": {"type": "string", "description": "Optional end time (default: 1 hour after start)"},
        "notes": S, "remind_minutes_before": {"type": "number", "description": "Optional: also remind this many minutes before"},
    }, ["title", "start"]),
    _fn("list_events", "List calendar events.", {
        "start": {"type": "string", "description": "First day, e.g. 2026-11-14 (default today)"},
        "days": {"type": "number", "description": "How many days (default 7)"},
    }),
    _fn("remove_event", "Delete a calendar event.", {"title": S}, ["title"]),
    _fn("remind_me", "Set a reminder: at the time, Jarvis pops it up and says it out loud.", {
        "text": S, "at": {"type": "string", "description": "Local time, ISO like 2026-11-14T17:30, or HH:MM"},
        "repeat": {"type": "string", "enum": schedule.REPEATS},
    }, ["text", "at"]),
    _fn("schedule_routine", "Schedule Jarvis to carry out an instruction at a time, e.g. a morning briefing every weekday at 08:00.", {
        "instruction": {"type": "string", "description": "What Jarvis should do when it runs, written as a request"},
        "at": {"type": "string", "description": "First run, local ISO time or HH:MM"},
        "repeat": {"type": "string", "enum": schedule.REPEATS}, "name": {"type": "string", "description": "Short name"},
    }, ["instruction", "at"]),
    _fn("schedule_claude", "Schedule a recurring task for Claude (much stronger than you) — deep research, market briefs, reports. The user approves the exact task once now; then it runs on schedule unattended, and results are posted in the chat, saved to notes and to the JARVIS/documents folder, and sent to the phone.", {
        "task": {"type": "string", "description": "Complete, self-contained instructions for Claude (it can't ask questions)"},
        "at": {"type": "string", "description": "First run, local ISO time or HH:MM"},
        "repeat": {"type": "string", "enum": schedule.REPEATS},
        "name": {"type": "string", "description": "Short name, e.g. 'Morning market brief'"},
    }, ["task", "at"]),
    _fn("list_schedule", "List reminders and scheduled routines.", {}),
    _fn("cancel_schedule", "Cancel a reminder or routine.", {"which": {"type": "string", "description": "Its text or name"}}, ["which"]),
    _fn("send_to_pc", "Send a job to the user's home Windows PC. It runs there and reports back (results arrive later in the chat). " +
        "Types: " + "; ".join(f"{k} = {v}" for k, v in bus.JOB_TYPES.items()), {
        "type": {"type": "string", "enum": list(bus.JOB_TYPES)},
        "target": {"type": "string", "description": "App name, path, URL, command or task instructions"},
        "reason": {"type": "string", "description": "For run_command: one sentence why"},
        "folder": {"type": "string", "description": "Optional folder on the PC"},
        "allow_edits": {"type": "boolean", "description": "For task: let Claude change files on the PC (asks first)"},
    }, ["type"]),
    _fn("pc_status", "Is the home PC online, and what is it doing right now?", {}),
    _fn("get_weather", "Current weather and forecast; also shows the Weather window. Leave place empty for the user's home.", {
        "place": {"type": "string", "description": "Optional city, e.g. 'Lisbon' or 'Paris, Texas'"},
        "days": {"type": "number", "description": "Days of forecast to describe (1-7, default 1)"},
    }),
    _fn("set_home_location", "Save the user's home city, used for weather and the morning briefing.", {"place": S}, ["place"]),
    _fn("set_appearance", "Change how Jarvis looks: base theme, accent colour, glass strength, background grid; save or load a named theme; turn desktop mode (Jarvis as the desktop background, behind other windows) on or off.", {
        "base": {"type": "string", "enum": list(P.BASES)},
        "accent": {"type": "string", "description": "Colour name (" + ", ".join(P.ACCENTS) + ") or hex like #ff8800"},
        "glass": {"type": "number", "description": "Glass strength 0 (clear) to 100 (frosted)"},
        "grid": {"type": "boolean", "description": "Show the blueprint grid"},
        "save_as": {"type": "string", "description": "Save the resulting look under this name"},
        "load": {"type": "string", "description": "Switch to a saved theme by name"},
        "desktop_mode": {"type": "boolean"},
    }),
    _fn("set_voice_pause", "Change how long Jarvis waits in silence before it stops listening to the user (e.g. 'give me more time to talk').", {
        "seconds": {"type": "number", "description": "0.6 to 4 seconds; default 1.8"},
    }, ["seconds"]),
    _fn("set_brain", "Switch which AI powers Jarvis: 'local' (private, free, on this Mac), 'claude' (Anthropic API) or 'openai'. Only when the user asks.", {
        "provider": {"type": "string", "enum": ["local", "claude", "openai"]},
        "model": {"type": "string", "description": "Optional model, e.g. 'opus', 'sonnet', 'haiku', or an OpenAI model id"},
    }, ["provider"]),
    _fn("set_voice", "Change how Jarvis's voice sounds: 'local' (free, on this Mac) or 'elevenlabs' (more natural, uses ElevenLabs credits), optionally a voice name (George, Daniel, Callum, Brian, Adam, Charlie, Alice, Lily, Rachel) or voice ID. Only when the user asks.", {
        "engine": {"type": "string", "enum": ["local", "elevenlabs"]},
        "voice": {"type": "string", "description": "Optional ElevenLabs voice name or ID"},
    }, ["engine"]),
    _fn("tv_sound", "Mute, unmute or set the volume of the Live TV window.", {
        "muted": {"type": "boolean"}, "volume": {"type": "number", "description": "0 to 100"},
    }),
]


def _w(win: dict) -> str:
    return f"{win['title']} (id {win['id']})"


async def run_tool(name: str, args: dict[str, Any]) -> str:
    """Execute one tool call and return a short result for the model."""
    ws = workspace
    a = args or {}
    if name == "open_window" and a.get("type") == "tv":
        name, a = "watch_tv", {"position": a.get("position"), "size": a.get("size")}
    if name == "open_window":
        props = {"source": a["news_source"]} if a.get("type") == "news" and a.get("news_source") else {}
        if a.get("type") == "news":
            await refresh_news(props.get("source", "world"))
        win = ws.open_window(a.get("type", ""), a.get("position"), a.get("size"), props=props)
        return f"Opened {_w(win)}."
    if name == "close_window":
        return f"Closed: {', '.join(ws.close_window(str(a.get('window', ''))))}."
    if name == "move_window":
        return f"Moved {_w(ws.move_window(str(a.get('window', '')), a.get('position'), a.get('size')))}."
    if name == "arrange_windows":
        ws.arrange(a.get("layout", "grid"), a.get("focus"))
        return f"Arranged {len(ws.windows)} windows as {a.get('layout', 'grid')}."
    if name == "save_layout":
        ws.save_layout(a["name"])
        return f"Saved layout '{a['name']}'."
    if name == "load_layout":
        return f"Loaded layout '{ws.load_layout(a['name'])}'."
    if name == "undo":
        return "Undone." if ws.undo() else "Nothing to undo."
    if name == "add_todo":
        t = ws.add_todo(a["text"], a.get("list") or "Today")
        return f"Added to-do '{t['text']}'."
    if name == "complete_todo":
        t = ws.set_todo(a["text"], done=a.get("done", True))
        return f"Marked '{t['text']}' {'done' if t['done'] else 'not done'}."
    if name == "remove_todo":
        return f"Removed '{ws.set_todo(a['text'], remove=True)['text']}'."
    if name == "write_note":
        n = ws.write_note(a["title"], a.get("content", ""), bool(a.get("append")))
        return f"Saved note '{n['title']}'."
    if name == "create_project":
        return f"Project '{ws.create_project(a['name'], a.get('description', ''))['name']}' ready."
    if name == "add_task":
        t = ws.add_task(a["project"], a["text"], a.get("due"))
        return f"Added task '{t['text']}'."
    if name == "complete_task":
        return f"Completed task '{ws.set_task(a.get('project'), a['text'], done=True)['text']}'."
    if name == "set_timer":
        win = ws.set_timer(float(a.get("minutes", 5)), a.get("label") or "Timer")
        return f"Timer '{win['title']}' started for {a.get('minutes')} minutes."
    if name == "get_news":
        src = a.get("source") or "world"
        data = await refresh_news(src)
        ws.open_window("news", props={"source": src} if src != "world" else {})
        heads = "\n".join(f"- {i['title']}" for i in data["items"][:8])
        return f"{data['label']} headlines:\n{heads}" if heads else (data["error"] or "No headlines.")
    if name == "research":
        job = await agents.research(str(a.get("question", "")))
        ws.open_window("agents", snap=False)
        return f"Research job started (id {job['id']}). Tell the user it's underway and the answer will appear shortly. Do not answer the question yourself."
    if name == "ask_claude":
        from .claude import safe_folder

        task, where = str(a.get("task", "")), safe_folder(a.get("folder"))
        # Claude can read files and the web. Always confirm, so text from a web page or headline
        # can never quietly start a job that reads your files.
        if not await approvals.ask("Start a Claude job", f"{task}\n\nClaude may read files in {where} and search/read the web."):
            return "The user declined the Claude job. Don't retry it."
        job = await agents.ask_claude(task, str(where), bool(a.get("allow_edits")))
        ws.open_window("agents", snap=False)
        return f"Claude job started (id {job['id']}). Tell the user Claude is working on it and will report back. Do not do the task yourself."
    if name == "agent_status":
        return agents.status_text()
    if name == "cancel_agent":
        q = str(a.get("job", "")).lower()
        job = next((j for j in workspace.extra.get("jobs", []) if j["status"] == "running" and (j["id"] == q or q in j["title"].lower())), None)
        if not job:
            return "No running job matches that."
        agents.cancel(job["id"])
        return f"Cancelled '{job['title']}'."
    if name == "add_event":
        ev = schedule.add_event(a["title"], a["start"], a.get("end"), a.get("notes") or "", a.get("remind_minutes_before"))
        ws.ensure_open("calendar", {})
        return f"Added '{ev['title']}' on {schedule.fmt(schedule.parse(ev['start']))}–{ev['end'][11:]}."
    if name == "list_events":
        return schedule.agenda_text(int(a.get("days") or 7), a.get("start"))
    if name == "remove_event":
        return f"Deleted '{schedule.remove_event(a['title'])['title']}'."
    if name == "remind_me":
        r = schedule.remind(a["text"], a["at"], a.get("repeat") or "none")
        return f"Reminder set for {schedule.fmt(schedule.parse(r['next']))}" + (f", repeating {r['repeat']}." if r["repeat"] != "none" else ".")
    if name == "schedule_routine":
        text, rep = str(a.get("instruction", "")).strip(), a.get("repeat") or "daily"
        when = schedule.fmt(schedule.parse(a["at"]))
        if not await approvals.ask("Schedule a routine",
                                   f"{text}\n\nJarvis will carry this out {when}, repeating {rep}, without asking again. "
                                   "Change the instruction and it needs approval again."):
            return "The user declined scheduling that routine. Don't retry."
        r = schedule.routine(text, a["at"], rep, a.get("name") or "")
        return f"Routine '{r['name']}' scheduled, first run {schedule.fmt(schedule.parse(r['next']))}, repeats {r['repeat']}."
    if name == "schedule_claude":
        task, rep = str(a.get("task", "")).strip(), a.get("repeat") or "daily"
        when = schedule.fmt(schedule.parse(a["at"]))
        if not await approvals.ask("Schedule a Claude routine",
                                   f"{task}\n\nRuns {when}, repeating {rep}, without asking again. Claude may search and read the "
                                   "web and read files in ~/Documents. Change the task and it needs approval again."):
            return "The user declined scheduling that Claude routine. Don't retry."
        r = schedule.claude_routine(task, a["at"], rep, a.get("name") or "")
        return f"Claude routine '{r['name']}' approved and scheduled, first run {schedule.fmt(schedule.parse(r['next']))}, repeats {r['repeat']}."
    if name == "list_schedule":
        return schedule.schedule_text()
    if name == "cancel_schedule":
        x = schedule.cancel(a["which"])
        return f"Cancelled {x['kind']} '{x.get('name') or x['text']}'."
    if name == "send_to_pc":
        from .homepc import homepc

        t = a.get("type", "")
        extra = {k: a[k] for k in ("reason", "folder", "allow_edits") if a.get(k) is not None}
        if t == "task" and not await approvals.ask(
                "Send a Claude task to the PC", f"{a.get('target', '')}\n\nClaude on the PC may read files there and search/read the web.", "jarvis"):
            return "The user declined sending that task to the PC. Don't retry it."
        job = await homepc.send_job(t, str(a.get("target") or ""), **extra)
        ws.open_window("agents", snap=False)
        return f"Sent to the PC (job {job['id']}): {job['step']}. Tell the user; the result will arrive in the chat."
    if name == "pc_status":
        pc = workspace.extra.get("pc") or {}
        if not pc.get("linked"):
            return "No home PC is linked yet."
        if not pc.get("connected"):
            return "Can't reach the job board (Tailscale off, or the PC is asleep)."
        if not pc.get("online"):
            return "The PC is offline. Jobs sent now will run when it's back."
        info = pc.get("info") or {}
        jobs = "; ".join(f"{j['title']} ({j['step']})" for j in info.get("jobs", [])) or "nothing"
        return f"{info.get('host')} is online ({info.get('os')}), CPU {info.get('cpu')}%, memory {info.get('ram')}%. Working on: {jobs}."
    if name == "open_app":
        return await actions.open_app(str(a.get("name", "")))
    if name == "open_file":
        return await actions.open_path(str(a.get("query", "")))
    if name == "find_files":
        return await actions.find_files(str(a.get("query", "")))
    if name == "open_website":
        return await actions.open_url(str(a.get("url", "")))
    if name == "run_command":
        return await actions.run_command(str(a.get("command", "")), str(a.get("reason", "")), a.get("folder"))
    if name == "set_home_location":
        place = await weather.geocode(str(a.get("place", "")))
        ws.state["home"] = place
        data = await refresh_weather(force=True)
        _show_weather(None)
        return f"Home set to {place['label']}. {weather.text(data)}"
    if name == "get_weather":
        if a.get("place"):
            place = await weather.geocode(str(a["place"]))
            data = await weather.forecast(place)
            ws.extra["weather_places"] = {**ws.extra.get("weather_places", {}), place["name"]: data}
            _show_weather(place)
        else:
            if not ws.state.get("home"):
                return "No home location is set. Ask the user which city they live in, then call set_home_location."
            data = await refresh_weather()
            _show_weather(None)
        return weather.text(data, max(2, int(a.get("days") or 2)))  # always include tomorrow
    if name == "set_brain":
        b = P.set_brain(str(a.get("provider", "local")), str(a.get("model") or ""))
        return f"From the next message Jarvis runs on {b['provider']}{(' (' + b['model'] + ')') if b['model'] else ''}."
    if name == "set_voice":
        t = P.set_tts(str(a.get("engine", "local")), str(a.get("voice") or ""))
        label = next((l for vid, l in P.ELEVEN_VOICES if vid == t["voice"]), t["voice"]) if t["engine"] == "elevenlabs" else "the local voice"
        return f"Jarvis now speaks with {'ElevenLabs: ' + label if t['engine'] == 'elevenlabs' else label}, starting with the next reply."
    if name == "set_voice_pause":
        sec = P.set_pause(float(a.get("seconds", P.DEFAULT_PAUSE)))
        for fn in list(P.ui_listeners):
            fn({"type": "pause_changed", "pause": sec})
        return f"Jarvis now waits {sec} seconds of silence before it stops listening."
    if name == "set_appearance":
        done = []
        if a.get("load"):
            P.load_theme(str(a["load"]))
            done.append(f"loaded theme '{P.find_theme(str(a['load']))}'")
        change = {k: a[k] for k in ("base", "accent", "glass", "grid") if a.get(k) is not None}
        if change:
            t = P.set_theme(change)
            done.append(f"look is now {t['base']}, accent {t['accent']}, glass {t['glass']}, grid {'on' if t['grid'] else 'off'}")
        if a.get("save_as"):
            done.append(f"saved as theme '{P.save_theme(str(a['save_as']))}'")
        if a.get("desktop_mode") is not None:
            P.desktop_mode(bool(a["desktop_mode"]))
            done.append(f"asked the app to turn desktop mode {'on' if a['desktop_mode'] else 'off'} (works in the Jarvis Mac app, not a browser)")
        return ("Done: " + "; ".join(done) + ".") if done else "Nothing to change."
    if name == "watch_tv":
        win = await tune(a.get("channel"), a.get("position"), a.get("size"))
        if a.get("muted") is not None or a.get("volume") is not None:
            win = _tv_sound(a.get("muted"), a.get("volume"))
        info = workspace.extra["tv"]["resolved"].get(win["props"]["channel"], {})
        note = f" Note: {info['error']}" if info.get("error") else ""
        p = win["props"]
        sound = "muted" if p["muted"] else f"sound on at volume {round(p['volume'] * 100)}"
        return f"Live TV is showing {win['title']} ({sound}).{note}"
    if name == "tv_sound":
        if not any(w["type"] == "tv" for w in ws.windows):
            return "The Live TV window isn't open."
        p = _tv_sound(a.get("muted"), a.get("volume"))["props"]
        return f"Live TV {'muted' if p['muted'] else 'sound on'} at volume {round(p['volume'] * 100)}."
    raise ValueError(f"unknown tool {name}")


def _tv_sound(muted: bool | None, volume: float | None) -> dict:
    vol = None if volume is None else float(volume) / (100 if float(volume) > 1 else 1)
    if muted is None and vol is not None:
        muted = vol == 0
    return workspace.set_tv(muted=muted, volume=vol)


async def tune(channel: str | None, position: str | None = None, size: str | None = None,
               win_id: str | None = None) -> dict:
    """Open or switch the Live TV window, looking up the channel's live video first."""
    current = next((w["props"].get("channel") for w in workspace.windows if w["type"] == "tv"), None)
    cid = channels.find(channel) if channel else (current or channels.DEFAULT)
    await channels.resolve(cid)
    workspace.extra["tv"] = channels.public()
    return workspace.set_tv(cid, channels.CHANNELS[cid]["name"], position=position, size=size, win_id=win_id)


async def refresh_news(source: str = "world", force: bool = False) -> dict[str, Any]:
    data = await news.headlines(source, force)
    workspace.extra["news"] = news.cached()
    workspace.changed()
    return data


def _show_weather(place: dict | None) -> None:
    """Show one Weather window: home (place None) or another city."""
    win = next((w for w in workspace.windows if w["type"] == "weather"), None) or workspace.open_window("weather", snap=False)
    win["props"] = {"place": place} if place else {}
    win["title"] = f"Weather · {place['name']}" if place else "Weather"
    workspace.focus(win["id"])
    workspace.changed()


async def refresh_weather(force: bool = False) -> dict[str, Any] | None:
    """Update the home forecast shown in the Weather window and the AI's context."""
    home = workspace.state.get("home")
    if not home:
        return None
    data = await weather.forecast(home, force)
    workspace.extra["weather"] = data
    workspace.changed()
    return data

"""Doing things on this computer: open apps, files, folders and websites; run commands.

Opening things runs straight away. Running a command always asks for approval first.
Works on macOS and Windows (the home PC worker uses the same code).
"""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import approvals

MAC = sys.platform == "darwin"
WIN = sys.platform == "win32"
HOME = Path.home()
MAX_OUTPUT = 4000
SKIP_DIRS = re.compile(r"/(Library|node_modules|\.[^/]+|site-packages|target|__pycache__)/")


# ── apps ────────────────────────────────────────────────────────────────
def _installed_apps() -> dict[str, str]:
    """App display name -> what to launch."""
    apps: dict[str, str] = {}
    if MAC:
        for root in ("/Applications", "/System/Applications", "/System/Applications/Utilities", str(HOME / "Applications")):
            p = Path(root)
            if p.is_dir():
                for app in p.glob("*.app"):
                    apps[app.stem] = str(app)
                for app in p.glob("*/*.app"):  # e.g. /Applications/Utilities, vendor folders
                    apps.setdefault(app.stem, str(app))
    elif WIN:
        # Get-StartApps lists every Start-menu app, including Store apps like Calculator or Spotify.
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
                                 capture_output=True, text=True, timeout=20).stdout
            items = json.loads(out) if out.strip() else []
            for it in items if isinstance(items, list) else [items]:
                if it.get("Name") and it.get("AppID") and "uninstall" not in it["Name"].lower():
                    apps.setdefault(it["Name"], "shell:AppsFolder\\" + it["AppID"])
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        roots = [Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
                 Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs"]
        for root in roots:
            if root.is_dir():
                for lnk in root.rglob("*.lnk"):
                    if "uninstall" not in lnk.stem.lower():
                        apps.setdefault(lnk.stem, str(lnk))
    return apps


def find_app(name: str) -> tuple[str, str] | None:
    apps = _installed_apps()
    q = name.lower().removesuffix(".app").strip()
    for n, path in apps.items():
        if n.lower() == q:
            return n, path
    starts = [n for n in apps if n.lower().startswith(q)]
    if starts:
        n = min(starts, key=len)
        return n, apps[n]
    contains = [n for n in apps if q in n.lower()]
    if contains:
        n = min(contains, key=len)
        return n, apps[n]
    close = difflib.get_close_matches(q, [n.lower() for n in apps], n=1, cutoff=0.75)
    if close:
        n = next(n for n in apps if n.lower() == close[0])
        return n, apps[n]
    return None


def _launch(target: str) -> None:
    if MAC:
        subprocess.run(["open", target], check=True, capture_output=True, timeout=15)
    elif WIN:
        if target.startswith("shell:AppsFolder"):
            subprocess.Popen(["explorer.exe", target])  # noqa: S603,S607 - launching a Start-menu app
        else:
            os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606 - opening a known file/app
    else:
        subprocess.run(["xdg-open", target], check=True, capture_output=True, timeout=15)


async def open_app(name: str) -> str:
    hit = find_app(name)
    if not hit:
        raise ValueError(f"No app called '{name}' is installed.")
    n, path = hit
    await asyncio.to_thread(_launch, path)
    approvals.log("open_app", n)
    return f"Opened {n}."


# ── files and folders ───────────────────────────────────────────────────
KNOWN = {
    "desktop": HOME / "Desktop", "documents": HOME / "Documents", "downloads": HOME / "Downloads",
    "pictures": HOME / "Pictures", "music": HOME / "Music", "movies": HOME / "Movies", "videos": HOME / "Videos",
    "home": HOME, "jarvis": Path(__file__).resolve().parents[3],
}


def _search_files(query: str, limit: int = 8) -> list[Path]:
    """Find files/folders by name in the user's own folders, newest first."""
    q = query.strip()
    found: list[Path] = []
    if MAC:
        try:
            out = subprocess.run(["mdfind", "-onlyin", str(HOME), "-name", q], capture_output=True, text=True, timeout=8).stdout
            found = [Path(line) for line in out.splitlines() if line and not SKIP_DIRS.search(line + "/")]
        except (OSError, subprocess.TimeoutExpired):
            found = []
    if not found:  # Windows, Linux, or Spotlight found nothing: walk the usual folders
        ql = q.lower()
        for root in (HOME / "Desktop", HOME / "Documents", HOME / "Downloads", HOME / "Pictures", HOME / "Music", HOME / "Videos"):
            if not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("node_modules", "Library")]
                for name in dirnames + filenames:
                    if ql in name.lower():
                        found.append(Path(dirpath) / name)
                if len(found) > 200:
                    break

    def score(p: Path) -> tuple[int, float]:
        exact = p.stem.lower() == q.lower() or p.name.lower() == q.lower()
        try:
            mtime = p.stat().st_mtime
        except OSError:
            mtime = 0
        return (0 if exact else 1, -mtime)

    return sorted(found, key=score)[:limit]


# Documents and media that open in a viewer or editor. Anything else (apps, scripts, installers,
# shortcuts, unknown types) could run code, so it needs your approval first.
SAFE_EXTS = {
    ".pdf", ".txt", ".md", ".rtf", ".csv", ".json", ".xml", ".log",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp",
    ".pages", ".numbers", ".key",
    ".png", ".jpg", ".jpeg", ".gif", ".heic", ".webp", ".bmp", ".tif", ".tiff", ".svg",
    ".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg",
    ".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm",
    ".zip", ".epub",
}
# Folders that are really launchable bundles on macOS.
BUNDLE_EXTS = {".app", ".workflow", ".action", ".prefpane", ".saver", ".bundle", ".plugin", ".pkg", ".mpkg"}


def _safe_to_open(path: Path) -> bool:
    """True for ordinary folders and documents inside the home folder, which only show content."""
    raw = str(path)
    if raw.startswith(("\\\\", "//")):  # network share
        return False
    try:
        real = path.resolve()
        home = HOME.resolve()
    except OSError:
        return False
    if real != home and home not in real.parents:
        return False
    if real.is_dir():
        if real.suffix.lower() in BUNDLE_EXTS:
            return False
    else:
        if real.suffix.lower() not in SAFE_EXTS or _is_alias(real):
            return False
        try:
            if real.stat().st_mode & 0o111:  # marked executable
                return False
        except OSError:
            return False
    if MAC:
        # macOS decides how to open a file by its type, not only its name: a Finder alias called
        # "notes.pdf" or a package folder can still launch an app. Ask macOS what it really is.
        kinds = _mac_types(real)
        if kinds is None or kinds & RISKY_MAC_TYPES:
            return False
        if real.is_dir() and "public.folder" not in kinds:
            return False
        # A per-file "Open With" choice (or an old-style resource fork) can send even a real PDF
        # to another app, such as Terminal, which would run it.
        if not real.is_dir() and _mac_xattrs(real) & {"com.apple.LaunchServices.OpenWith", "com.apple.ResourceFork", "com.apple.FinderInfo"}:
            return False
    return True


def _mac_xattrs(path: Path) -> set[str]:
    try:
        out = subprocess.run(["xattr", str(path)], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return {"com.apple.LaunchServices.OpenWith"}  # unknown: treat as overridden
    if out.returncode != 0:
        return {"com.apple.LaunchServices.OpenWith"}
    return {line.strip() for line in out.stdout.splitlines() if line.strip()}


RISKY_MAC_TYPES = {
    "com.apple.alias-file", "com.apple.alias-record", "com.apple.symlink", "com.apple.package",
    "com.apple.bundle", "com.apple.application", "com.apple.application-bundle", "public.executable",
    "public.unix-executable", "public.script", "public.shell-script", "com.apple.applescript.script",
    "com.apple.terminal.shell-script", "com.apple.automator-workflow", "com.apple.installer-package-archive",
}


def _is_alias(path: Path) -> bool:
    """A Finder alias (bookmark file) opens whatever it points to, whatever its name says."""
    try:
        with path.open("rb") as f:
            head = f.read(16)
    except OSError:
        return True
    return head[:4] == b"book" and head[8:12] == b"mark"


def _mac_types(path: Path) -> set[str] | None:
    """The file's type and parent types according to macOS (Spotlight). None if unknown."""
    try:
        out = subprocess.run(["mdls", "-raw", "-name", "kMDItemContentTypeTree", str(path)],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    kinds = set(re.findall(r'"([^"]+)"', out))
    return kinds or None


async def open_path(query: str, source: str = "jarvis") -> str:
    """Open a file or folder by path, a known folder name, or a search by name.
    Programs, scripts, shortcuts and files outside the home folder need approval first."""
    q = query.strip().strip('"')
    path = KNOWN.get(q.lower()) or Path(os.path.expanduser(q))
    if not path.exists():
        hits = await asyncio.to_thread(_search_files, q)
        if not hits:
            raise ValueError(f"Couldn't find a file or folder matching '{query}'.")
        path, others = hits[0], hits[1:4]
    else:
        others = []
    if not _safe_to_open(path):
        if not approvals.can_ask():
            raise ValueError(f"{path} isn't an ordinary document or folder, so opening it needs approval, "
                             "which isn't possible from here. Ask from the Mac's Jarvis instead.")
        detail = f"{path}\n\nThis isn't an ordinary document or folder: opening it could run a program."
        if not await approvals.ask("Open a file", detail, source):
            return f"The user didn't approve opening {path}. Don't retry."
    await asyncio.to_thread(_launch, str(path))
    approvals.log("open_path", str(path))
    more = ("\nOther matches: " + "; ".join(str(o) for o in others)) if others else ""
    return f"Opened {path}.{more}"


async def find_files(query: str) -> str:
    hits = await asyncio.to_thread(_search_files, query, 10)
    return "\n".join(str(h) for h in hits) if hits else f"Nothing matching '{query}'."


# ── websites ────────────────────────────────────────────────────────────
async def open_url(url: str) -> str:
    u = url.strip()
    if not re.match(r"^https?://", u):
        if " " in u or "." not in u:
            raise ValueError("That isn't a web address.")
        u = "https://" + u
    await asyncio.to_thread(_launch, u)
    approvals.log("open_url", u)
    return f"Opened {u} in the browser."


# ── commands (always asks first) ────────────────────────────────────────
async def run_command(command: str, reason: str = "", cwd: str | None = None, source: str = "jarvis") -> str:
    where = Path(os.path.expanduser(cwd)) if cwd else HOME
    detail = f"{command}\n\nin {where}" + (f"\nWhy: {reason}" if reason else "")
    if not await approvals.ask("Run a command", detail, source):
        return "The user denied running that command (or didn't answer). Do not retry it."
    if WIN:
        argv = ["powershell", "-NoProfile", "-Command", command]
    else:
        argv = ["/bin/zsh", "-lc", command] if MAC else ["/bin/sh", "-c", command]
    proc = await asyncio.create_subprocess_exec(*argv, cwd=str(where), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 120)
    except asyncio.TimeoutError:
        proc.kill()
        approvals.log("command", command, code="timeout", source=source)
        return "The command was still running after 2 minutes, so it was stopped."
    text = out.decode(errors="replace").strip()
    if len(text) > MAX_OUTPUT:
        text = text[:MAX_OUTPUT] + f"\n… ({len(text) - MAX_OUTPUT} more characters)"
    approvals.log("command", command, code=proc.returncode, source=source)
    return f"Exit code {proc.returncode}.\n{text or '(no output)'}"

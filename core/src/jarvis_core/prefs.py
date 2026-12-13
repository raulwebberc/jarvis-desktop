"""Your Jarvis preferences (data/settings.json): voice options, appearance and saved themes."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from .config import ROOT
from .store import DATA_DIR

FILE = DATA_DIR / "settings.json"
BASES = ("blueprint", "graphite", "light")
ACCENTS = {
    "lime": "#d8fb3c", "cyan": "#5ee7ff", "blue": "#6aa8ff", "violet": "#b69cff", "pink": "#ff8ad8",
    "coral": "#ff7a6b", "amber": "#ffb547", "mint": "#6dffb0", "white": "#f2f4f8",
}
DEFAULT_THEME = {"base": "blueprint", "accent": ACCENTS["lime"], "glass": 50, "grid": True}

DEFAULT_PAUSE = 1.8  # seconds of silence before Jarvis stops listening
BEHAVIOR_FILE = ROOT / "PREFERENCES.md"
BEHAVIOR_MAX = 3000  # characters; the local model gets less reliable with very long instructions

# ElevenLabs' standard voices (anyone's key can use them). Any other voice id can be pasted in Settings.
ELEVEN_VOICES = [  # (id, label)
    ("JBFqnCBsd6RMkjVDRZzb", "George · British, warm"),
    ("onwK4e9ZLuTAKqWW03F9", "Daniel · British, newsreader"),
    ("N2lVS1w4EtoT3dr4eOWO", "Callum · intense"),
    ("nPczCjzI2devNBz1zQrb", "Brian · American, deep"),
    ("pNInz6obpgDQGcFmaJgB", "Adam · American"),
    ("IKne3meq5aSn9XLyUdCD", "Charlie · Australian"),
    ("Xb7hH8MSUJpSbSDYk0k2", "Alice · British"),
    ("pFZP5JQG7iQjIQuC4Bku", "Lily · British"),
    ("21m00Tcm4TlvDq8ikWAM", "Rachel · American"),
]
ELEVEN_DEFAULT = ELEVEN_VOICES[0][0]

prefs: dict[str, Any] = {}
ui_listeners: list[Callable[[dict[str, Any]], None]] = []  # told about appearance changes


def load() -> None:
    try:
        data = json.loads(FILE.read_text())
    except (OSError, ValueError):
        data = {}
    prefs.clear()
    prefs.update({"wake": True, "speak": "voice", "pause": DEFAULT_PAUSE, "reply_language": "en",
                  "brain": {"provider": "local", "model": "", "effort": "low"},
                  "tts": {"engine": "local", "voice": ELEVEN_DEFAULT},  # Jarvis's speaking voice
                  "theme": dict(DEFAULT_THEME), "themes": {}, **data})


def save() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(prefs, indent=1))


def clean_theme(t: dict[str, Any], base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge a partial theme onto `base`, keeping only valid values."""
    out = {**DEFAULT_THEME, **(base or prefs.get("theme") or {})}
    if t.get("base") in BASES:
        out["base"] = t["base"]
    acc = str(t.get("accent") or "").strip().lower()
    if acc in ACCENTS:
        out["accent"] = ACCENTS[acc]
    elif re.fullmatch(r"#?[0-9a-f]{6}", acc):
        out["accent"] = "#" + acc.lstrip("#")
    if t.get("glass") is not None:
        out["glass"] = max(0, min(100, int(float(t["glass"]))))
    if t.get("grid") is not None:
        out["grid"] = bool(t["grid"])
    return out


def ui_status() -> dict[str, Any]:
    from . import providers

    return {"type": "ui", "theme": prefs["theme"], "themes": prefs["themes"], "brain": prefs["brain"],
            "keys": providers.keys(), "claude_models": providers.CLAUDE_MODELS,
            "tts": prefs["tts"], "eleven_voices": ELEVEN_VOICES}


def set_tts(engine: str, voice: str = "") -> dict[str, Any]:
    """Jarvis's speaking voice: 'local' (Kokoro, on this Mac) or 'elevenlabs' (needs ELEVENLABS_API_KEY)."""
    from . import providers

    engine = {"eleven": "elevenlabs", "eleven labs": "elevenlabs", "kokoro": "local"}.get(engine.lower().strip(), engine.lower().strip())
    if engine not in ("local", "elevenlabs"):
        raise ValueError("Voice must be local or elevenlabs.")
    if engine == "elevenlabs" and not providers.keys()["elevenlabs"]:
        raise ValueError("No ElevenLabs key. Add ELEVENLABS_API_KEY=... to ~/JARVIS/.env, then try again.")
    voice = voice.strip()
    if voice and not re.fullmatch(r"[A-Za-z0-9]{10,40}", voice):  # a name like "Daniel" instead of an id
        voice = next((vid for vid, label in ELEVEN_VOICES if label.lower().startswith(voice.lower())), "")
        if not voice:
            raise ValueError("Unknown voice. Pick one of: " + ", ".join(l.split(" ·")[0] for _, l in ELEVEN_VOICES) + ", or paste a voice ID.")
    prefs["tts"] = {**prefs["tts"], "engine": engine, **({"voice": voice} if voice else {})}
    _changed()
    return prefs["tts"]


def set_brain(provider: str, model: str = "", effort: str | None = None) -> dict[str, Any]:
    from . import providers

    provider = {"anthropic": "claude", "ollama": "local", "gpt": "openai"}.get(provider, provider)
    if provider not in ("local", "claude", "openai"):
        raise ValueError("Brain must be local, claude or openai.")
    have = providers.keys()
    if provider == "claude" and not have["anthropic"]:
        raise ValueError("No Anthropic API key. Add ANTHROPIC_API_KEY=... to ~/JARVIS/.env, then try again.")
    if provider == "openai" and not have["openai"]:
        raise ValueError("No OpenAI API key. Add OPENAI_API_KEY=... to ~/JARVIS/.env, then try again.")
    if provider == "claude":
        ids = [m for m, _ in providers.CLAUDE_MODELS]
        model = next((m for m in ids if model and (model == m or model.lower() in m)), providers.CLAUDE_DEFAULT)
    if provider == "local":
        model = ""
    b = {**prefs["brain"], "provider": provider, "model": model}
    if effort in ("low", "medium", "high"):
        b["effort"] = effort
    prefs["brain"] = b
    _changed()
    return b


def _changed(extra: dict[str, Any] | None = None) -> None:
    save()
    for fn in list(ui_listeners):
        fn({**ui_status(), **(extra or {})})


def set_theme(t: dict[str, Any]) -> dict[str, Any]:
    prefs["theme"] = clean_theme(t)
    _changed()
    return prefs["theme"]


def save_theme(name: str) -> str:
    name = name.strip()[:40] or "My theme"
    prefs["themes"][name] = dict(prefs["theme"])
    _changed()
    return name


def find_theme(name: str) -> str | None:
    q = name.strip().lower()
    return next((k for k in prefs["themes"] if k.lower() == q), None) or next((k for k in prefs["themes"] if q in k.lower()), None)


def load_theme(name: str) -> dict[str, Any]:
    key = find_theme(name)
    if not key:
        raise ValueError(f"No saved theme called '{name}'. Saved: {', '.join(prefs['themes']) or 'none'}.")
    return set_theme(prefs["themes"][key])


def delete_theme(name: str) -> None:
    key = find_theme(name)
    if key:
        prefs["themes"].pop(key)
        _changed()


def desktop_mode(on: bool) -> None:
    """Ask the desktop app to enter or leave desktop mode (the app does the window work)."""
    for fn in list(ui_listeners):
        fn({"type": "desktop_mode", "on": on})


def set_pause(seconds: float) -> float:
    prefs["pause"] = round(max(0.6, min(4.0, float(seconds))), 1)
    save()
    return prefs["pause"]


_behavior: dict[str, Any] = {"mtime": None, "text": ""}


def behavior() -> str:
    """Your PREFERENCES.md, re-read whenever you save it (no restart needed)."""
    try:
        mtime = BEHAVIOR_FILE.stat().st_mtime
    except OSError:
        return ""
    if mtime != _behavior["mtime"]:
        text = re.sub(r"<!--.*?-->", "", BEHAVIOR_FILE.read_text(encoding="utf-8"), flags=re.S).strip()
        _behavior.update(mtime=mtime, text=text[:BEHAVIOR_MAX])
    return _behavior["text"]


load()

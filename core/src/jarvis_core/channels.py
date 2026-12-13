"""Live TV news channels for the Live TV window.

Two kinds of source:
- "hls": the broadcaster's own public live stream (plays natively, full volume control).
- "youtube": the channel's official YouTube live stream. The current live video changes
  from time to time, so we look it up and cache it for a few minutes.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any

import httpx

CHANNELS: dict[str, dict[str, str]] = {
    # World news (English)
    "dw": {"name": "DW News", "group": "World", "kind": "hls",
           "url": "https://dwamdstream102.akamaized.net/hls/live/2015525/dwstream102/index.m3u8"},
    "aljazeera": {"name": "Al Jazeera English", "group": "World", "kind": "hls",
                  "url": "https://live-hls-apps-aje-fa.getaj.net/AJE/index.m3u8"},
    "cbs": {"name": "CBS News 24/7", "group": "World", "kind": "hls",
            "url": "https://cbsn-us.cbsnstream.cbsnews.com/out/v1/55a8648e8f134e82a470f83d562deeca/master.m3u8"},
    "abc-au": {"name": "ABC News Australia", "group": "World", "kind": "hls",
               "url": "https://abc-news-dmd-streams-1.akamaized.net/out/v1/701126012d044971b3fa89406a440133/index.m3u8"},
    "sky": {"name": "Sky News", "group": "World", "kind": "youtube", "channel": "UCoMdktPbSTixAyNGwb-UYkQ"},
    "nbc": {"name": "NBC News NOW", "group": "World", "kind": "youtube", "channel": "UCeY0bbntWzzVIaj2z3QigXg"},
    "abc-us": {"name": "ABC News Live", "group": "World", "kind": "youtube", "channel": "UCBi2mrWuNuyYy4gbM6fU18Q"},
    "france24": {"name": "France 24", "group": "World", "kind": "youtube", "channel": "UCQfwfsi5VrQ8yKZ-UWmAEFg"},
    # Business & markets
    "bloomberg": {"name": "Bloomberg", "group": "Business", "kind": "hls",
                  "url": "https://www.bloomberg.com/media-manifest/streams/us.m3u8"},
    "cnbc": {"name": "CNBC", "group": "Business", "kind": "youtube", "channel": "UCrp_UI8XtuYfpiqluWLD7Lw"},
    "yahoo": {"name": "Yahoo Finance", "group": "Business", "kind": "youtube", "channel": "UCEAZeUIeJs0IjQiqTCdVSIg"},
}
DEFAULT = "dw"

_TTL = 600  # re-check YouTube live videos every 10 minutes
_cache: dict[str, dict[str, Any]] = {}
_lock = asyncio.Lock()
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
_CANON = re.compile(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"')


def find(query: str | None) -> str:
    """Channel id from an id or a loose name ('bloomberg', 'al jazeera', 'sky news')."""
    q = re.sub(r"[^a-z0-9]", "", (query or "").lower())
    if not q:
        return DEFAULT
    for cid, c in CHANNELS.items():
        if q == re.sub(r"[^a-z0-9]", "", cid) or q == re.sub(r"[^a-z0-9]", "", c["name"].lower()):
            return cid
    for cid, c in CHANNELS.items():
        name = re.sub(r"[^a-z0-9]", "", c["name"].lower())
        if q in name or name in q:
            return cid
    raise ValueError(f"unknown channel '{query}'. Channels: {', '.join(c['name'] for c in CHANNELS.values())}")


async def resolve(cid: str, force: bool = False) -> dict[str, Any]:
    """What the app needs to play a channel: an HLS url, or the current YouTube live video id."""
    c = CHANNELS[cid]
    if c["kind"] == "hls":
        return {"kind": "hls", "url": c["url"]}
    async with _lock:
        hit = _cache.get(cid)
        if hit and not force and time.time() - hit["at"] < _TTL:
            return hit["data"]
        data: dict[str, Any] = {"kind": "youtube", "video": None, "error": None}
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=True, headers={
                "User-Agent": _UA, "Accept-Language": "en-US,en"}, cookies={"CONSENT": "YES+1"}) as http:
                r = await http.get(f"https://www.youtube.com/channel/{c['channel']}/live")
            m = _CANON.search(r.text)
            if m:
                data["video"] = m.group(1)
            else:
                data["error"] = f"{c['name']} isn't streaming live right now."
        except Exception as e:  # noqa: BLE001 - network problems become a message in the window
            data["error"] = f"Couldn't reach YouTube ({type(e).__name__})."
        _cache[cid] = {"at": time.time(), "data": data}
        return data


def public() -> dict[str, Any]:
    """Channel list plus whatever has been resolved, for the app."""
    return {
        "channels": [{"id": cid, "name": c["name"], "group": c["group"], "kind": c["kind"]} for cid, c in CHANNELS.items()],
        "resolved": {cid: v["data"] for cid, v in _cache.items()} | {
            cid: {"kind": "hls", "url": c["url"]} for cid, c in CHANNELS.items() if c["kind"] == "hls"},
    }

"""Headlines from public feeds. Only fetches; never sends anything about you."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from defusedxml import ElementTree as ET

FEEDS = {
    "world": ("World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    "tech": ("Tech", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    "science": ("Science", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"),
    "hn": ("Hacker News", "https://hacker-news.firebaseio.com/v0/topstories.json"),
}
TTL = 600  # seconds

_cache: dict[str, dict[str, Any]] = {}
_client = httpx.AsyncClient(timeout=10.0, follow_redirects=True, headers={"User-Agent": "jarvis-desktop/0.1"})


async def _rss(url: str) -> list[dict[str, Any]]:
    r = await _client.get(url)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        if title:
            items.append({"title": title, "url": (it.findtext("link") or "").strip(),
                          "summary": (it.findtext("description") or "").strip()[:240]})
    return items[:15]


async def _hn() -> list[dict[str, Any]]:
    ids = (await _client.get(FEEDS["hn"][1])).json()[:15]

    async def one(i: int) -> dict[str, Any] | None:
        try:
            d = (await _client.get(f"https://hacker-news.firebaseio.com/v0/item/{i}.json")).json()
            return {"title": d.get("title", ""), "url": d.get("url") or f"https://news.ycombinator.com/item?id={i}",
                    "summary": f"{d.get('score', 0)} points · {d.get('descendants', 0)} comments"}
        except (httpx.HTTPError, ValueError):
            return None

    return [x for x in await asyncio.gather(*(one(i) for i in ids)) if x and x["title"]]


async def headlines(source: str = "world", force: bool = False) -> dict[str, Any]:
    source = source if source in FEEDS else "world"
    hit = _cache.get(source)
    if hit and not force and time.time() - hit["fetched"] < TTL:
        return hit
    try:
        items = await (_hn() if source == "hn" else _rss(FEEDS[source][1]))
        data = {"source": source, "label": FEEDS[source][0], "items": items, "fetched": time.time(), "error": None}
    except Exception as exc:  # noqa: BLE001 - feed problems should show, not crash
        data = {"source": source, "label": FEEDS[source][0], "items": hit["items"] if hit else [],
                "fetched": time.time(), "error": f"Could not refresh: {exc.__class__.__name__}"}
    _cache[source] = data
    return data


def cached() -> dict[str, Any]:
    return dict(_cache)

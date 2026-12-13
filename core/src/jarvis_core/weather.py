"""Weather from Open-Meteo (free, no account or key). Only the place's coordinates are sent.

Your home location is saved in the workspace; Jarvis refreshes it every 15 minutes so the
Weather window, the AI's context and the morning briefing always have the current forecast.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

GEO = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
TTL = 900  # seconds

# WMO weather codes -> (short text, icon name used by the app)
CODES: dict[int, tuple[str, str]] = {
    0: ("Clear", "sun"), 1: ("Mostly clear", "sun"), 2: ("Partly cloudy", "partly"), 3: ("Overcast", "cloud"),
    45: ("Fog", "fog"), 48: ("Freezing fog", "fog"),
    51: ("Light drizzle", "drizzle"), 53: ("Drizzle", "drizzle"), 55: ("Heavy drizzle", "drizzle"),
    56: ("Freezing drizzle", "drizzle"), 57: ("Freezing drizzle", "drizzle"),
    61: ("Light rain", "rain"), 63: ("Rain", "rain"), 65: ("Heavy rain", "rain"),
    66: ("Freezing rain", "rain"), 67: ("Freezing rain", "rain"),
    71: ("Light snow", "snow"), 73: ("Snow", "snow"), 75: ("Heavy snow", "snow"), 77: ("Snow grains", "snow"),
    80: ("Light showers", "rain"), 81: ("Showers", "rain"), 82: ("Heavy showers", "rain"),
    85: ("Snow showers", "snow"), 86: ("Heavy snow showers", "snow"),
    95: ("Thunderstorm", "storm"), 96: ("Thunderstorm, hail", "storm"), 99: ("Thunderstorm, hail", "storm"),
}

_client = httpx.AsyncClient(timeout=10.0, headers={"User-Agent": "jarvis-desktop/0.1"})
_cache: dict[str, dict[str, Any]] = {}  # key: "lat,lon"


def describe(code: int | None) -> tuple[str, str]:
    return CODES.get(int(code or 0), ("Unknown", "cloud"))


async def geocode(place: str) -> dict[str, Any]:
    """Turn 'Madrid' or 'Austin, Texas' into a named place with coordinates."""
    name = place.split(",")[0].strip()
    r = await _client.get(GEO, params={"name": name, "count": 10, "language": "en", "format": "json"})
    r.raise_for_status()
    results = r.json().get("results") or []
    if not results:
        raise ValueError(f"I couldn't find a place called '{place}'.")
    hint = place.lower().split(",", 1)[1].strip() if "," in place else ""
    if hint:  # "Paris, Texas": prefer the match whose region or country fits
        results = [x for x in results if hint in f"{x.get('admin1', '')} {x.get('country', '')} {x.get('country_code', '')}".lower()] or results
    x = results[0]
    label = ", ".join(p for p in (x.get("name"), x.get("admin1") if x.get("admin1") != x.get("name") else None, x.get("country")) if p)
    return {"name": x["name"], "label": label, "lat": x["latitude"], "lon": x["longitude"], "tz": x.get("timezone") or "auto"}


async def forecast(place: dict[str, Any], force: bool = False) -> dict[str, Any]:
    key = f"{place['lat']:.3f},{place['lon']:.3f}"
    hit = _cache.get(key)
    if hit and not force and time.time() - hit["fetched"] < TTL:
        return hit
    try:
        r = await _client.get(FORECAST, params={
            "latitude": place["lat"], "longitude": place["lon"], "timezone": place.get("tz") or "auto",
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day,precipitation",
            "hourly": "temperature_2m,precipitation_probability,weather_code",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset",
            "forecast_days": 7, "forecast_hours": 24,
        })
        r.raise_for_status()
        d = r.json()
        cur = d["current"]
        text, icon = describe(cur.get("weather_code"))
        hourly = [{"time": t, "temp": round(tp), "rain": p or 0, "icon": describe(c)[1]}
                  for t, tp, p, c in zip(d["hourly"]["time"], d["hourly"]["temperature_2m"],
                                         d["hourly"]["precipitation_probability"], d["hourly"]["weather_code"])]
        dl = d["daily"]
        daily = [{"date": dt, "hi": round(hi), "lo": round(lo), "rain": p or 0, "text": describe(c)[0], "icon": describe(c)[1],
                  "sunrise": sr[11:], "sunset": ss[11:]}
                 for dt, c, hi, lo, p, sr, ss in zip(dl["time"], dl["weather_code"], dl["temperature_2m_max"],
                                                     dl["temperature_2m_min"], dl["precipitation_probability_max"],
                                                     dl["sunrise"], dl["sunset"])]
        data = {
            "place": place, "fetched": time.time(), "error": None,
            "now": {"temp": round(cur["temperature_2m"]), "feels": round(cur["apparent_temperature"]),
                    "humidity": cur["relative_humidity_2m"], "wind": round(cur["wind_speed_10m"]),
                    "text": text, "icon": icon, "day": bool(cur.get("is_day", 1))},
            "hourly": hourly, "daily": daily,
        }
    except Exception as exc:  # noqa: BLE001 - show the problem, keep the last forecast
        if hit:
            return {**hit, "error": f"Could not refresh: {exc.__class__.__name__}"}
        raise
    _cache[key] = data
    return data


def text(data: dict[str, Any], days: int = 1) -> str:
    """A compact description for the AI."""
    n, t = data["now"], data["daily"][0]
    out = [f"{data['place']['label']}: now {n['temp']}°C (feels {n['feels']}°C), {n['text'].lower()}, wind {n['wind']} km/h.",
           f"Today {t['lo']}–{t['hi']}°C, {t['text'].lower()}, {t['rain']}% chance of rain, sunset {t['sunset']}."]
    for i, d in enumerate(data["daily"][1:max(1, days)]):
        out.append(f"{'Tomorrow' if i == 0 else d['date']} ({d['date']}): {d['lo']}–{d['hi']}°C, {d['text'].lower()}, {d['rain']}% rain.")
    wet = [h for h in data["hourly"][:12] if h["rain"] >= 50]
    if wet:
        out.append(f"Rain likely around {wet[0]['time'][11:]}.")
    return " ".join(out)


def brief(data: dict[str, Any] | None) -> str:
    """One line for the AI's context on every message."""
    if not data:
        return ""
    n, t = data["now"], data["daily"][0]
    line = f"Weather at home ({data['place']['name']}): {n['temp']}°C, {n['text'].lower()}; today {t['lo']}–{t['hi']}°C, {t['rain']}% rain"
    if len(data["daily"]) > 1:
        m = data["daily"][1]
        line += f"; tomorrow {m['lo']}–{m['hi']}°C, {m['text'].lower()}, {m['rain']}% rain"
    return line + ". (Use get_weather for later days or other places.)"

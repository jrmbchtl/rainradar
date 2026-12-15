from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import gzip
import json
import logging
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

DWD_WARNINGS_URL = (
    "https://s3.eu-central-1.amazonaws.com/"
    "app-prod-static.warnwetter.de/v16/gemeinde_warnings_v2.json"
)


def _extract_warning_list(section: Any) -> list[dict]:
    """Normalize a WarnWetter V16 section (list or dict of dicts/lists) into dicts."""
    if isinstance(section, list):
        return [item for item in section if isinstance(item, dict)]
    if isinstance(section, dict):
        items: list[dict] = []
        for value in section.values():
            if isinstance(value, dict):
                items.append(value)
            elif isinstance(value, list):
                items.extend(item for item in value if isinstance(item, dict))
        return items
    return []


def normalize_warning_level(raw_level: Any) -> int:
    """Normalize DWD warning levels (including 50/51 heat levels) onto 0..4."""
    if not isinstance(raw_level, (int, float)) or isinstance(raw_level, bool):
        return 0
    level = int(raw_level)
    if level == 50:
        return 2
    if level == 51:
        return 4
    if 0 <= level <= 4:
        return level
    return min(4, max(0, level))


def _ms_to_iso(value: Any) -> str | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(float(value) / 1000.0, tz=UTC).isoformat()
    except (OSError, OverflowError, ValueError):
        return None


async def fetch_dwd_warnings(session: aiohttp.ClientSession) -> list[dict] | None:
    """Fetch all current DWD severe weather and inland-lake warnings.

    Returns a combined list of warning dicts from ``warnings`` and ``binnenSee``
    in the DWD WarnWetter V16 API, or None on failure.
    """
    try:
        async with asyncio.timeout(15):
            async with session.get(DWD_WARNINGS_URL) as resp:
                if resp.status != 200:
                    _LOGGER.debug("DWD warnings fetch failed: HTTP %s", resp.status)
                    return None
                if hasattr(resp, "read"):
                    raw = await resp.read()
                    if isinstance(raw, (bytes, bytearray)):
                        if len(raw) >= 2 and raw[0] == 0x1F and raw[1] == 0x8B:
                            raw = gzip.decompress(raw)
                        text = raw.decode("utf-8").strip()
                        if text.startswith("warnWetter.loadWarnings(") and text.endswith(");"):
                            text = text[len("warnWetter.loadWarnings(") : -2]
                        data = json.loads(text)
                    else:
                        data = await resp.json()
                else:
                    data = await resp.json()
        if not isinstance(data, dict):
            return None
        combined = _extract_warning_list(data.get("warnings"))
        for item in _extract_warning_list(data.get("vorabInformation")):
            combined.append({"isVorabinfo": True, **item})
        for item in _extract_warning_list(data.get("binnenSee")):
            combined.append({"isLake": True, **item})
        return combined
    except Exception as exc:
        _LOGGER.debug("DWD warnings fetch error: %s", exc)
        return None


def _point_in_polygon(lon: float, lat: float, polygon: list[float]) -> bool:
    """Ray-casting point-in-polygon check.

    ``polygon`` is a flat list alternating lat/lon as returned by the
    DWD V16 API ``regions[].polygon`` field:
        [lat1, lon1, lat2, lon2, …, latN, lonN]
    The ring is implicitly closed (first=last).
    """
    if not polygon or len(polygon) < 4:
        return False
    inside = False
    n = len(polygon)
    j = n - 2
    for i in range(0, n, 2):
        lati, loni = polygon[i], polygon[i + 1]
        latj, lonj = polygon[j], polygon[j + 1]
        if ((lati > lat) != (latj > lat)) and (
            lon < (lonj - loni) * (lat - lati) / (latj - lati) + loni
        ):
            inside = not inside
        j = i
    return inside


def resolve_warnings_for_coordinates(
    warnings: list[dict] | None,
    lat: float,
    lon: float,
) -> list[dict]:
    """Find warnings that cover the given coordinates.

    Uses point-in-polygon matching against the GeoJSON polygons included
    in each warning's ``regions``. Returns a list of matching warnings
    (empty list if none match).
    """
    if not warnings:
        return []
    matching: list[dict] = []
    seen: set[str] = set()
    for w in warnings:
        warn_id = w.get("warnId", "")
        if warn_id and warn_id in seen:
            continue
        for region in w.get("regions", []):
            poly = region.get("polygon")
            if poly and _point_in_polygon(lon, lat, poly):
                if warn_id:
                    seen.add(warn_id)
                matching.append(w)
                break
    return matching


def warning_level_from_warnings(warnings_list: list[dict] | None) -> int:
    """Return the highest normalized warning level (0-4) from a list of warnings.

    0 = no warning, 1 = minor, 2 = moderate, 3 = severe, 4 = extreme.
    DWD heat warnings use levels 50 (strong heat -> 2) and 51 (extreme heat -> 4).
    """
    if not warnings_list:
        return 0
    return max((normalize_warning_level(w.get("level", 0)) for w in warnings_list), default=0)


def warning_headline_from_warnings(warnings_list: list[dict] | None) -> str | None:
    """Return the headline of the highest-severity warning, or None."""
    if not warnings_list:
        return None
    best = max(
        warnings_list,
        key=lambda w: normalize_warning_level(w.get("level", 0)),
    )
    return best.get("headLine") or best.get("headline")


def format_warning_details(warnings_list: list[dict] | None) -> list[dict[str, Any]]:
    """Extract rich V16 warning metadata (without heavy polygon geometry)."""
    if not warnings_list:
        return []
    ordered = sorted(
        warnings_list,
        key=lambda w: (
            normalize_warning_level(w.get("level", 0)),
            w.get("start") or 0,
        ),
        reverse=True,
    )
    details: list[dict[str, Any]] = []
    for w in ordered:
        raw_level = w.get("level")
        item: dict[str, Any] = {
            "warn_id": w.get("warnId"),
            "level": normalize_warning_level(raw_level),
            "raw_level": raw_level,
            "type": w.get("type"),
            "event": w.get("event"),
            "headline": w.get("headLine") or w.get("headline"),
            "description": w.get("description") or w.get("descriptionText"),
            "instruction": w.get("instruction"),
            "start": _ms_to_iso(w.get("start")),
            "end": _ms_to_iso(w.get("end")),
            "altitude_start": w.get("altitudeStart"),
            "altitude_end": w.get("altitudeEnd"),
            "is_vorabinfo": bool(w.get("isVorabinfo", False)),
            "is_lake": True if w.get("isLake") else None,
        }
        details.append({k: v for k, v in item.items() if v is not None})
    return details

"""DWD health & fire-danger feeds (Pollen, Thermal Stress / Biowetter, WBI/GLFI)."""

from __future__ import annotations

import asyncio
from datetime import datetime
import gzip
import logging
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from .const import (
    DWD_BIOWETTER_URL,
    DWD_FIRE_DANGER_BASE,
    DWD_POLLEN_URL,
    DWD_THERMAL_STRESS_URL,
    DWD_WMS_BASE,
    LocationSpec,
)
from .station_mapping import DWDStation, _haversine, find_nearest_stations

_LOGGER = logging.getLogger(__name__)

_BERLIN_TZ = ZoneInfo("Europe/Berlin")

# Cache point -> WFS zone GF integer so static zones never re-query GeoServer.
_wfs_zone_cache: dict[tuple[str, float, float], int] = {}

DWD_POLLEN_SPECIES_MAP: dict[str, str] = {
    "Erle": "alder",
    "Hasel": "hazel",
    "Esche": "ash",
    "Birke": "birch",
    "Graeser": "grass",
    "Roggen": "rye",
    "Beifuss": "mugwort",
    "Ambrosia": "ragweed",
}

DWD_POLLEN_LEVEL_MAP: dict[str, tuple[str, float]] = {
    "0": ("none", 0.0),
    "0-1": ("low", 0.5),
    "1": ("low_moderate", 1.0),
    "1-2": ("moderate", 1.5),
    "2": ("moderate_high", 2.0),
    "2-3": ("high", 2.5),
    "3": ("high", 3.0),
}

# Fallback centroids for DWD pollen regions/partregions when GeoServer WFS is offline.
_POLLEN_REGION_CENTROIDS: dict[int, tuple[float, float]] = {
    11: (54.45, 8.95),
    12: (53.95, 10.05),
    20: (53.85, 12.45),
    31: (53.05, 8.20),
    32: (52.55, 10.10),
    41: (51.45, 6.75),
    42: (51.95, 8.65),
    43: (51.15, 7.95),
    50: (52.45, 13.35),
    61: (52.10, 11.75),
    62: (51.78, 10.75),
    71: (51.05, 11.15),
    72: (50.65, 10.75),
    81: (51.30, 13.30),
    82: (50.65, 13.10),
    91: (51.05, 9.35),
    92: (50.05, 8.65),
    101: (49.75, 7.85),
    102: (50.20, 7.15),
    103: (49.35, 6.95),
    111: (48.95, 8.35),
    112: (48.65, 9.45),
    113: (48.15, 8.45),
    121: (47.90, 11.65),
    122: (48.75, 12.15),
    123: (49.65, 11.35),
    124: (49.85, 10.05),
}

# DWD GeoServer WFS Biowettergebiete GF (1..11) -> biowetter.json zone id (A..K).
BIOWETTER_GF_TO_ZONE: dict[int, str] = {
    1: "A",
    2: "B",
    3: "C",
    4: "D",
    5: "E",
    6: "G",
    7: "F",
    8: "H",
    9: "I",
    10: "J",
    11: "K",
}

_BIOWETTER_ZONE_CENTROIDS: dict[str, tuple[float, float]] = {
    "A": (53.85, 9.65),
    "B": (53.85, 12.45),
    "C": (51.80, 7.55),
    "D": (52.30, 10.05),
    "E": (52.45, 13.10),
    "F": (50.05, 7.95),
    "G": (51.05, 12.15),
    "H": (48.45, 8.05),
    "I": (49.05, 10.05),
    "J": (49.20, 12.25),
    "K": (48.10, 11.25),
}

# All 34 DWD Gefühlte-Temperatur reference cities in gt.json.
GT_CITY_COORDS: dict[str, tuple[float, float]] = {
    "Arkona": (54.68, 13.44),
    "Berlin": (52.52, 13.40),
    "Bremen": (53.08, 8.80),
    "Cottbus": (51.76, 14.33),
    "Dresden": (51.05, 13.74),
    "Düsseldorf": (51.23, 6.77),
    "Erfurt": (50.98, 11.03),
    "Frankfurt": (50.11, 8.68),
    "Freiburg": (47.99, 7.84),
    "Hamburg": (53.55, 9.99),
    "Hannover": (52.37, 9.73),
    "Kassel": (51.31, 9.48),
    "Kiel": (54.32, 10.13),
    "Köln": (50.94, 6.96),
    "Konstanz": (47.66, 9.18),
    "Leipzig": (51.34, 12.37),
    "List": (55.02, 8.43),
    "Magdeburg": (52.13, 11.62),
    "Mannheim": (49.49, 8.47),
    "München": (48.14, 11.58),
    "Norderney": (53.71, 7.15),
    "Nürnberg": (49.45, 11.08),
    "Osnabrück": (52.28, 8.05),
    "Regensburg": (49.01, 12.10),
    "Rostock": (54.09, 12.10),
    "Saarbrücken": (49.24, 7.00),
    "Sankt Peter-Ording": (54.31, 8.63),
    "Schwerin": (53.63, 11.41),
    "Stuttgart": (48.78, 9.18),
    "Ulm": (48.40, 9.99),
    "Waren": (53.52, 12.69),
    "Weimar": (50.98, 11.33),
    "Wernigerode": (51.83, 10.78),
    "Würzburg": (49.79, 9.95),
}

_THERMAL_SEVERITY_ORDER: dict[str, int] = {
    "none": 0,
    "slight": 1,
    "moderate": 2,
    "strong": 3,
    "extreme": 4,
}

FIRE_WOODLAND_STATIONS_URL = (
    f"{DWD_FIRE_DANGER_BASE}/woodland/forecast/recent/"
    "derived_germany_fire_danger_index_woodland_forecast_recent_v2-3--0_stations_list.txt"
)
FIRE_GRASSLAND_STATIONS_URL = (
    f"{DWD_FIRE_DANGER_BASE}/grassland/forecast/recent/"
    "derived_germany_fire_danger_index_grassland_forecast_recent_v2-0--0_stations_list.txt"
)
FIRE_WOODLAND_CSV_URL = (
    f"{DWD_FIRE_DANGER_BASE}/woodland/forecast/recent/"
    "derived_germany_fire_danger_index_woodland_forecast_recent_{}_v2-3--0.csv.gz"
)
FIRE_GRASSLAND_CSV_URL = (
    f"{DWD_FIRE_DANGER_BASE}/grassland/forecast/recent/"
    "derived_germany_fire_danger_index_grassland_forecast_recent_{}_v2-0--0.csv.gz"
)


async def resolve_wfs_gf(
    session: aiohttp.ClientSession,
    type_name: str,
    lat: float,
    lon: float,
) -> int | None:
    """Resolve a DWD WFS polygon layer's ``GF`` zone code for (lat, lon)."""
    cache_key = (type_name, round(lat, 3), round(lon, 3))
    if cache_key in _wfs_zone_cache:
        return _wfs_zone_cache[cache_key]
    url = (
        f"{DWD_WMS_BASE}?service=WFS&version=2.0.0&request=GetFeature"
        f"&typeNames={type_name}&outputFormat=application/json"
        "&propertyName=GF,GEN"
        f"&BBOX={lat},{lon},{lat},{lon},urn:ogc:def:crs:EPSG::4326"
    )
    try:
        async with asyncio.timeout(10), session.get(url) as resp:
            if resp.status != 200:
                return None
            payload = await resp.json()
        features = payload.get("features") or []
        if not features:
            return None
        gf = (features[0].get("properties") or {}).get("GF")
        if gf is None:
            return None
        code = int(gf)
        if len(_wfs_zone_cache) >= 256:
            _wfs_zone_cache.clear()
        _wfs_zone_cache[cache_key] = code
        return code
    except Exception as exc:
        _LOGGER.debug("DWD WFS lookup %s failed: %s", type_name, exc)
        return None


def _nearest_pollen_region_id(lat: float, lon: float) -> int:
    return min(
        _POLLEN_REGION_CENTROIDS,
        key=lambda rid: _haversine(lat, lon, *_POLLEN_REGION_CENTROIDS[rid]),
    )


def _match_pollen_region(content: list[dict], zone_code: int) -> dict | None:
    for item in content:
        if not isinstance(item, dict):
            continue
        part_id = item.get("partregion_id")
        reg_id = item.get("region_id")
        effective_id = part_id if isinstance(part_id, int) and part_id != -1 else reg_id
        if effective_id == zone_code or reg_id == zone_code:
            return item
    return None


def parse_pollen_region_entry(region: dict) -> dict[str, Any]:
    """Convert one DWD ``s31fg.json`` region entry into ``pollen_risk`` + metadata."""
    pollen_block = region.get("Pollen")
    if not isinstance(pollen_block, dict):
        return {}
    best_rank = -1.0
    best_option: str | None = None
    dominant: list[str] = []
    species_summary: dict[str, dict[str, str]] = {}

    for de_name, en_name in DWD_POLLEN_SPECIES_MAP.items():
        raw_species = pollen_block.get(de_name)
        if not isinstance(raw_species, dict):
            continue
        species_days: dict[str, str] = {}
        for src_day, dst_day in (
            ("today", "today"),
            ("tomorrow", "tomorrow"),
            ("dayafter_to", "day_after_tomorrow"),
        ):
            raw_val = str(raw_species.get(src_day, "")).strip()
            mapped = DWD_POLLEN_LEVEL_MAP.get(raw_val)
            if mapped is None:
                continue
            option, rank = mapped
            species_days[dst_day] = option
            if src_day == "today":
                if rank > best_rank:
                    best_rank = rank
                    best_option = option
                    dominant = [en_name] if rank > 0 else []
                elif rank == best_rank and rank > 0:
                    dominant.append(en_name)
        if species_days:
            species_summary[en_name] = species_days

    if best_option is None:
        return {}
    details: dict[str, Any] = {
        "region_name": region.get("region_name"),
        "partregion_name": region.get("partregion_name") or None,
        "dominant_pollen": dominant,
        "species": species_summary,
    }
    return {
        "pollen_risk": best_option,
        "pollen_details": {k: v for k, v in details.items() if v is not None},
    }


async def fetch_dwd_pollen(
    session: aiohttp.ClientSession,
    locations: list[LocationSpec],
) -> dict[str, dict[str, Any]]:
    """Fetch DWD 8-species pollen risk index for each configured location."""
    if not locations:
        return {}
    try:
        async with asyncio.timeout(15), session.get(DWD_POLLEN_URL) as resp:
            if resp.status != 200:
                _LOGGER.debug("DWD pollen fetch failed: HTTP %s", resp.status)
                return {}
            payload = await resp.json(content_type=None)
    except Exception as exc:
        _LOGGER.debug("DWD pollen fetch error: %s", exc)
        return {}

    content = payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(content, list) or not content:
        return {}

    zone_codes = await asyncio.gather(
        *(
            resolve_wfs_gf(session, "dwd:Pollenfluggebiete", loc.latitude, loc.longitude)
            for loc in locations
        )
    )
    out: dict[str, dict[str, Any]] = {}
    for loc, gf in zip(locations, zone_codes, strict=True):
        code = gf if gf is not None else _nearest_pollen_region_id(loc.latitude, loc.longitude)
        region = _match_pollen_region(content, code)
        if region is None:
            region = _match_pollen_region(
                content, _nearest_pollen_region_id(loc.latitude, loc.longitude)
            )
        if region is None:
            continue
        parsed = parse_pollen_region_entry(region)
        if parsed:
            out[loc.loc_key] = parsed
    return out


def normalize_thermal_stress_label(raw: Any) -> str | None:
    """Map German DWD thermal stress strings onto ``THERMAL_STRESS_OPTIONS``."""
    if not isinstance(raw, str):
        return None
    text = raw.strip().lower()
    if not text or text == "-":
        return None
    if "extrem" in text:
        return "extreme"
    if "stark" in text:
        return "strong"
    if "mäßig" in text or "maessig" in text or "mittel" in text:
        return "moderate"
    if "gering" in text or "schwach" in text or "leicht" in text:
        return "slight"
    if "keine" in text or "kein einfluss" in text:
        return "none"
    return None


def _select_gt_stress(forecast: dict[str, Any], now_berlin: datetime) -> tuple[str | None, str | None]:
    """Return ``(current_option, today_max_option)`` from a ``gt.json`` forecast dict."""
    hour = now_berlin.hour
    preferred_slot = (
        "today_03MEZ"
        if hour < 6
        else "today_09MEZ"
        if hour < 12
        else "today_15MEZ"
        if hour < 18
        else "today_21MEZ"
    )
    today_slots = ("today_03MEZ", "today_09MEZ", "today_15MEZ", "today_21MEZ")
    current = normalize_thermal_stress_label(forecast.get(preferred_slot))
    today_values = [
        opt
        for slot in today_slots
        if (opt := normalize_thermal_stress_label(forecast.get(slot))) is not None
    ]
    if current is None and today_values:
        current = today_values[-1]
    if current is None:
        for fallback in ("tomorrow_03MEZ", "tomorrow_09MEZ", "tomorrow_15MEZ"):
            current = normalize_thermal_stress_label(forecast.get(fallback))
            if current is not None:
                break
    today_max = (
        max(today_values, key=lambda opt: _THERMAL_SEVERITY_ORDER[opt])
        if today_values
        else current
    )
    return current, today_max


def _nearest_gt_city(lat: float, lon: float, available_cities: dict[str, dict]) -> tuple[str, dict] | None:
    candidates = [
        (city, entry, _haversine(lat, lon, *GT_CITY_COORDS[city]))
        for city, entry in available_cities.items()
        if city in GT_CITY_COORDS
    ]
    if not candidates:
        return None
    city, entry, _dist = min(candidates, key=lambda item: item[2])
    return city, entry


def _extract_biowetter_summary(zone_entry: dict, now_berlin: datetime) -> tuple[str | None, dict[str, Any]]:
    slot_order = (
        ("today_morning", "today_afternoon", "tomorrow_morning", "tomorrow_afternoon")
        if now_berlin.hour < 12
        else ("today_afternoon", "today_morning", "tomorrow_morning", "tomorrow_afternoon")
    )
    chosen_block = None
    chosen_slot = None
    for slot in slot_order:
        block = zone_entry.get(slot)
        if isinstance(block, dict) and block.get("effect"):
            chosen_block = block
            chosen_slot = slot
            break
    if chosen_block is None:
        return None, {}

    effects = {
        e["name"]: e["value"]
        for e in (chosen_block.get("effect") or [])
        if isinstance(e, dict) and e.get("name") and e.get("value")
    }
    recomms = {
        r["name"]: r["value"]
        for r in (chosen_block.get("recomms") or [])
        if isinstance(r, dict) and r.get("name") and r.get("value") and r["value"] != "keine"
    }
    thermal_from_bio = normalize_thermal_stress_label(effects.get("Thermische Belastung"))
    summary: dict[str, Any] = {
        "biowetter_zone": zone_entry.get("id"),
        "biowetter_region": zone_entry.get("name"),
        "biowetter_period": chosen_slot,
        "effects": effects,
    }
    if recomms:
        summary["recommendations"] = recomms
    return thermal_from_bio, summary


async def fetch_dwd_thermal_stress(
    session: aiohttp.ClientSession,
    locations: list[LocationSpec],
) -> dict[str, dict[str, Any]]:
    """Fetch DWD ``gt.json`` thermal stress and ``biowetter.json`` summaries."""
    if not locations:
        return {}

    async def _get_json(url: str) -> dict | None:
        try:
            async with asyncio.timeout(15), session.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
                return data if isinstance(data, dict) else None
        except Exception as exc:
            _LOGGER.debug("DWD health fetch %s failed: %s", url, exc)
            return None

    gt_payload, bio_payload = await asyncio.gather(
        _get_json(DWD_THERMAL_STRESS_URL),
        _get_json(DWD_BIOWETTER_URL),
    )
    if not gt_payload and not bio_payload:
        return {}

    gt_by_city = {
        item["city"]: item
        for item in ((gt_payload or {}).get("content") or [])
        if isinstance(item, dict) and isinstance(item.get("city"), str)
    }
    bio_by_zone = {
        item["id"]: item
        for item in ((bio_payload or {}).get("zone") or [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }

    wfs_codes = (
        await asyncio.gather(
            *(
                resolve_wfs_gf(session, "dwd:Biowettergebiete", loc.latitude, loc.longitude)
                for loc in locations
            )
        )
        if bio_by_zone
        else [None] * len(locations)
    )

    now_berlin = datetime.now(_BERLIN_TZ)
    out: dict[str, dict[str, Any]] = {}
    for loc, gf in zip(locations, wfs_codes, strict=True):
        current_stress: str | None = None
        details: dict[str, Any] = {}

        if gt_by_city and (matched_city := _nearest_gt_city(loc.latitude, loc.longitude, gt_by_city)):
            city_name, city_entry = matched_city
            forecast = city_entry.get("forecast")
            if isinstance(forecast, dict):
                current_stress, today_max = _select_gt_stress(forecast, now_berlin)
                details["reference_city"] = city_name
                if today_max is not None:
                    details["today_max"] = today_max

        if bio_by_zone:
            zone_id = BIOWETTER_GF_TO_ZONE.get(gf) if gf is not None else None
            if zone_id is None:
                zone_id = min(
                    _BIOWETTER_ZONE_CENTROIDS,
                    key=lambda zid: _haversine(
                        loc.latitude, loc.longitude, *_BIOWETTER_ZONE_CENTROIDS[zid]
                    ),
                )
            if zone_entry := bio_by_zone.get(zone_id):
                bio_stress, bio_summary = _extract_biowetter_summary(zone_entry, now_berlin)
                details.update(bio_summary)
                if current_stress is None:
                    current_stress = bio_stress

        if current_stress is not None:
            out[loc.loc_key] = {
                "thermal_stress": current_stress,
                "thermal_stress_details": details,
            }
    return out


def parse_fire_station_list(text: str) -> list[DWDStation]:
    """Parse DWD fire-danger semicolon-delimited station list."""
    stations: list[DWDStation] = []
    for line in text.splitlines()[1:]:
        parts = [p.strip() for p in line.split(";")]
        if len(parts) < 5 or not parts[0]:
            continue
        try:
            station_id = str(int(parts[0]))
            lat = float(parts[2].replace(",", "."))
            lon = float(parts[3].replace(",", "."))
        except ValueError:
            continue
        name = parts[4]
        if name:
            stations.append(DWDStation(station_id, name, lat, lon))
    return stations


def parse_fire_danger_csv_gz(raw_gz: bytes, prefix: str) -> dict[str, Any] | None:
    """Decompress and parse the latest row of a WBI or GLFI ``.csv.gz`` file."""
    text = gzip.decompress(raw_gz).decode("latin-1", errors="replace")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    header = [col.strip() for col in lines[0].split(";")]
    values = [val.strip() for val in lines[-1].split(";")]
    row = dict(zip(header, values, strict=False))

    series: list[int] = []
    for day_idx in range(7):
        raw_val = row.get(f"{prefix}_{day_idx}")
        if raw_val is None:
            continue
        try:
            idx_val = int(float(raw_val))
        except ValueError:
            continue
        if 1 <= idx_val <= 5:
            series.append(idx_val)
        elif day_idx == 0:
            return None

    if not series:
        return None
    return {
        "current": series[0],
        "forecast": series,
        "issued_at": row.get("Termin"),
    }


async def _fetch_fire_product(
    session: aiohttp.ClientSession,
    stations_cache: list[DWDStation],
    list_url: str,
    csv_url_template: str,
    prefix: str,
    locations: list[LocationSpec],
) -> dict[str, dict[str, Any]]:
    if not stations_cache:
        try:
            async with asyncio.timeout(15), session.get(list_url) as resp:
                if resp.status == 200:
                    raw = await resp.read()
                    stations_cache.extend(
                        parse_fire_station_list(raw.decode("latin-1", errors="replace"))
                    )
        except Exception as exc:
            _LOGGER.debug("DWD fire station list %s failed: %s", list_url, exc)
    if not stations_cache:
        return {}

    candidates_by_loc: dict[str, list[DWDStation]] = {}
    unique_ids: set[str] = set()
    for loc in locations:
        nearest = find_nearest_stations(loc.latitude, loc.longitude, stations_cache, n=3)
        stations = [st for st, _ in nearest]
        candidates_by_loc[loc.loc_key] = stations
        unique_ids.update(st.station_id for st in stations)

    async def _fetch_one(sid: str) -> tuple[str, dict[str, Any] | None]:
        url = csv_url_template.format(sid)
        try:
            async with asyncio.timeout(15), session.get(url) as resp:
                if resp.status != 200:
                    return sid, None
                raw_gz = await resp.read()
            parsed = await asyncio.to_thread(parse_fire_danger_csv_gz, raw_gz, prefix)
            return sid, parsed
        except Exception as exc:
            _LOGGER.debug("DWD fire CSV %s failed: %s", url, exc)
            return sid, None

    fetched = dict(await asyncio.gather(*(_fetch_one(sid) for sid in unique_ids)))
    out: dict[str, dict[str, Any]] = {}
    for loc_key, candidates in candidates_by_loc.items():
        for st in candidates:
            if data := fetched.get(st.station_id):
                out[loc_key] = {**data, "station_id": st.station_id, "station_name": st.name}
                break
    return out


async def fetch_dwd_fire_danger(
    session: aiohttp.ClientSession,
    locations: list[LocationSpec],
    woodland_stations: list[DWDStation],
    grassland_stations: list[DWDStation],
) -> dict[str, dict[str, Any]]:
    """Fetch DWD WBI (forest) and GLFI (grassland) 1-5 fire danger indices."""
    if not locations:
        return {}
    wbi_by_loc, glfi_by_loc = await asyncio.gather(
        _fetch_fire_product(
            session,
            woodland_stations,
            FIRE_WOODLAND_STATIONS_URL,
            FIRE_WOODLAND_CSV_URL,
            "wbi",
            locations,
        ),
        _fetch_fire_product(
            session,
            grassland_stations,
            FIRE_GRASSLAND_STATIONS_URL,
            FIRE_GRASSLAND_CSV_URL,
            "glfi",
            locations,
        ),
    )
    out: dict[str, dict[str, Any]] = {}
    for loc in locations:
        entry: dict[str, Any] = {}
        if wbi := wbi_by_loc.get(loc.loc_key):
            entry["forest_fire_danger"] = wbi["current"]
            entry["forest_fire_details"] = {
                "forecast_days": wbi["forecast"],
                "issued_at": wbi.get("issued_at"),
                "fire_station_name": wbi.get("station_name"),
            }
        if glfi := glfi_by_loc.get(loc.loc_key):
            entry["grassland_fire_danger"] = glfi["current"]
            entry["grassland_fire_details"] = {
                "forecast_days": glfi["forecast"],
                "issued_at": glfi.get("issued_at"),
                "fire_station_name": glfi.get("station_name"),
            }
        if entry:
            out[loc.loc_key] = entry
    return out

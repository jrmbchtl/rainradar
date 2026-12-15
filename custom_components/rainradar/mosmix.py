"""MOSMIX-S forecast access with a memory-bounded streaming parser.

The full MOSMIX-S KML decompresses to ~630 MB and contains ~5,600 stations x
240 timesteps x ~16 variables. Parsing it into a dict retains ~1.2 GB of
Python floats and peaks at 2-3.5 GB with the ElementTree DOM live — far too
much for a Home Assistant process.

Instead, the KMZ member is streamed through ``ET.iterparse`` and each
Placemark is cleared right after processing; only the station IDs actually
needed by the configured locations are materialized (~1 MB each, full 240h
series). The complete station-name index is still recorded (strings only,
~0.5 MB) so candidate filtering keeps working.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import io
import logging
import time
from weakref import WeakKeyDictionary
import xml.etree.ElementTree as ET
import zipfile

import aiohttp

from .const import DWD_MOSMIX_BASE, DWD_MOSMIX_L_SINGLE_BASE, FORECAST_SCAN_INTERVAL
from .station_mapping import DWDStation

_LOGGER = logging.getLogger(__name__)

MOSMIX_STATIONS_URL = (
    "https://www.dwd.de/DE/leistungen/met_verfahren_mosmix/"
    "mosmix_stationskatalog.cfg?view=nasPublication"
)


def _catalog_coordinate(value: str) -> float:
    """The MOSMIX catalog uses signed degrees.minutes, not decimal degrees."""
    degrees, minutes = value.lstrip("+-").split(".")
    coordinate = int(degrees) + int(minutes) / 60
    return -coordinate if value.startswith("-") else coordinate


def _parse_mosmix_stations(text: str) -> list[DWDStation]:
    stations = []
    for line in text.splitlines()[2:]:
        try:
            lat, lon, _altitude = line[31:].split()
            station = DWDStation(line[:5].strip(), line[11:31].strip(),
                                 _catalog_coordinate(lat), _catalog_coordinate(lon))
        except ValueError:
            continue
        stations.append(station)
    return stations


async def fetch_mosmix_stations(session: aiohttp.ClientSession) -> list[DWDStation]:
    try:
        async with asyncio.timeout(20), session.get(MOSMIX_STATIONS_URL) as resp:
            if resp.status == 200:
                return await asyncio.to_thread(_parse_mosmix_stations, await resp.text(encoding="latin-1"))
    except (TimeoutError, aiohttp.ClientError) as exc:
        _LOGGER.debug("MOSMIX station catalog unavailable: %s", exc)
    return []


MOSMIX_LATEST_URL = f"{DWD_MOSMIX_BASE}/MOSMIX_S_LATEST_240.kmz"
MOSMIX_UPDATE_INTERVAL = FORECAST_SCAN_INTERVAL
MOSMIX_CACHE_MAX_AGE = MOSMIX_UPDATE_INTERVAL * 2
# Serialize full-KMZ decodes across entries sharing the same HA session.
_fetch_locks: WeakKeyDictionary[aiohttp.ClientSession, asyncio.Lock] = WeakKeyDictionary()

# {run_key: (cached_at_ts, _MosmixRun)} — memory-bounded, see _MosmixRun.
_kml_cache: dict[str, tuple[float, _MosmixRun]] = {}
# {station_id: (cached_at_ts, validators, finalized_series | None)} for ~18 KB single-station MOSMIX-L.
_mosmix_l_cache: dict[str, tuple[float, dict[str, str], list[dict] | None]] = {}

KML_PLACEMARK_TAG = "{http://www.opengis.net/kml/2.2}Placemark"
KML_NAME_TAG = "{http://www.opengis.net/kml/2.2}name"

# The Forecast/value elements live in DWD's point-forecast extension
# namespace (verified against MOSMIX_S_LATEST_240.kmz). The historically
# assumed https://dwd.de/de/XML_synop/MOSMIX-S namespace does NOT occur in
# current files — using it made every lookup miss and logged
# "Station XXXXX not found in MOSMIX-S" for all stations.
DWD_FORECAST_NS = "https://opendata.dwd.de/weather/lib/pointforecast_dwd_extension_V1_0.xsd"
DWD_ELEMENT_NAME_ATTR = f"{{{DWD_FORECAST_NS}}}elementName"
DWD_VALUE_TAG = f"{{{DWD_FORECAST_NS}}}value"
DWD_FORECAST_TAG = f"{{{DWD_FORECAST_NS}}}Forecast"

MOSMIX_ELEMENT_MAP: dict[str, tuple[str, float, float]] = {
    # element: (attr, scale, offset)  →  value * scale + offset
    # Kelvin-based elements convert via offset (K → °C); the historical
    # implementation multiplied by 273.15, producing garbage values.
    "TTT": ("temperature", 1.0, -273.15),
    "TX": ("temp_max", 1.0, -273.15),
    "TN": ("temp_min", 1.0, -273.15),
    "Td": ("dew_point", 1.0, -273.15),
    "T5cm": ("surface_temp_5cm", 1.0, -273.15),
    "TG": ("min_surface_temp_12h", 1.0, -273.15),
    "PPPP": ("pressure", 0.01, 0.0),
    "FF": ("wind_speed", 3.6, 0.0),
    "DD": ("wind_direction", 1.0, 0.0),
    "FX1": ("wind_gust", 3.6, 0.0),
    "FX3": ("wind_gust_3h", 3.6, 0.0),
    "FXh": ("wind_gust_12h", 3.6, 0.0),
    "FXh25": ("wind_gust_prob_25kt", 1.0, 0.0),
    "FXh40": ("wind_gust_prob_40kt", 1.0, 0.0),
    "FXh55": ("wind_gust_prob_55kt", 1.0, 0.0),
    "Neff": ("cloud_cover", 1.0, 0.0),
    "N": ("cloud_cover_fallback", 1.0, 0.0),
    "Nl": ("cloud_cover_low", 1.0, 0.0),
    "Nm": ("cloud_cover_mid", 1.0, 0.0),
    "Nh": ("cloud_cover_high", 1.0, 0.0),
    "RR1c": ("precip_rate", 1.0, 0.0),
    "RRS1c": ("precip_rate_strat", 1.0, 0.0),
    "RR3c": ("precip_rate_3h", 1.0, 0.0),
    # Rd02 is a 24 h (>0.2 mm) probability — never map it to 1 h precip_probability.
    "Rd02": ("precip_probability_24h", 1.0, 0.0),
    "R602": ("precip_prob_6h", 1.0, 0.0),
    "R650": ("heavy_precip_prob_6h", 1.0, 0.0),
    # True 1 h precipitation & hazard probabilities from single-station MOSMIX-L:
    "R101": ("precip_probability_r101", 1.0, 0.0),
    "wwP": ("precip_probability_wwp", 1.0, 0.0),
    "wwT": ("thunderstorm_probability", 1.0, 0.0),
    "wwF": ("freezing_rain_probability", 1.0, 0.0),
    "wwS": ("solid_precip_probability", 1.0, 0.0),
    "wwM": ("fog_probability", 1.0, 0.0),
    "VV10": ("low_visibility_probability", 1.0, 0.0),
    "DRR1": ("precip_duration_1h", 1 / 60, 0.0),
    "SunD1": ("sunshine_duration", 1 / 3600, 0.0),
    "Rad1h": ("solar_radiation_raw", 1 / 3.6, 0.0),
    "VV": ("visibility_raw", 0.001, 0.0),
    "ww": ("weather_code", 1.0, 0.0),
    "W1W2": ("weather_code_w2", 1.0, 0.0),
}


class _MosmixRun:
    """Parsed data for one MOSMIX run — memory-bounded by design.

    Retains only the wanted stations' forecast series (~1 MB each, full 240h)
    plus a strings-only index of every station ID in the KML (~0.5 MB) so
    candidate filtering keeps working without the full 1.2 GB parse.
    """

    __slots__ = ("cached_at", "forecasts", "issue_time", "latest_validators", "missing", "station_ids", "timesteps")

    def __init__(self, cached_at: float) -> None:
        self.cached_at = cached_at
        self.issue_time: datetime | None = None
        self.latest_validators: dict[str, str] = {}
        self.timesteps: list[float] = []
        # Only wanted stations: {station_id: [timestep_dict, ...]}
        self.forecasts: dict[str, list[dict[str, float]]] = {}
        # Wanted stations confirmed absent from this run. A station cannot
        # appear in the same run later, so re-downloading for it is wasted.
        self.missing: set[str] = set()
        # Every station ID in the KML (strings only).
        self.station_ids: set[str] = set()


def _parse_placemark(elem: ET.Element) -> tuple[str, list[dict[str, float]]] | None:
    """Extract (station_id, forecast_times) from a Placemark element."""
    name_el = elem.find(KML_NAME_TAG)
    if name_el is None or not name_el.text:
        return None
    station_id = name_el.text.strip()

    forecast_times: list[dict[str, float]] = []
    for fc in elem.findall(f".//{DWD_FORECAST_TAG}"):
        element_name = fc.get(DWD_ELEMENT_NAME_ATTR, "")
        mapping = MOSMIX_ELEMENT_MAP.get(element_name)
        if mapping is None:
            continue
        attr_name, scale, offset = mapping
        value_el = fc.find(DWD_VALUE_TAG)
        if value_el is None or value_el.text is None:
            continue
        values = value_el.text.strip().split()
        for i, val_str in enumerate(values):
            if i >= len(forecast_times):
                forecast_times.append({})
            try:
                val = float(val_str)
                if val < -900:
                    continue
                forecast_times[i][attr_name] = round(val * scale + offset, 1)
            except (ValueError, TypeError):
                pass

    if forecast_times:
        return station_id, forecast_times
    return None


def _parse_mosmix_kml_stream(
    kml_stream: io.BufferedIOBase, wanted: set[str] | None
) -> _MosmixRun:
    """Stream-parse the KML, materializing only ``wanted`` stations.

    ``wanted=None`` materializes every station with forecast data (used by
    tests and by the full-index code path — avoid in production).
    """
    run = _MosmixRun(cached_at=time.time())
    # end-event fires when a Placemark's closing tag is reached; at that point
    # its children are complete and clear() frees the subtree immediately.
    for _event, elem in ET.iterparse(kml_stream, events=("end",)):
        if elem.tag == f"{{{DWD_FORECAST_NS}}}IssueTime" and elem.text:
            run.issue_time = datetime.fromisoformat(elem.text.strip()).astimezone(UTC)
        elif elem.tag == f"{{{DWD_FORECAST_NS}}}TimeStep" and elem.text:
            run.timesteps.append(datetime.fromisoformat(elem.text.strip()).timestamp())
        if elem.tag != KML_PLACEMARK_TAG:
            continue
        name_el = elem.find(KML_NAME_TAG)
        if name_el is not None and name_el.text:
            station_id = name_el.text.strip()
            run.station_ids.add(station_id)
            if wanted is None or station_id in wanted:
                parsed = _parse_placemark(elem)
                if parsed is not None:
                    run.forecasts[parsed[0]] = parsed[1]
        elem.clear()
    return run


def _parse_mosmix_kml(kml_bytes: bytes) -> dict:
    """Parse MOSMIX-S KML bytes, extracting all stations.

    Kept for tests/compatibility. Production code must use the streaming
    variant — a full 240h parse retains over 1 GB.
    """
    run = _parse_mosmix_kml_stream(io.BytesIO(kml_bytes), wanted=None)
    return {sid: {"forecasts": fc} for sid, fc in run.forecasts.items()}


def _evict_stale_cache(now_ts: float) -> None:
    """Drop cached KML runs older than the max age (and any non-run keys)."""
    for run_key in list(_kml_cache.keys()):
        ts, _run = _kml_cache[run_key]
        if (now_ts - ts) >= MOSMIX_CACHE_MAX_AGE:
            _kml_cache.pop(run_key, None)
    for sid in list(_mosmix_l_cache.keys()):
        ts, _val, _fc = _mosmix_l_cache[sid]
        if (now_ts - ts) >= MOSMIX_CACHE_MAX_AGE:
            _mosmix_l_cache.pop(sid, None)


def _cache_run_key() -> str | None:
    """Return the freshest cached run key within its validity window."""
    now_ts = time.time()
    fresh = [
        (ts, run_key)
        for run_key, (ts, _run) in _kml_cache.items()
        if (now_ts - ts) < MOSMIX_UPDATE_INTERVAL
    ]
    if not fresh:
        return None
    return max(run_key for _, run_key in fresh)


def get_mosmix_station_ids() -> set[str] | None:
    """Return the station IDs present in the cached MOSMIX-S KML, or None."""
    run_key = _cache_run_key()
    if run_key is None:
        return None
    return set(_kml_cache[run_key][1].station_ids)


def get_cached_mosmix_forecasts() -> dict[str, list[dict]] | None:
    """Return the cached per-station forecast series, or None if not cached.

    Values are raw (unconverted-key) hourly dicts without timestamps — use
    ``_finalize_forecast`` to build the public shape.
    """
    run_key = _cache_run_key()
    if run_key is None:
        return None
    return _kml_cache[run_key][1].forecasts


def get_cached_run_key() -> str | None:
    """Return the freshest cached run key (for timestamp math)."""
    return _cache_run_key()


def _candidate_urls(now: datetime) -> list[str]:
    """Return MOSMIX-S URLs to try, best first.

    DWD publishes MOSMIX-S hourly (filenames carry the issue hour) plus a
    ``MOSMIX_S_LATEST_240.kmz`` alias. Try the exact current run first so the
    cache stays keyed by run, then fall back to LATEST.
    """
    date_str = now.strftime("%Y%m%d%H")
    return [
        f"{DWD_MOSMIX_BASE}/MOSMIX_S_{date_str}_240.kmz",
        MOSMIX_LATEST_URL,
    ]


def _finalize_forecast(raw_fc: list[dict[str, float]], timesteps: list[float]) -> list[dict]:
    """Convert a raw per-station series into the public forecast shape."""
    result = []
    for ts, fc in zip(timesteps, raw_fc, strict=False):
        entry = {"ts": ts}
        entry.update(fc)
        # RR1c is total precipitation (already includes stratiform rain).
        stratiform = entry.pop("precip_rate_strat", None)
        if "precip_rate" in entry:
            entry["precipitation"] = entry.pop("precip_rate")
        elif stratiform is not None:
            entry["precipitation"] = stratiform
        if "precip_rate_3h" in entry:
            entry["precipitation_3h"] = entry.pop("precip_rate_3h")
        r101 = entry.pop("precip_probability_r101", None)
        wwp = entry.pop("precip_probability_wwp", None)
        if r101 is not None:
            entry["precip_probability"] = r101
        elif wwp is not None:
            entry["precip_probability"] = wwp
        if "wind_gust" not in entry and "wind_gust_3h" in entry:
            entry["wind_gust"] = entry["wind_gust_3h"]
        if "solar_radiation_raw" in entry:
            entry["solar_radiation"] = entry.pop("solar_radiation_raw")
        if "visibility_raw" in entry:
            entry["visibility"] = entry.pop("visibility_raw")
        if "cloud_cover_fallback" in entry and "cloud_cover" not in entry:
            entry["cloud_cover"] = entry.pop("cloud_cover_fallback")
        entry.pop("cloud_cover_fallback", None)
        entry.pop("weather_code_w2", None)
        result.append(entry)
    return result


def _read_kmz(payload: bytes, station_ids: set[str]) -> _MosmixRun:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        name = next((name for name in archive.namelist() if name.endswith(".kml")), None)
        if not name:
            raise ValueError("No KML member")
        with archive.open(name) as member:
            return _parse_mosmix_kml_stream(member, wanted=station_ids)


def next_mosmix_check(issue_ts: float, checked_at: float) -> float:
    """Check at the next issue hour, or retry a lagging LATEST after ten minutes."""
    next_run = (int(issue_ts) // 3600 + 1) * 3600
    if checked_at < next_run:
        return next_run
    return min(checked_at + 600, (int(checked_at) // 3600 + 1) * 3600)


async def _load_mosmix_run(session: aiohttp.ClientSession, station_ids: set[str]) -> _MosmixRun | None:
    now = datetime.now(UTC)
    checked_at = now.timestamp()
    _evict_stale_cache(checked_at)
    key = _cache_run_key()
    cached = _kml_cache[key][1] if key else None
    covered = cached is not None and not (station_ids & cached.station_ids) - cached.forecasts.keys() - cached.missing
    if cached and cached.issue_time and covered and checked_at < next_mosmix_check(cached.issue_time.timestamp(), cached.cached_at):
        return cached

    last_error = None
    for url in _candidate_urls(now):
        # LATEST often lags the issue hour. Revalidate it without downloading
        # and parsing another full KMZ unless we need a new station's arrays.
        headers = cached.latest_validators if cached and covered and url == MOSMIX_LATEST_URL else {}
        try:
            async with asyncio.timeout(120), session.get(url, headers=headers) as resp:
                if resp.status == 304 and headers and key and cached:
                    cached.cached_at = checked_at
                    _kml_cache[key] = (checked_at, cached)
                    return cached
                if resp.status != 200:
                    last_error = f"HTTP {resp.status}"
                    continue
                data = await resp.read()
            run = await asyncio.to_thread(_read_kmz, data, station_ids)
            if url == MOSMIX_LATEST_URL:
                run.latest_validators = {
                    request: resp.headers[response]
                    for request, response in (("If-None-Match", "ETag"), ("If-Modified-Since", "Last-Modified"))
                    if response in resp.headers
                }
            if not run.issue_time or not run.timesteps:
                raise ValueError("Missing issue time or forecast time steps")
        except (TimeoutError, aiohttp.ClientError, zipfile.BadZipFile, ET.ParseError, ValueError, OSError) as exc:
            last_error = str(exc) or type(exc).__name__
            continue
        key = run.issue_time.strftime("%Y%m%d%H")
        if (previous := _kml_cache.get(key)) and run.timesteps == previous[1].timesteps:
            run.forecasts = {**previous[1].forecasts, **run.forecasts}
            run.missing.update(previous[1].missing)
        run.missing.update(station_ids - run.forecasts.keys())
        _kml_cache[key] = (checked_at, run)
        return run
    _LOGGER.warning("MOSMIX-S fetch failed: %s", last_error)
    return None


async def fetch_mosmix_run(
    session: aiohttp.ClientSession, station_ids: set[str],
) -> tuple[float, dict[str, list[dict]]] | None:
    """Return the actual KML issue time and requested stations' valid-time series."""
    if not station_ids:
        return None
    lock = _fetch_locks.setdefault(session, asyncio.Lock())
    async with lock:
        run = await _load_mosmix_run(session, station_ids)
    if not run or not run.issue_time:
        return None
    return run.issue_time.timestamp(), {
        sid: _finalize_forecast(run.forecasts[sid], run.timesteps)
        for sid in station_ids if sid in run.forecasts
    }


async def fetch_mosmix_forecasts(
    session: aiohttp.ClientSession, station_ids: set[str],
) -> dict[str, list[dict]]:
    """Fetch a batch without materializing other stations' forecast arrays."""
    result = await fetch_mosmix_run(session, station_ids)
    return result[1] if result else {}


async def fetch_mosmix_forecast(
    session: aiohttp.ClientSession,
    station_id: str,
) -> list[dict] | None:
    """Fetch MOSMIX-S forecast for a single station.

    Thin wrapper over :func:`fetch_mosmix_forecasts` (kept for API
    compatibility). Returns None when the station is not a MOSMIX site —
    an expected condition for many CDC observation stations.
    """
    result = await fetch_mosmix_forecasts(session, {station_id})
    return result.get(station_id)


async def fetch_mosmix_l_forecast(
    session: aiohttp.ClientSession,
    station_id: str,
) -> list[dict] | None:
    """Fetch single-station MOSMIX-L (~18 KB) for 1 h probabilities and extra fields."""
    now_ts = time.time()
    _evict_stale_cache(now_ts)
    cached = _mosmix_l_cache.get(station_id)
    if cached and (now_ts - cached[0]) < MOSMIX_UPDATE_INTERVAL:
        return cached[2]
    headers = cached[1] if cached else {}
    url = f"{DWD_MOSMIX_L_SINGLE_BASE}/{station_id}/kml/MOSMIX_L_LATEST_{station_id}.kmz"
    try:
        async with asyncio.timeout(20), session.get(url, headers=headers) as resp:
            if resp.status == 304 and cached:
                _mosmix_l_cache[station_id] = (now_ts, cached[1], cached[2])
                return cached[2]
            if resp.status == 404:
                _mosmix_l_cache[station_id] = (now_ts, {}, None)
                return None
            if resp.status != 200:
                return cached[2] if cached else None
            payload = await resp.read()
            validators = {
                request: resp.headers[response]
                for request, response in (
                    ("If-None-Match", "ETag"),
                    ("If-Modified-Since", "Last-Modified"),
                )
                if response in resp.headers
            }
        run = await asyncio.to_thread(_read_kmz, payload, {station_id})
    except (
        TimeoutError,
        aiohttp.ClientError,
        zipfile.BadZipFile,
        ET.ParseError,
        ValueError,
        OSError,
    ) as exc:
        _LOGGER.debug("MOSMIX-L fetch for %s failed: %s", station_id, exc)
        return cached[2] if cached else None

    raw = run.forecasts.get(station_id)
    series = _finalize_forecast(raw, run.timesteps) if raw and run.timesteps else None
    _mosmix_l_cache[station_id] = (now_ts, validators, series)
    return series


def merge_mosmix_series(
    mosmix_s: list[dict], mosmix_l: list[dict] | None
) -> list[dict]:
    """Overlay single-station MOSMIX-L fields (e.g. 1 h probabilities) onto MOSMIX-S."""
    if not mosmix_l:
        return mosmix_s
    if not mosmix_s:
        return mosmix_l
    l_by_ts = {entry["ts"]: entry for entry in mosmix_l if "ts" in entry}
    merged: list[dict] = []
    for entry in mosmix_s:
        extra = l_by_ts.get(entry.get("ts"))
        if extra:
            # Hourly MOSMIX-S stays primary for core hourly variables while
            # MOSMIX-L supplies 1 h probabilities and elements absent from S.
            combined = {**extra, **entry}
            for prob_key in (
                "precip_probability",
                "thunderstorm_probability",
                "freezing_rain_probability",
                "solid_precip_probability",
                "low_visibility_probability",
                "precip_duration_1h",
                "min_surface_temp_12h",
            ):
                if prob_key in extra:
                    combined[prob_key] = extra[prob_key]
            merged.append(combined)
        else:
            merged.append(entry)
    return merged

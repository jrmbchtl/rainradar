from __future__ import annotations

import asyncio
from bisect import bisect_left
from datetime import UTC, datetime, timedelta
import logging
import os
from pathlib import Path
import tempfile
import time
from typing import Any
import xml.etree.ElementTree as ET

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    AIR_QUALITY_SCAN_INTERVAL,
    ATTR_TEMPERATURE_FORECAST,
    CONF_ENABLE_AIR_QUALITY,
    CONF_ENABLE_FIRE_DANGER,
    CONF_ENABLE_FORECAST,
    CONF_ENABLE_PARTICULATES,
    CONF_ENABLE_POLLEN,
    CONF_ENABLE_THERMAL_STRESS,
    CONF_ENABLE_WARNINGS,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    DWD_WMS_BASE,
    DWD_WMS_RADAR_LAYER,
    DWD_WMS_RADAR_STYLE,
    DWD_WMS_VERSION,
    FIRE_DANGER_SCAN_INTERVAL,
    FRAME_INTERVAL_MIN,
    GERMANY_BBOX_LONLAT,
    NOWCAST_FRAMES,
    PAST_FRAMES,
    POLLEN_SCAN_INTERVAL,
    RADAR_BBOX_MERCATOR,
    RADAR_IMG_HEIGHT,
    RADAR_IMG_WIDTH,
    THERMAL_STRESS_SCAN_INTERVAL,
    WARNINGS_SCAN_INTERVAL,
    LocationSpec,
    frames_cache_dir,
    frames_url_prefix,
    latlon_to_radar_pixel,
    pixel_intensity,
    resolve_location_specs,
    safe_frame_filename,
)
from .dwd_extra import (
    fetch_dwd_fire_danger,
    fetch_dwd_pollen,
    fetch_dwd_thermal_stress,
)
from .mosmix import (
    fetch_mosmix_l_forecast,
    fetch_mosmix_run,
    fetch_mosmix_stations,
    merge_mosmix_series,
    next_mosmix_check,
)
from .openmeteo import fetch_openmeteo_air_quality
from .station_mapping import DWDStation, find_nearest_stations
from .warnings import (
    fetch_dwd_warnings,
    format_warning_details,
    resolve_warnings_for_coordinates,
    warning_headline_from_warnings,
    warning_level_from_warnings,
)

_LOGGER = logging.getLogger(__name__)

AIR_QUALITY_FIELDS = (
    "aqi_european",
    "aqi_us",
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "ozone",
    "sulphur_dioxide",
    "carbon_monoxide",
    "ammonia",
    "dust",
    "aerosol_optical_depth",
    "alder_pollen",
    "birch_pollen",
    "grass_pollen",
    "mugwort_pollen",
    "olive_pollen",
    "ragweed_pollen",
)

MOSMIX_CURRENT_FIELDS = (
    "surface_temp_5cm",
    "min_surface_temp_12h",
    "precip_probability",
    "precip_prob_6h",
    "heavy_precip_prob_6h",
    "precip_duration_1h",
    "thunderstorm_probability",
    "freezing_rain_probability",
    "solid_precip_probability",
    "fog_probability",
    "low_visibility_probability",
    "wind_gust_prob_25kt",
    "wind_gust_prob_40kt",
    "wind_gust_prob_55kt",
)


async def async_remove_mosmix_store(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the persisted MOSMIX result for a removed entry."""
    await Store(hass, 1, f"{DOMAIN}_mosmix_{entry_id}", private=True).async_remove()


def _frame_timestamp(ts: str) -> float:
    """Parse a radar frame's ``YYYY-MM-DDTHH:MM:SSZ`` timestamp."""
    return (
        datetime.strptime(
            ts.replace("Z", "").replace(":", "-")[:16], "%Y-%m-%dT%H-%M"
        )
        .replace(tzinfo=UTC)
        .timestamp()
    )


def _slots_from_pixels(
    pixels: list[tuple[str, tuple[int, int, int, int] | None]],
) -> tuple[list[dict[str, float]], float] | None:
    """Build rain slots and the 2 h total from per-frame pixel samples."""
    slots: list[dict[str, float]] = []
    slot_start: float | None = None
    total_mm = 0.0

    def _close_slot(end: float) -> None:
        nonlocal slot_start
        if slot_start is not None:
            slots.append({"start": slot_start, "end": end})
            slot_start = None

    for ts_str, px in pixels:
        if not ts_str or px is None:
            return None
        r, g, b, a = px
        if a > 0:
            rate = pixel_intensity(r, g, b)
            if rate is None:  # e.g. the WMS contour line
                return None
            if slot_start is None:
                slot_start = _frame_timestamp(ts_str)
            total_mm += rate * (FRAME_INTERVAL_MIN / 60.0)
        elif min(r, g, b) < 250:
            # Neutralization keeps the provider's RGB: grey means no coverage,
            # transparent white is the published dry band.
            return None
        else:
            _close_slot(_frame_timestamp(ts_str))

    if pixels:
        last_ts = pixels[-1][0]
        if last_ts:
            _close_slot(_frame_timestamp(last_ts) + FRAME_INTERVAL_MIN * 60)
    return slots, round(total_mm, 2)


def _sample_frames(
    frame_paths: list[tuple[str, Path]],
    points: dict[str, tuple[int, int]],
) -> dict[str, list[tuple[str, tuple[int, int, int, int] | None]]]:
    """Decode every frame once and sample all configured locations from it.

    The previous implementation opened each 1200x900 RGBA PNG once *per
    location*, i.e. 24 full decodes x location. One decode per frame serves
    every point.
    """
    from PIL import Image

    sampled: dict[str, list[tuple[str, tuple[int, int, int, int] | None]]] = {
        key: [] for key in points
    }
    for ts_str, path in frame_paths:
        pixels: dict[str, tuple[int, int, int, int] | None] = {}
        try:
            with Image.open(path) as img:
                rgba = img.convert("RGBA")
                for key, (col, row) in points.items():
                    pixels[key] = rgba.getpixel((col, row))
        except Exception:
            pixels = dict.fromkeys(points)
        for key in points:
            sampled[key].append((ts_str, pixels.get(key)))
    return sampled


class RadarDataCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Slow coordinator for radar frames and forecast data.

    Fetches radar composite PNGs, MOSMIX-S forecast and DWD warnings. Runs in
    the background so sensor updates are not blocked. Optional sources are
    refreshed on their own cadence (see the ``*_SCAN_INTERVAL`` constants)
    rather than on every radar tick.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
    ) -> None:
        self.entry = entry
        scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_radar",
            update_interval=timedelta(seconds=scan_interval),
        )
        self._mosmix_stations: list[DWDStation] = []
        self._cache_dir: Path = frames_cache_dir(hass.config.path(""), entry.entry_id)
        self._url_prefix: str = frames_url_prefix(entry.entry_id)
        self._last_frame_error: str | None = None
        self._frame_limit = hass.data.setdefault(f"{DOMAIN}_frame_limit", asyncio.Semaphore(4))
        self._warnings: list[dict] | None = None
        self._last_fetch: dict[str, float] = {}
        # MOSMIX expands to ~630 MB of KML; persist the per-location result so a
        # restart inside the same hourly run window does not re-download it.
        self._mosmix_store: Store = Store(
            hass, 1, f"{DOMAIN}_mosmix_{entry.entry_id}", private=True
        )
        self._cached_mosmix: dict[str, list[dict]] = {}
        self._mosmix_station_by_location: dict[str, str] = {}
        self._mosmix_l_by_location: dict[str, list[dict]] = {}
        self._mosmix_positions: dict[str, list[float]] = {}
        self._mosmix_checked_at = 0.0
        self._mosmix_hydrated = False
        self._woodland_fire_stations: list[DWDStation] = []
        self._grassland_fire_stations: list[DWDStation] = []
        self._pollen_by_location: dict[str, dict[str, Any]] = {}
        self._thermal_by_location: dict[str, dict[str, Any]] = {}
        self._fire_by_location: dict[str, dict[str, Any]] = {}
        self._extra_positions: dict[str, list[float]] = {}

    def _fetch_due(self, key: str, interval: int) -> bool:
        """Return True when ``key`` has not been refreshed for ``interval`` s."""
        return (time.time() - self._last_fetch.get(key, 0.0)) >= interval

    def _mark_fetched(self, key: str) -> None:
        self._last_fetch[key] = time.time()

    async def _hydrate_mosmix(self) -> None:
        """Load the persisted MOSMIX result once per coordinator instance."""
        self._mosmix_hydrated = True
        try:
            stored = await self._mosmix_store.async_load()
        except Exception as exc:  # corrupt store must not break setup
            _LOGGER.debug("MOSMIX store load failed: %s", exc)
            return
        if not isinstance(stored, dict):
            return
        issue, checked = stored.get("issue_time"), stored.get("checked_at")
        if not isinstance(issue, (float, int)) or not isinstance(checked, (float, int)):
            return  # Older stores used CDC IDs or inferred their issue time.
        positions, forecasts = stored.get("positions"), stored.get("by_location")
        if not isinstance(positions, dict) or not isinstance(forecasts, dict):
            return
        self._last_fetch["mosmix"] = issue
        self._mosmix_checked_at = checked
        self._cached_mosmix = forecasts
        self._mosmix_positions = positions
        station_ids = stored.get("station_ids")
        if isinstance(station_ids, dict):
            self._mosmix_station_by_location = {
                k: v for k, v in station_ids.items() if isinstance(v, str)
            }

    async def _refresh_mosmix(self, locations: list[LocationSpec], now: float) -> bool:
        if not self.entry.options.get(CONF_ENABLE_FORECAST, True):
            return False
        positions = {loc.loc_key: [loc.latitude, loc.longitude] for loc in locations}
        issue = self._last_fetch.get("mosmix", 0)
        if not positions or (
            positions == self._mosmix_positions and now < next_mosmix_check(issue, self._mosmix_checked_at)
        ):
            return False
        if not self._mosmix_stations:
            self._mosmix_stations = await fetch_mosmix_stations(self._session)
        candidates = {}
        for loc in locations:
            nearest = find_nearest_stations(loc.latitude, loc.longitude, self._mosmix_stations)
            candidates[loc.loc_key] = [station.station_id for station, _ in nearest]
        ids = {sid for group in candidates.values() for sid in group}
        if not (run := await fetch_mosmix_run(self._session, ids)):
            return False
        issue, forecasts = run
        if issue < self._last_fetch.get("mosmix", 0):
            return False
        by_location = {}
        station_ids: dict[str, str] = {}
        for key, group in candidates.items():
            for station_id in group:
                if forecast := forecasts.get(station_id):
                    by_location[key] = forecast
                    station_ids[key] = station_id
                    break
        self._last_fetch["mosmix"] = issue
        self._mosmix_checked_at = now
        self._cached_mosmix = by_location
        self._mosmix_station_by_location = station_ids
        self._mosmix_positions = positions
        try:
            await self._mosmix_store.async_save({
                "issue_time": issue,
                "checked_at": now,
                "positions": positions,
                "by_location": by_location,
                "station_ids": station_ids,
            })
        except Exception as exc:
            _LOGGER.debug("MOSMIX store save failed: %s", exc)
        return bool(by_location)

    async def _refresh_mosmix_l(self, locations: list[LocationSpec]) -> None:
        """Fetch ~18 KB single-station MOSMIX-L files for 1 h probabilities."""
        if not self.entry.options.get(CONF_ENABLE_FORECAST, True):
            return
        if not self._mosmix_station_by_location:
            return
        wanted_sids = {
            sid
            for loc in locations
            if (sid := self._mosmix_station_by_location.get(loc.loc_key))
        }
        if not wanted_sids:
            return
        fetched = await asyncio.gather(
            *(fetch_mosmix_l_forecast(self._session, sid) for sid in wanted_sids),
            return_exceptions=True,
        )
        by_sid = {
            sid: res
            for sid, res in zip(wanted_sids, fetched, strict=True)
            if isinstance(res, list)
        }
        for loc in locations:
            sid = self._mosmix_station_by_location.get(loc.loc_key)
            if sid and sid in by_sid:
                self._mosmix_l_by_location[loc.loc_key] = by_sid[sid]

    @property
    def _session(self) -> aiohttp.ClientSession:
        """Return the shared aiohttp client session."""
        return aiohttp_client.async_get_clientsession(self.hass)

    @property
    def health_state(self) -> bool:
        return self.last_update_success and bool((self.data or {}).get("radar_frames", {}).get("nowcast")) and not self._last_frame_error

    async def _generate_radar_timestamps(self) -> dict[str, list[str]]:
        # RV's published WMS time extent ends at the run's +120 min forecast.
        # Using the wall clock can promote a prediction while DWD is delayed.
        url = ("https://maps.dwd.de/geoserver/dwd/Niederschlagsradar/wms"
               f"?service=WMS&request=GetCapabilities&version={DWD_WMS_VERSION}")
        async with asyncio.timeout(15), self._session.get(url, headers={"Accept-Encoding": "identity"}) as resp:
            resp.raise_for_status()
            root = ET.fromstring(await resp.read())
        extent = root.find(".//Layer[Name='Niederschlagsradar']/Extent[@name='time']")
        if extent is None or not extent.text:
            raise ValueError("Missing DWD radar time extent")
        _start, end, step = extent.text.strip().split("/")
        if step != "PT5M":
            raise ValueError(f"Unexpected radar frame interval: {step}")
        issue = datetime.fromisoformat(end).astimezone(UTC) - timedelta(hours=2)
        if abs(datetime.now(UTC) - issue) > timedelta(minutes=30):
            raise ValueError(f"DWD radar run is not current: {issue.isoformat()}")
        def timestamp(offset: int) -> str:
            return (issue + timedelta(minutes=FRAME_INTERVAL_MIN * offset)).strftime("%Y-%m-%dT%H:%M:%SZ")

        return {"past": [timestamp(i) for i in range(1 - PAST_FRAMES, 1)],
                "nowcast": [timestamp(i) for i in range(1, NOWCAST_FRAMES + 1)]}

    def _wms_url(self, layer: str, style: str, timestamp: str) -> str:
        from urllib.parse import quote
        ts = quote(timestamp, safe="")
        return (
            f"{DWD_WMS_BASE}?service=WMS&version={DWD_WMS_VERSION}"
            f"&request=GetMap&layers={layer}&styles={style}"
            f"&bbox={RADAR_BBOX_MERCATOR}&width={RADAR_IMG_WIDTH}&height={RADAR_IMG_HEIGHT}"
            f"&format=image/png&srs=EPSG:3857&time={ts}&transparent=true"
        )

    async def _download_frame(self, timestamp: str, path: Path) -> str | None:
        url = self._wms_url(DWD_WMS_RADAR_LAYER, DWD_WMS_RADAR_STYLE, timestamp)
        try:
            async with self._frame_limit:
                async with asyncio.timeout(30), self._session.get(url) as resp:
                    if resp.status != 200:
                        return f"HTTP {resp.status}"
                    data = await resp.read()
                if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    return "WMS did not return a PNG"
                await self.hass.async_add_executor_job(self._write_frame, path, data)
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError) as exc:
            return f"{type(exc).__name__}: {exc}"
        return None

    @staticmethod
    def _write_frame(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as tmp:
            temp_path = Path(tmp.name)
        try:
            temp_path.write_bytes(data)
            RadarDataCoordinator._neutralize_png_inplace(temp_path)
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)

    @staticmethod
    def _neutralize_png_inplace(path: Path) -> None:
        """Make neutral DWD pixels transparent before publishing a frame."""
        from PIL import Image, ImageChops

        with Image.open(path) as source:
            if source.size != (RADAR_IMG_WIDTH, RADAR_IMG_HEIGHT):
                raise ValueError(f"Unexpected WMS image size: {source.size}")
            image = source.convert("RGBA")
        try:
            import numpy as np
        except ImportError:
            # Pillow's channel operations also run in C, without Python pixel lists.
            red, green, blue, alpha = image.split()
            spread = ImageChops.subtract(ImageChops.lighter(ImageChops.lighter(red, green), blue),
                                         ImageChops.darker(ImageChops.darker(red, green), blue))
            image.putalpha(ImageChops.darker(alpha, spread.point(lambda n: 0 if n <= 4 else 255)))
        else:
            arr = np.array(image)
            rgb = arr[:, :, :3]
            arr[:, :, 3][np.ptp(rgb, axis=2) <= 4] = 0
            image = Image.fromarray(arr)
        image.save(path, "PNG")

    async def _prefetch_frames(self, frames: dict[str, list[str]]) -> dict[str, list[dict]]:
        directory = self._cache_dir / DWD_WMS_RADAR_LAYER
        def cached_names() -> set[str]:
            return set(os.listdir(directory)) if directory.is_dir() else set()

        cached = await self.hass.async_add_executor_job(cached_names)
        # Including the cache format in each name invalidates legacy PNGs once;
        # unversioned frames have unknown provenance and age out normally.
        issue = frames["past"][-1].replace(":", "-")
        async def frame(kind: str, ts: str) -> tuple[str, dict | None, str | None]:
            revision = "obs" if kind == "past" else issue
            name = f"{safe_frame_filename(ts)[:-4]}_v2_{revision}.png"
            if name not in cached:
                error = await self._download_frame(ts, directory / name)
                if error:
                    return kind, None, error
            return kind, {"ts": ts, "url": f"{self._url_prefix}/{DWD_WMS_RADAR_LAYER}/{name}"}, None

        entries = await asyncio.gather(*(frame(kind, ts) for kind, times in frames.items() for ts in times))
        result: dict[str, list[dict]] = {"past": [], "nowcast": []}
        errors = []
        for kind, entry, error in entries:
            if entry:
                result[kind].append(entry)
            elif error:
                errors.append(error)
        if any(result.values()):
            self._last_fetch["radar"] = _frame_timestamp(frames["past"][-1])
        self._last_frame_error = f"{len(errors)}/{len(entries)} frames failed: {errors[0]}" if errors else None
        return result

    async def _fetch_radar_frames(self) -> dict[str, list[dict]]:
        try:
            frames = await self._generate_radar_timestamps()
            return await self._prefetch_frames(frames)
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError, ET.ParseError) as exc:
            self._last_frame_error = str(exc) or type(exc).__name__
            return {"past": [], "nowcast": []}

    async def _evict_old_frames(self) -> None:
        await asyncio.to_thread(self._evict_old_frames_sync)

    def _evict_old_frames_sync(self) -> None:
        cutoff = datetime.now(UTC) - timedelta(hours=6)
        if not self._cache_dir.exists():
            return
        try:
            layer_dirs = list(self._cache_dir.iterdir())
        except OSError:
            return
        for layer_dir in layer_dirs:
            if not layer_dir.is_dir():
                continue
            try:
                files = list(layer_dir.iterdir())
            except OSError:
                continue
            for f in files:
                if not f.is_file() or not f.name.endswith(".png"):
                    continue
                file_dt = None
                for fmt in ("%Y-%m-%dT%H-%M-%SZ", "%Y-%m-%dT%H-%M-%S", "%Y-%m-%d"):
                    try:
                        file_dt = datetime.strptime(f.stem.partition("_v2_")[0], fmt).replace(tzinfo=UTC)
                        break
                    except ValueError:
                        continue
                if file_dt is None:
                    continue
                if file_dt < cutoff:
                    try:
                        f.unlink()
                    except OSError:
                        pass

    @staticmethod
    def _interpolate_hourly_to_4h(
        entries: list[dict],
        now_ts: float,
    ) -> list[dict]:
        """Linearly interpolate hourly {ts, temperature} entries to 15-min steps for 4h."""
        points = sorted(
            (float(f["ts"]), float(f["temperature"]))
            for f in entries
            if f.get("ts") is not None and f.get("temperature") is not None
        )
        if len(points) < 2:
            return []
        timestamps = [p[0] for p in points]
        end_ts = now_ts + 4 * 3600
        step = 15 * 60
        result: list[dict] = []
        for slot_start in range(int(now_ts), int(end_ts), step):
            slot = float(slot_start)
            # bisect_left gives the first point at/after the slot; the value
            # interpolates against the point just before it. One O(log n)
            # lookup per slot instead of scanning every entry (O(n^2)).
            right_idx = bisect_left(timestamps, slot)
            if right_idx < len(points) and timestamps[right_idx] == slot:
                # Exact sample: use it directly (bisect_left would otherwise
                # drop the first data point entirely).
                result.append(
                    {"time": slot, "temperature": round(points[right_idx][1], 1)}
                )
                continue
            if right_idx == 0 or right_idx >= len(points):
                continue
            left_ts, left_temp = points[right_idx - 1]
            right_ts, right_temp = points[right_idx]
            if right_ts == left_ts:
                continue
            frac = (slot - left_ts) / (right_ts - left_ts)
            result.append(
                {
                    "time": slot,
                    "temperature": round(
                        left_temp + (right_temp - left_temp) * frac, 1
                    ),
                }
            )
        return result

    def _weather_hourly_by_location(self, locations: list[LocationSpec]) -> dict[str, list[dict]]:
        """Return the fast coordinator's hourly forecast series per location.

        The weather coordinator already fetches Open-Meteo hourly data for
        every location; re-fetching the same payload here (and again for UV)
        tripled the request volume for no extra information.
        """
        runtime = getattr(self.entry, "runtime_data", None)
        weather_coord = getattr(runtime, "weather_coordinator", None) if runtime else None
        if weather_coord is None or not weather_coord.last_update_success or not weather_coord.data:
            return {}
        out: dict[str, list[dict]] = {}
        weather_locations = weather_coord.data.get("locations", {})
        for loc in locations:
            data = weather_locations.get(loc.loc_key, {})
            if (data.get("latitude"), data.get("longitude")) != (loc.latitude, loc.longitude):
                continue
            if not data.get("stale") and (hourly := data.get("forecast_hourly")):
                out[loc.loc_key] = hourly
        return out

    def _shared_weather_aq(
        self, loc: LocationSpec, prev_updated_at: float, now_ts: float
    ) -> tuple[dict, float] | None:
        """Reuse fresh AQ current piggybacked on WeatherDataCoordinator's UV fetch."""
        runtime = getattr(self.entry, "runtime_data", None)
        weather_coord = getattr(runtime, "weather_coordinator", None) if runtime else None
        if weather_coord is None or not weather_coord.last_update_success or not weather_coord.data:
            return None
        wloc = weather_coord.data.get("locations", {}).get(loc.loc_key, {})
        if (wloc.get("latitude"), wloc.get("longitude")) != (loc.latitude, loc.longitude):
            return None
        if wloc.get("stale"):
            return None
        aq_cur = wloc.get("air_quality_current")
        fetched_at = wloc.get("aq_fetched_at")
        if (
            isinstance(aq_cur, dict)
            and aq_cur
            and isinstance(fetched_at, (int, float))
            and now_ts - float(fetched_at) < AIR_QUALITY_SCAN_INTERVAL
            and float(fetched_at) > prev_updated_at
        ):
            return aq_cur, float(fetched_at)
        return None

    def _select_warnings(
        self, *, enabled: bool, due: bool, result: list[dict] | None
    ) -> list[dict] | None:
        """Return the warning set to publish for this tick.

        A due fetch that failed (``result is None``) must reuse the last good
        list instead of blanking the per-location warning attributes.
        """
        if not enabled:
            return None
        if due and isinstance(result, list):
            return result
        return self._warnings

    async def _async_update_data(self) -> dict[str, Any]:
        old_data = self.data or {}
        try:
            location_specs = resolve_location_specs(self.hass, self.entry)
            if not self._mosmix_hydrated:
                await self._hydrate_mosmix()

            options = self.entry.options
            enable_forecast = options.get(CONF_ENABLE_FORECAST, True)
            enable_warnings = options.get(CONF_ENABLE_WARNINGS, True)
            enable_air_quality = options.get(CONF_ENABLE_AIR_QUALITY, True)
            enable_pollen = options.get(CONF_ENABLE_POLLEN, False)
            enable_particulates = options.get(CONF_ENABLE_PARTICULATES, False)
            enable_thermal_stress = options.get(CONF_ENABLE_THERMAL_STRESS, False)
            enable_fire_danger = options.get(CONF_ENABLE_FIRE_DANGER, False)
            need_openmeteo_aq = any(
                (enable_air_quality, enable_particulates, enable_pollen)
            )

            prev_locations = old_data.get("locations") or {}
            now_ts = datetime.now(UTC).timestamp()
            current_positions = {
                loc.loc_key: [loc.latitude, loc.longitude] for loc in location_specs
            }
            positions_changed = current_positions != self._extra_positions

            warnings_due = enable_warnings and self._fetch_due("warnings", WARNINGS_SCAN_INTERVAL)

            async def _try_warnings():
                if not warnings_due:
                    return None
                try:
                    warnings = await fetch_dwd_warnings(self._session)
                except Exception as exc:
                    _LOGGER.debug("DWD warnings fetch failed: %s", exc)
                    return None
                if isinstance(warnings, list):
                    self._mark_fetched("warnings")
                    self._warnings = warnings
                return warnings

            def _same_position(loc: LocationSpec) -> bool:
                prev = prev_locations.get(loc.loc_key, {})
                return [loc.latitude, loc.longitude] == prev.get("position")

            async def _fetch_aq(loc: LocationSpec):
                prev_at = (
                    prev_locations.get(loc.loc_key, {}).get("aq_updated_at", 0.0)
                    if _same_position(loc)
                    else 0.0
                )
                if shared := self._shared_weather_aq(loc, prev_at, now_ts):
                    return loc.loc_key, shared
                try:
                    payload = await fetch_openmeteo_air_quality(
                        self._session, loc.latitude, loc.longitude
                    )
                    return loc.loc_key, (payload, now_ts) if payload else None
                except Exception as exc:
                    _LOGGER.debug("Air quality fetch failed for %s: %s", loc.name, exc)
                    return loc.loc_key, None

            async def _try_air_quality():
                if not need_openmeteo_aq:
                    return {}
                results = await asyncio.gather(
                    *(
                        _fetch_aq(loc)
                        for loc in location_specs
                        if not _same_position(loc)
                        or now_ts - prev_locations[loc.loc_key].get("aq_updated_at", 0)
                        >= AIR_QUALITY_SCAN_INTERVAL
                    )
                )
                fresh = {key: value for key, value in results if value}
                if fresh:
                    self._mark_fetched("air_quality")
                return fresh

            async def _try_pollen():
                if not enable_pollen or not location_specs:
                    return
                if not positions_changed and not self._fetch_due("pollen", POLLEN_SCAN_INTERVAL):
                    return
                fresh = await fetch_dwd_pollen(self._session, location_specs)
                if fresh:
                    self._pollen_by_location = fresh
                    self._mark_fetched("pollen")

            async def _try_thermal():
                if not enable_thermal_stress or not location_specs:
                    return
                if not positions_changed and not self._fetch_due(
                    "thermal_stress", THERMAL_STRESS_SCAN_INTERVAL
                ):
                    return
                fresh = await fetch_dwd_thermal_stress(self._session, location_specs)
                if fresh:
                    self._thermal_by_location = fresh
                    self._mark_fetched("thermal_stress")

            async def _try_fire():
                if not enable_fire_danger or not location_specs:
                    return
                if not positions_changed and not self._fetch_due(
                    "fire_danger", FIRE_DANGER_SCAN_INTERVAL
                ):
                    return
                fresh = await fetch_dwd_fire_danger(
                    self._session,
                    location_specs,
                    self._woodland_fire_stations,
                    self._grassland_fire_stations,
                )
                if fresh:
                    self._fire_by_location = fresh
                    self._mark_fetched("fire_danger")

            async def _refresh_all_mosmix() -> bool:
                s_fresh = await self._refresh_mosmix(location_specs, now_ts)
                await self._refresh_mosmix_l(location_specs)
                return s_fresh

            frame_urls, warnings_res, aq_by_location, mosmix_fresh, *_ = await asyncio.gather(
                self._fetch_radar_frames(),
                _try_warnings(),
                _try_air_quality(),
                _refresh_all_mosmix(),
                _try_pollen(),
                _try_thermal(),
                _try_fire(),
                self._evict_old_frames(),
            )
            self._extra_positions = current_positions
            current_warnings = self._select_warnings(
                enabled=enable_warnings,
                due=warnings_due,
                result=warnings_res,
            )
            result: dict[str, Any] = {
                "radar_frames": frame_urls,
                "frame_error": self._last_frame_error,
                "source_updates": dict(self._last_fetch),
            }
            if enable_forecast:
                current_hour = now_ts - now_ts % 3600
                mosmix_out: dict[str, list[dict]] = {}
                for loc in location_specs:
                    if (
                        loc.loc_key in self._cached_mosmix
                        and self._mosmix_positions.get(loc.loc_key)
                        == [loc.latitude, loc.longitude]
                    ):
                        combined = merge_mosmix_series(
                            self._cached_mosmix[loc.loc_key],
                            self._mosmix_l_by_location.get(loc.loc_key),
                        )
                        mosmix_out[loc.loc_key] = [
                            fc for fc in combined if fc["ts"] >= current_hour
                        ]
                result["mosmix_by_location"] = mosmix_out

            weather_hourly = self._weather_hourly_by_location(location_specs) if enable_forecast else {}

            # One PNG decode per nowcast frame, sampled at every location.
            nowcast_frames = (frame_urls or {}).get("nowcast") or []
            sampled: dict[str, list[tuple[str, tuple[int, int, int, int] | None]]] = {}
            if nowcast_frames and location_specs:
                points = {
                    loc.loc_key: latlon_to_radar_pixel(loc.latitude, loc.longitude)
                    for loc in location_specs
                    if GERMANY_BBOX_LONLAT[0] <= loc.longitude <= GERMANY_BBOX_LONLAT[2]
                    and GERMANY_BBOX_LONLAT[1] <= loc.latitude <= GERMANY_BBOX_LONLAT[3]
                }
                frame_paths = [
                    (
                        frame.get("ts", ""),
                        self._cache_dir / DWD_WMS_RADAR_LAYER / frame["url"].rsplit("/", 1)[-1],
                    )
                    for frame in nowcast_frames
                ]
                if points:
                    sampled = await asyncio.to_thread(_sample_frames, frame_paths, points)

            radar_locations: dict[str, dict] = {}
            mosmix_by_loc = result.get("mosmix_by_location") or {}
            for loc in location_specs:
                loc_data: dict[str, Any] = {"position": [loc.latitude, loc.longitude]}
                prev = prev_locations.get(loc.loc_key, {}) if _same_position(loc) else {}
                if need_openmeteo_aq:
                    if fresh_pair := aq_by_location.get(loc.loc_key):
                        fresh_payload, fetched_ts = fresh_pair
                        loc_data.update(fresh_payload)
                        loc_data["aq_updated_at"] = fetched_ts
                    elif now_ts - prev.get("aq_updated_at", 0) < AIR_QUALITY_SCAN_INTERVAL:
                        loc_data.update({key: prev[key] for key in (*AIR_QUALITY_FIELDS, "aq_updated_at") if key in prev})

                if enable_pollen and (pollen_info := self._pollen_by_location.get(loc.loc_key)):
                    loc_data.update(pollen_info)
                if enable_thermal_stress and (thermal_info := self._thermal_by_location.get(loc.loc_key)):
                    loc_data.update(thermal_info)
                if enable_fire_danger and (fire_info := self._fire_by_location.get(loc.loc_key)):
                    loc_data.update(fire_info)

                if isinstance(current_warnings, list):
                    matching = resolve_warnings_for_coordinates(current_warnings, loc.latitude, loc.longitude)
                    loc_data["warning_level"] = warning_level_from_warnings(matching)
                    headline = warning_headline_from_warnings(matching)
                    if headline:
                        loc_data["warning_headline"] = headline
                    loc_data["warning_count"] = len(matching)
                    if matching:
                        details = format_warning_details(matching)
                        if details:
                            loc_data["warnings"] = details
                            loc_data["warning_top"] = details[0]

                if enable_forecast and (mos_series := mosmix_by_loc.get(loc.loc_key)):
                    nearest_mos = min(mos_series, key=lambda fc: abs(fc["ts"] - now_ts))
                    if abs(nearest_mos["ts"] - now_ts) <= 3 * 3600:
                        for m_key in MOSMIX_CURRENT_FIELDS:
                            if nearest_mos.get(m_key) is not None:
                                loc_data[m_key] = nearest_mos[m_key]

                # Rain slots + rain_2h_total from the shared frame samples.
                pixels = sampled.get(loc.loc_key)
                estimate = _slots_from_pixels(pixels) if pixels and len(pixels) == NOWCAST_FRAMES else None
                if estimate is not None:
                    slots, total = estimate
                    loc_data["rain_slots"] = slots
                    loc_data["rain_2h_total"] = total
                else:
                    # An incomplete new horizon cannot establish a two-hour total.
                    loc_data["rain_slots"] = None
                    loc_data["rain_2h_total"] = None

                # 4 h temperature forecast: overlay station-calibrated MOSMIX temperatures
                # over the fast coordinator's hourly series when available.
                if enable_forecast:
                    hourly_by_ts: dict[float, float] = {}
                    for hour in weather_hourly.get(loc.loc_key, []):
                        if hour.get("ts") is not None and hour.get("temperature") is not None:
                            hourly_by_ts[float(hour["ts"])] = float(hour["temperature"])
                    for mos_hour in mosmix_by_loc.get(loc.loc_key, []):
                        if mos_hour.get("ts") is not None and mos_hour.get("temperature") is not None:
                            hourly_by_ts[float(mos_hour["ts"])] = float(mos_hour["temperature"])
                    if hourly_by_ts:
                        temps = [
                            {"ts": ts_val, "temperature": temp_val}
                            for ts_val, temp_val in sorted(hourly_by_ts.items())
                        ]
                        forecast = self._interpolate_hourly_to_4h(temps, now_ts)
                        if forecast:
                            loc_data[ATTR_TEMPERATURE_FORECAST] = forecast

                radar_locations[loc.loc_key] = loc_data

            # A WMS outage must not hide warnings, air quality, or DWD health/fire
            # feeds still within their own refresh intervals.
            if self._last_frame_error and not any(frame_urls.values()) and current_warnings is None:
                aq_current = any("aq_updated_at" in loc for loc in radar_locations.values())
                mosmix_current = any(result.get("mosmix_by_location", {}).values()) and (
                    mosmix_fresh or now_ts < next_mosmix_check(self._last_fetch["mosmix"], self._mosmix_checked_at)
                )
                extra_current = any(
                    any(k in loc for k in ("pollen_risk", "thermal_stress", "forest_fire_danger", "grassland_fire_danger"))
                    for loc in radar_locations.values()
                )
                if not aq_current and not mosmix_current and not extra_current:
                    raise UpdateFailed(f"No fresh radar data: {self._last_frame_error}")

            result["locations"] = radar_locations
            result["last_update"] = (
                datetime.fromtimestamp(max(self._last_fetch.values()), UTC).isoformat() if self._last_fetch else None
            )
            return result
        except UpdateFailed:
            raise
        except Exception as exc:
            raise UpdateFailed(f"Radar data update failed: {exc}") from exc

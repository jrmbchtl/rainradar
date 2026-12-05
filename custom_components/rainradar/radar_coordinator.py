from __future__ import annotations

import asyncio
from bisect import bisect_left
from datetime import UTC, datetime, timedelta
import logging
import os
from pathlib import Path
import time
from typing import Any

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
    CONF_ENABLE_FORECAST,
    CONF_ENABLE_WARNINGS,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    DWD_WMS_RADAR_LAYER,
    DWD_WMS_RADAR_STYLE,
    DWD_WMS_VERSION,
    FORECAST_SCAN_INTERVAL,
    FRAME_INTERVAL_MIN,
    NOWCAST_FRAMES,
    PAST_FRAMES,
    RADAR_BBOX_MERCATOR,
    RADAR_IMG_HEIGHT,
    RADAR_IMG_WIDTH,
    WARNINGS_SCAN_INTERVAL,
    frames_cache_dir,
    frames_url_prefix,
    latlon_to_radar_pixel,
    pixel_intensity,
    resolve_location_specs,
    safe_frame_filename,
)
from .mosmix import fetch_mosmix_forecasts, get_mosmix_station_ids
from .openmeteo import fetch_openmeteo_air_quality
from .station_mapping import DWDStation, find_nearest_stations
from .warnings import (
    fetch_dwd_warnings,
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
) -> tuple[list[dict[str, float]], float]:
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
        if not ts_str:
            _close_slot(0)
            continue
        if px is None:
            _close_slot(_frame_timestamp(ts_str))
            continue
        r, g, b, a = px
        if a > 0:
            ft = _frame_timestamp(ts_str)
            if slot_start is None:
                slot_start = ft
            total_mm += pixel_intensity(r, g, b) * (FRAME_INTERVAL_MIN / 60.0)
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
        stations: list[DWDStation],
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
        self._stations = stations
        self._health_state = True
        self._last_warning_ts: float = 0
        self._cache_dir: Path = frames_cache_dir(hass.config.path(""), entry.entry_id)
        self._url_prefix: str = frames_url_prefix(entry.entry_id)
        self._last_frame_error: str | None = None
        self._cache_reprocessed = False
        self._last_fetch: dict[str, float] = {}
        # MOSMIX is a ~630 MB download; persist the per-location result so a
        # restart inside the same hourly run window does not re-download it.
        self._mosmix_store: Store = Store(
            hass, 1, f"{DOMAIN}_mosmix_{entry.entry_id}", private=True
        )
        self._cached_mosmix: dict[str, list[dict]] | None = None
        self._mosmix_hydrated = False
        try:
            from importlib.util import find_spec

            self._pil_available = find_spec("PIL") is not None
        except (ImportError, ValueError):
            self._pil_available = False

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
        saved_at = stored.get("saved_at")
        by_location = stored.get("by_location")
        if not isinstance(saved_at, (int, float)) or not isinstance(by_location, dict):
            return
        if (time.time() - saved_at) >= FORECAST_SCAN_INTERVAL:
            return
        self._cached_mosmix = by_location
        # Treat hydration as the fetch for cadence purposes: the next download
        # happens when the saved result is one full interval old.
        self._last_fetch["mosmix"] = float(saved_at)

    async def _persist_mosmix(self, by_location: dict[str, list[dict]]) -> None:
        try:
            await self._mosmix_store.async_save(
                {"saved_at": time.time(), "by_location": by_location}
            )
        except Exception as exc:  # persistence is best-effort
            _LOGGER.debug("MOSMIX store save failed: %s", exc)

    async def async_remove_store(self) -> None:
        """Delete the persisted MOSMIX result (entry removal)."""
        try:
            await self._mosmix_store.async_remove()
        except Exception as exc:  # cleanup is best-effort
            _LOGGER.debug("MOSMIX store removal failed: %s", exc)

    @property
    def _session(self) -> aiohttp.ClientSession:
        """Return the shared aiohttp client session."""
        return aiohttp_client.async_get_clientsession(self.hass)

    @property
    def health_state(self) -> bool:
        return self._health_state

    async def _generate_radar_timestamps(self) -> dict[str, list[str]]:
        now = datetime.now(UTC)
        now_radar = now.replace(minute=(now.minute // 5) * 5, second=0, microsecond=0)
        radar: list[str] = []
        for i in range(PAST_FRAMES, 0, -1):
            radar.append(
                (now_radar - timedelta(minutes=FRAME_INTERVAL_MIN * i)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
            )
        for i in range(NOWCAST_FRAMES):
            radar.append(
                (now_radar + timedelta(minutes=FRAME_INTERVAL_MIN * i)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
            )
        return {"past": radar[:PAST_FRAMES], "nowcast": radar[PAST_FRAMES:]}

    def _wms_url(self, layer: str, style: str, timestamp: str) -> str:
        from urllib.parse import quote
        ts = quote(timestamp, safe="")
        return (
            f"https://maps.dwd.de/geoserver/dwd/ows?service=WMS&version={DWD_WMS_VERSION}"
            f"&request=GetMap&layers={layer}&styles={style}"
            f"&bbox={RADAR_BBOX_MERCATOR}&width={RADAR_IMG_WIDTH}&height={RADAR_IMG_HEIGHT}"
            f"&format=image/png&srs=EPSG:3857&time={ts}&transparent=true"
        )

    def _frame_path(self, layer: str, timestamp: str) -> Path:
        return self._cache_dir / layer / safe_frame_filename(timestamp)

    def _frame_url(self, layer: str, timestamp: str) -> str:
        return f"{self._url_prefix}/{layer}/{safe_frame_filename(timestamp)}"

    async def _download_frame(
        self, layer: str, style: str, timestamp: str, sem: asyncio.Semaphore
    ) -> tuple[str, str, bool, str | None]:
        path = self._frame_path(layer, timestamp)
        if path.is_file():
            return (layer, timestamp, True, None)
        url = self._wms_url(layer, style, timestamp)
        try:
            async with sem:
                async with asyncio.timeout(30):
                    async with self._session.get(url) as resp:
                        if resp.status != 200:
                            return (layer, timestamp, False, f"HTTP {resp.status}")
                        data = await resp.read()
            if len(data) < 8 or data[:8] != b"\x89PNG\r\n\x1a\n":
                snippet = data[:200].decode("utf-8", errors="replace")
                return (layer, timestamp, False, f"non-PNG: {snippet[:120]}")
            await asyncio.to_thread(self._write_frame, path, data)
            return (layer, timestamp, True, None)
        except TimeoutError:
            return (layer, timestamp, False, "timeout after 30s")
        except Exception as exc:
            return (layer, timestamp, False, f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _write_frame(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        RadarDataCoordinator._neutralize_png_inplace(path)

    @staticmethod
    def _neutralize_png_inplace(path: Path) -> None:
        """Flip R==G==B pixels (DWD "no data" grey / "no rain" white) to alpha=0.

        Numpy vectorized: ~50 MB / 0.05 s per 1200x900 frame (the previous
        getdata() loop was ~220 MB / 5 s — a major memory spike with 4
        concurrent frame jobs).
        """
        try:
            from PIL import Image
        except ImportError:
            return
        try:
            img = Image.open(path)
            if img.mode != "RGBA":
                img = img.convert("RGBA")
            NEUTRAL_TOL = 4
            try:
                import numpy as np

                arr = np.array(img)  # writable RGBA copy (~4.3 MB)
                r = arr[..., 0].astype(np.int16)
                g = arr[..., 1].astype(np.int16)
                b = arr[..., 2].astype(np.int16)
                neutral = (
                    (np.abs(r - g) <= NEUTRAL_TOL)
                    & (np.abs(g - b) <= NEUTRAL_TOL)
                    & (np.abs(r - b) <= NEUTRAL_TOL)
                )
                arr[..., 3] = np.where(neutral, 0, 255)
                Image.fromarray(arr, "RGBA").save(path, "PNG", optimize=True)
            except ImportError:
                # numpy unavailable — fall back to the per-pixel loop.
                data_list = list(img.getdata())
                new_data = []
                for r, g, b, _a in data_list:
                    if (
                        abs(r - g) <= NEUTRAL_TOL
                        and abs(g - b) <= NEUTRAL_TOL
                        and abs(r - b) <= NEUTRAL_TOL
                    ):
                        new_data.append((r, g, b, 0))
                    else:
                        new_data.append((r, g, b, 255))
                img.putdata(new_data)
                img.save(path, "PNG", optimize=True)
        except Exception as exc:
            _LOGGER.debug("PIL neutralize failed for %s: %s", path, exc)

    async def _prefetch_frames(self, frames: dict[str, list[str]]) -> dict[str, list[dict]]:
        sem = asyncio.Semaphore(4)
        tasks = []
        for ts in frames.get("past", []):
            tasks.append(
                self._download_frame(DWD_WMS_RADAR_LAYER, DWD_WMS_RADAR_STYLE, ts, sem)
            )
        for ts in frames.get("nowcast", []):
            tasks.append(
                self._download_frame(DWD_WMS_RADAR_LAYER, DWD_WMS_RADAR_STYLE, ts, sem)
            )
        results = await asyncio.gather(*tasks, return_exceptions=True)

        failure_counts: dict[str, int] = {}
        first_error: str | None = None
        for r in results:
            if isinstance(r, BaseException):
                if first_error is None:
                    first_error = f"{type(r).__name__}: {r}"
                failure_counts["exception"] = failure_counts.get("exception", 0) + 1
                continue
            _, _, ok, err = r
            if not ok and err:
                failure_counts[err] = failure_counts.get(err, 0) + 1
                if first_error is None:
                    first_error = err

        result: dict[str, list[dict]] = {}
        for kind in ("past", "nowcast"):
            entries = []
            for ts in frames.get(kind, []):
                path = self._frame_path(DWD_WMS_RADAR_LAYER, ts)
                if path.is_file():
                    entries.append(
                        {"ts": ts, "url": self._frame_url(DWD_WMS_RADAR_LAYER, ts)}
                    )
            result[kind] = entries

        total_requested = sum(len(frames.get(k, [])) for k in ("past", "nowcast"))
        total_ok = sum(len(result.get(k, [])) for k in ("past", "nowcast"))
        if total_requested > 0 and total_ok == 0:
            self._last_frame_error = first_error or "all frame fetches failed"
            _LOGGER.warning(
                "Rainradar: 0/%d frames fetched. First error: %s",
                total_requested, first_error,
            )
        elif total_ok < total_requested:
            self._last_frame_error = (
                f"{total_requested - total_ok}/{total_requested} frames failed; first: {first_error}"
            )
        else:
            self._last_frame_error = None

        return result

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
                        file_dt = datetime.strptime(f.stem, fmt).replace(tzinfo=UTC)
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

    async def _reprocess_cache_once(self) -> None:
        if self._cache_reprocessed or not self._pil_available:
            self._cache_reprocessed = True
            return
        self._cache_reprocessed = True
        await asyncio.to_thread(self._reprocess_cache_sync)

    def _reprocess_cache_sync(self) -> None:
        if not self._cache_dir.exists():
            return
        count = 0
        try:
            for layer_dir in self._cache_dir.iterdir():
                if not layer_dir.is_dir():
                    continue
                for f in layer_dir.iterdir():
                    if f.is_file() and f.name.endswith(".png"):
                        RadarDataCoordinator._neutralize_png_inplace(f)
                        count += 1
        except OSError:
            return
        if count:
            _LOGGER.info("Rainradar: reprocessed %d cached frames", count)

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

    def _weather_hourly_by_location(self) -> dict[str, list[dict]]:
        """Return the fast coordinator's hourly forecast series per location.

        The weather coordinator already fetches Open-Meteo hourly data for
        every location; re-fetching the same payload here (and again for UV)
        tripled the request volume for no extra information.
        """
        runtime = getattr(self.entry, "runtime_data", None)
        weather_coord = getattr(runtime, "weather_coordinator", None) if runtime else None
        if weather_coord is None or not getattr(weather_coord, "data", None):
            return {}
        out: dict[str, list[dict]] = {}
        for loc_key, loc_data in (weather_coord.data.get("locations") or {}).items():
            hourly = loc_data.get("forecast_hourly") or []
            if hourly:
                out[loc_key] = hourly
        return out

    async def _async_update_data(self) -> dict[str, Any]:
        old_data = self.data or {}
        try:
            await self._reprocess_cache_once()

            location_specs = resolve_location_specs(self.hass, self.entry)
            if not self._mosmix_hydrated:
                await self._hydrate_mosmix()

            enable_forecast = self.entry.options.get(CONF_ENABLE_FORECAST, True)
            enable_warnings = self.entry.options.get(CONF_ENABLE_WARNINGS, True)
            enable_air_quality = self.entry.options.get(
                CONF_ENABLE_AIR_QUALITY, True
            )

            prev_locations = old_data.get("locations") or {}
            now_ts = datetime.now(UTC).timestamp()

            frame_ts = await self._generate_radar_timestamps()
            frame_task = asyncio.create_task(self._prefetch_frames(frame_ts))

            async def _try_mosmix():
                if not enable_forecast or not location_specs:
                    return None

                # Collect candidate MOSMIX stations for all locations, then
                # fetch them in ONE batched streaming request per hour.
                wanted_by_location: dict[str, list[str]] = {}
                mosmix_ids = get_mosmix_station_ids()
                if not mosmix_ids:
                    # Cache cold: warm it with the nearest station of each
                    # location, then re-filter against the parsed index.
                    if not self._stations:
                        return None
                    warm = {
                        nearest[0][0].station_id
                        for loc in location_specs
                        if (
                            nearest := find_nearest_stations(
                                loc.latitude, loc.longitude, self._stations, n=1
                            )
                        )
                    }
                    if warm:
                        await fetch_mosmix_forecasts(self._session, warm)
                    mosmix_ids = get_mosmix_station_ids()

                if mosmix_ids:
                    for loc in location_specs:
                        candidates = [
                            s.station_id
                            for s, _d in find_nearest_stations(
                                loc.latitude, loc.longitude, self._stations, n=20
                            )
                            if s.station_id in mosmix_ids
                        ][:3]
                        if candidates:
                            wanted_by_location[loc.loc_key] = candidates

                all_ids = {sid for ids in wanted_by_location.values() for sid in ids}
                if not all_ids:
                    return None
                forecasts = await fetch_mosmix_forecasts(self._session, all_ids)

                mosmix_result: dict[str, list[dict]] = {}
                for loc_key, ids in wanted_by_location.items():
                    for sid in ids:
                        forecast = forecasts.get(sid)
                        if forecast:
                            mosmix_result[loc_key] = [
                                fc for fc in forecast if fc.get("ts", 0) >= now_ts
                            ]
                            break
                if mosmix_result:
                    self._cached_mosmix = mosmix_result
                    self._mark_fetched("mosmix")
                    await self._persist_mosmix(mosmix_result)
                return mosmix_result or None

            warnings_due = enable_warnings and self._fetch_due(
                "warnings", WARNINGS_SCAN_INTERVAL
            )
            air_quality_due = enable_air_quality and self._fetch_due(
                "air_quality", AIR_QUALITY_SCAN_INTERVAL
            )
            mosmix_due = enable_forecast and self._fetch_due(
                "mosmix", FORECAST_SCAN_INTERVAL
            )

            async def _try_warnings():
                if not warnings_due:
                    return None
                try:
                    warnings = await fetch_dwd_warnings(self._session)
                except Exception as exc:
                    _LOGGER.debug("DWD warnings fetch failed: %s", exc)
                    return None
                self._mark_fetched("warnings")
                return warnings

            async def _fetch_aq(loc):
                try:
                    return loc.loc_key, await fetch_openmeteo_air_quality(
                        self._session, loc.latitude, loc.longitude
                    )
                except Exception as exc:
                    _LOGGER.debug("Air quality fetch failed for %s: %s", loc.name, exc)
                    return loc.loc_key, None

            async def _try_air_quality():
                if not air_quality_due or not location_specs:
                    return {}
                results = await asyncio.gather(
                    *(_fetch_aq(loc) for loc in location_specs)
                )
                fresh = {key: value for key, value in results if value}
                if fresh:
                    self._mark_fetched("air_quality")
                return fresh

            mosmix_task = (
                asyncio.create_task(_try_mosmix()) if mosmix_due else None
            )

            await self._evict_old_frames()
            frame_urls = await frame_task
            warnings_res, aq_by_location = await asyncio.gather(
                _try_warnings(), _try_air_quality()
            )
            if mosmix_task is not None:
                mosmix_by_location = await mosmix_task
                if not mosmix_by_location:
                    # Fetch failed — keep the persisted/last-good forecast.
                    mosmix_by_location = self._cached_mosmix
            else:
                # Not due: reuse the persisted or previous result unchanged.
                mosmix_by_location = self._cached_mosmix or old_data.get(
                    "mosmix_by_location"
                )

            result: dict[str, Any] = {
                "radar_frames": frame_urls,
                "frame_error": self._last_frame_error,
            }
            if mosmix_by_location:
                result["mosmix_by_location"] = mosmix_by_location

            weather_hourly = self._weather_hourly_by_location() if enable_forecast else {}

            # One PNG decode per nowcast frame, sampled at every location.
            nowcast_frames = (frame_urls or {}).get("nowcast") or []
            sampled: dict[str, list[tuple[str, tuple[int, int, int, int] | None]]] = {}
            if self._pil_available and nowcast_frames and location_specs:
                points = {
                    loc.loc_key: latlon_to_radar_pixel(loc.latitude, loc.longitude)
                    for loc in location_specs
                }
                frame_paths = [
                    (
                        frame.get("ts", ""),
                        self._frame_path(DWD_WMS_RADAR_LAYER, frame.get("ts", "")),
                    )
                    for frame in nowcast_frames
                ]
                sampled = await asyncio.to_thread(_sample_frames, frame_paths, points)

            radar_locations: dict[str, dict] = {}
            for loc in location_specs:
                loc_data: dict[str, Any] = {}
                prev = prev_locations.get(loc.loc_key, {})

                # Air quality — per location, fresh value or previous cycle.
                if enable_air_quality:
                    fresh_aq = aq_by_location.get(loc.loc_key) or {}
                    for aq_key in AIR_QUALITY_FIELDS:
                        value = fresh_aq.get(aq_key)
                        if value is None:
                            value = prev.get(aq_key)
                        if value is not None:
                            loc_data[aq_key] = value

                # Warnings by point-in-polygon, reused when not due.
                if not enable_warnings:
                    loc_data["warning_level"] = 0
                    loc_data["warning_count"] = 0
                elif isinstance(warnings_res, list):
                    matching = resolve_warnings_for_coordinates(
                        warnings_res, loc.latitude, loc.longitude
                    )
                    loc_data["warning_level"] = warning_level_from_warnings(matching)
                    headline = warning_headline_from_warnings(matching)
                    if headline:
                        loc_data["warning_headline"] = headline
                    loc_data["warning_count"] = len(matching)
                else:
                    for key in ("warning_level", "warning_headline", "warning_count"):
                        if prev.get(key) is not None:
                            loc_data[key] = prev[key]

                # Rain slots + rain_2h_total from the shared frame samples.
                pixels = sampled.get(loc.loc_key)
                if pixels is not None:
                    slots, total = _slots_from_pixels(pixels)
                    loc_data["rain_slots"] = slots
                    loc_data["rain_2h_total"] = total
                else:
                    loc_data["rain_slots"] = prev.get("rain_slots", [])
                    loc_data["rain_2h_total"] = prev.get("rain_2h_total", 0)

                # 4 h temperature forecast from the fast coordinator's hourly
                # data — no second Open-Meteo request, all locations covered.
                if enable_forecast and loc.loc_key in weather_hourly:
                    temps = [
                        {"ts": hour["ts"], "temperature": hour["temperature"]}
                        for hour in weather_hourly[loc.loc_key]
                        if hour.get("ts") is not None
                        and hour.get("temperature") is not None
                    ]
                    forecast = self._interpolate_hourly_to_4h(temps, now_ts)
                    if forecast:
                        loc_data[ATTR_TEMPERATURE_FORECAST] = forecast
                elif prev.get(ATTR_TEMPERATURE_FORECAST):
                    loc_data[ATTR_TEMPERATURE_FORECAST] = prev[
                        ATTR_TEMPERATURE_FORECAST
                    ]

                loc_data.setdefault("warning_level", 0)
                loc_data.setdefault("warning_count", 0)
                radar_locations[loc.loc_key] = loc_data

            result["locations"] = radar_locations
            result["last_update"] = datetime.now(UTC).isoformat()
            return result
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._health_state = False
            now_ts = datetime.now(UTC).timestamp()
            if now_ts - self._last_warning_ts > 900:
                _LOGGER.warning("Radar data update failed: %s", exc)
                self._last_warning_ts = now_ts
            if old_data is not None:
                return old_data
            raise UpdateFailed(f"Radar data update failed: {exc}") from exc
        else:
            self._health_state = True

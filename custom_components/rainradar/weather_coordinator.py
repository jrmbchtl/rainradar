from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
import io
import logging
import time
from typing import Any
import zipfile

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CDC_10MIN_FILENAMES,
    CDC_10MIN_PRODUCTS,
    CDC_DAILY_PRODUCTS,
    CDC_HOURLY_PRODUCTS,
    CONF_ENABLE_UV,
    CONF_SCAN_INTERVAL,
    DAILY_OBS_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    DWD_CDC_10MIN,
    DWD_CDC_DAILY,
    DWD_CDC_HOURLY,
    HOURLY_OBS_SCAN_INTERVAL,
    UV_SCAN_INTERVAL,
    WW_CODE_TO_TEXT,
    apparent_temperature,
    resolve_condition,
    resolve_location_specs,
)
from .openmeteo import fetch_openmeteo_uv, fetch_openmeteo_weather
from .station_mapping import DWDStation, fetch_stations, find_nearest_stations

_LOGGER = logging.getLogger(__name__)


class WeatherDataCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fast coordinator for current weather sensor data.

    Fetches DWD 10-min + hourly + daily observations and Open-Meteo
    current weather. Returns sensor values immediately without waiting
    for radar frames or forecasts.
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
            name=f"{DOMAIN}_weather",
            update_interval=timedelta(seconds=scan_interval),
        )
        self._stations = stations
        self._stations_fetched = bool(stations)
        self._stations_lock = asyncio.Lock()
        self._uv_max_date: dict[str, date] = {}
        # CAMS UV comes from Open-Meteo's air-quality endpoint, which updates
        # a few times per day; no need to re-request it on every 10-min tick.
        self._uv_cache: dict[str, tuple[float, dict]] = {}
        self._health_state = True
        self._last_warning_ts: float = 0
        # HTTP body cache for the CDC zips. 10-min "now" files change every
        # cycle and are never cached; hourly files change hourly and daily
        # files once a day, so re-downloading + re-decoding them on every
        # 10-minute radar tick wasted bandwidth and CPU.
        self._text_cache: dict[str, dict[str, Any]] = {}

    @property
    def health_state(self) -> bool:
        return self._health_state

    @property
    def _session(self) -> aiohttp.ClientSession:
        return aiohttp_client.async_get_clientsession(self.hass)

    async def _ensure_stations(self) -> list[DWDStation]:
        """Fetch the DWD station catalog once; shared with the radar coordinator."""
        if self._stations_fetched:
            return self._stations
        async with self._stations_lock:
            if not self._stations_fetched:
                fetched = await fetch_stations(self._session)
                self._stations.clear()
                self._stations.extend(fetched)
                self._stations_fetched = True
        return self._stations

    async def _fetch_uv(self, loc) -> tuple[str, dict | None]:
        """Return this location's CAMS UV payload, cached for an hour.

        On failure the previous payload is reused so a transient Open-Meteo
        hiccup does not blank the UV sensors.
        """
        now = time.time()
        cached = self._uv_cache.get(loc.loc_key)
        if cached is not None and (now - cached[0]) < UV_SCAN_INTERVAL:
            return loc.loc_key, cached[1]
        try:
            data = await fetch_openmeteo_uv(self._session, loc.latitude, loc.longitude)
        except Exception:
            data = None
        if data:
            self._uv_cache[loc.loc_key] = (now, data)
            return loc.loc_key, data
        return loc.loc_key, cached[1] if cached is not None else None

    async def _get_zip_text(self, base_url: str, path: str, filename: str) -> str | None:
        url = f"{base_url}/{path}/{filename}"
        if filename.startswith("stundenwerte_"):
            ttl = HOURLY_OBS_SCAN_INTERVAL
        elif filename.startswith("tageswerte_"):
            ttl = DAILY_OBS_SCAN_INTERVAL
        else:
            ttl = 0  # 10-min "now" products must always be fresh

        cached = self._text_cache.get(url)
        if ttl and cached is not None and (time.time() - cached["ts"]) < ttl:
            return cached["text"]

        # Hourly and daily CDC files are replaced in place, so a conditional
        # GET against the cached validator avoids re-downloading an unchanged
        # 100-300 KB zip every cycle (304 is body-less).
        headers: dict[str, str] = {}
        if ttl and cached is not None:
            if cached.get("etag"):
                headers["If-None-Match"] = cached["etag"]
            if cached.get("last_modified"):
                headers["If-Modified-Since"] = cached["last_modified"]

        try:
            async with asyncio.timeout(15):
                async with self._session.get(url, headers=headers or None) as resp:
                    if resp.status == 304 and cached is not None:
                        cached["ts"] = time.time()
                        return cached["text"]
                    if resp.status != 200:
                        _LOGGER.debug(
                            "CDC product %s returned HTTP %s", filename, resp.status
                        )
                        return None
                    raw = await resp.read()
                    etag = resp.headers.get("ETag")
                    last_modified = resp.headers.get("Last-Modified")
            text: str | None = None
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                for name in zf.namelist():
                    if name.startswith("produkt_"):
                        raw_text = zf.read(name)
                        for enc in ("utf-8", "latin-1"):
                            try:
                                text = raw_text.decode(enc)
                                break
                            except (UnicodeDecodeError, UnicodeEncodeError):
                                continue
                        else:
                            text = raw_text.decode("utf-8", errors="replace")
                        break
        except (TimeoutError, aiohttp.ClientError, zipfile.BadZipFile, OSError) as exc:
            _LOGGER.debug("CDC product %s fetch failed: %s", filename, exc)
            return None

        if ttl:
            self._prune_text_cache()
            self._text_cache[url] = {
                "ts": time.time(),
                "text": text,
                "etag": etag,
                "last_modified": last_modified,
            }
        return text

    def _prune_text_cache(self) -> None:
        """Drop expired cache entries so the dict cannot grow without bound."""
        if len(self._text_cache) < 256:
            return
        now = time.time()
        longest = max(HOURLY_OBS_SCAN_INTERVAL, DAILY_OBS_SCAN_INTERVAL)
        self._text_cache = {
            url: entry
            for url, entry in self._text_cache.items()
            if (now - entry["ts"]) < longest
        }

    async def _fetch_product(
        self, station_id: str, product: str, source: str = "auto"
    ) -> tuple[list[str], list[str], str | None]:
        if source in ("auto", "10min") and product in CDC_10MIN_PRODUCTS:
            path_10, cols_10, keys_10 = CDC_10MIN_PRODUCTS[product]
            filename = CDC_10MIN_FILENAMES[product].format(station_id=station_id)
            text = await self._get_zip_text(DWD_CDC_10MIN, path_10, filename)
            if text is not None:
                return cols_10, keys_10, text
        if source in ("auto", "hourly") and product in CDC_HOURLY_PRODUCTS:
            path_h, cols_h, keys_h = CDC_HOURLY_PRODUCTS[product]
            filename = f"stundenwerte_{product}_{station_id}_akt.zip"
            text = await self._get_zip_text(DWD_CDC_HOURLY, path_h, filename)
            if text is not None:
                return cols_h, keys_h, text
        return [], [], None

    @staticmethod
    def _parse_last_row(
        text: str,
        cols: list[str],
        keys: list[str],
        transforms: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Parse the newest row of a CDC ``;``-separated product file.

        Pairs each requested column with its key *before* resolving header
        indexes, so a missing column can no longer shift every later key onto
        the wrong value (the old zip(idxs, keys) logic did exactly that).
        Negative sentinels (``-999``) are skipped.
        """
        lines = text.strip().split("\n")
        if len(lines) < 2:
            return {}
        header_cols = [c.strip() for c in lines[0].split(";")]
        last = lines[-1].split(";")
        result: dict[str, Any] = {}
        for col, key in zip(cols, keys, strict=False):
            if col not in header_cols:
                continue
            idx = header_cols.index(col)
            if idx >= len(last):
                continue
            value = last[idx].strip()
            if not value or value in ("-999", "999.0", "-999.0"):
                continue
            try:
                raw = float(value)
            except (ValueError, TypeError):
                continue
            if transforms and col in transforms:
                if raw < 0:
                    continue
                raw = raw * transforms[col]
            result[key] = round(raw, 1)
        return result

    async def _fetch_obs(self, station_id: str) -> dict[str, Any]:
        result: dict = {}
        for product in ("TU", "FF", "RR", "SO"):
            cols, keys, text = await self._fetch_product(station_id, product)
            if text is None:
                continue
            result.update(self._parse_last_row(text, cols, keys))

        # DD, CO, VV are hourly-only products (no 10-min equivalent).
        for product in ("DD", "CO", "VV"):
            if product not in CDC_HOURLY_PRODUCTS:
                continue
            path_h, cols_h, keys_h = CDC_HOURLY_PRODUCTS[product]
            filename = f"stundenwerte_{product}_{station_id}_akt.zip"
            text = await self._get_zip_text(DWD_CDC_HOURLY, path_h, filename)
            if text is None:
                continue
            # V_V is 0.1 km; N is oktas (0-8) → percent. Only present columns
            # are multiplied, and a negative value is a sentinel, not data.
            parsed = self._parse_last_row(
                text, cols_h, keys_h, {"V_V": 0.1, "N": 12.5}
            )
            for key, value in parsed.items():
                result.setdefault(key, value)

        if "wind_speed" in result:
            result["wind_speed"] = round(result["wind_speed"] * 3.6, 1)
        return result

    async def _fetch_daily_data(self, station_id: str) -> dict[str, Any]:
        result: dict = {}
        for product, (path, cols, keys) in CDC_DAILY_PRODUCTS.items():
            filename = f"tageswerte_{product}_{station_id}_akt.zip"
            text = await self._get_zip_text(DWD_CDC_DAILY, path, filename)
            if text is None:
                continue
            # NM is oktas (0-8) → percent.
            result.update(
                self._parse_last_row(text, cols, keys, {"NM": 12.5})
            )
        return result

    async def _async_update_data(self) -> dict[str, Any]:
        old_data = self.data
        try:
            if not self._stations_fetched:
                await self._ensure_stations()

            location_specs = resolve_location_specs(self.hass, self.entry)

            BACKUP_DEPTH = 3

            result_locations: dict[str, dict] = {}
            all_station_ids: set[str] = set()
            location_top_stations: dict[str, list[str]] = {}

            for loc in location_specs:
                top_stations = find_nearest_stations(loc.latitude, loc.longitude, self._stations, n=BACKUP_DEPTH)
                if not top_stations:
                    _LOGGER.warning("No station found for %s", loc.name)
                    continue
                top_ids = [s[0].station_id for s in top_stations]
                location_top_stations[loc.loc_key] = top_ids
                all_station_ids.update(top_ids)
                result_locations[loc.loc_key] = {
                    "location_name": loc.name,
                    "source_entity": loc.source_entity,
                    "station_id": top_ids[0],
                    "station_name": top_stations[0][0].name,
                    "station_distance_km": top_stations[0][1],
                    "latitude": loc.latitude,
                    "longitude": loc.longitude,
                }

            obs_tasks = {
                sid: asyncio.create_task(self._fetch_obs(sid))
                for sid in all_station_ids
            }
            daily_tasks = {
                sid: asyncio.create_task(self._fetch_daily_data(sid))
                for sid in all_station_ids
            }
            obs_results: dict[str, dict] = {}
            daily_results: dict[str, dict] = {}
            for sid, task in obs_tasks.items():
                obs_results[sid] = await task
            for sid, task in daily_tasks.items():
                daily_results[sid] = await task

            # Open-Meteo current for each location (parallel)
            om_results: dict[str, dict | None] = {}
            async def _fetch_om(loc_key: str, lat: float, lon: float) -> tuple[str, dict | None]:
                try:
                    return loc_key, await fetch_openmeteo_weather(self._session, lat, lon)
                except Exception:
                    return loc_key, None
            om_tasks = [
                asyncio.create_task(_fetch_om(loc.loc_key, loc.latitude, loc.longitude))
                for loc in location_specs
            ]
            for task in asyncio.as_completed(om_tasks):
                loc_key, result = await task
                om_results[loc_key] = result

            # CAMS UV from the air-quality endpoint (hourly cadence).
            uv_results: dict[str, dict | None] = {}
            if self.entry.options.get(CONF_ENABLE_UV, True):
                uv_tasks = [
                    asyncio.create_task(self._fetch_uv(loc)) for loc in location_specs
                ]
                for task in asyncio.as_completed(uv_tasks):
                    loc_key, result = await task
                    uv_results[loc_key] = result

            for loc_key in result_locations:
                loc = result_locations[loc_key]
                top_ids = location_top_stations.get(loc_key, [])

                for backup_sid in top_ids:
                    if backup_sid in obs_results:
                        for k, v in obs_results[backup_sid].items():
                            if k not in loc or loc[k] is None:
                                loc[k] = v
                for backup_sid in top_ids:
                    if backup_sid in daily_results:
                        for k, v in daily_results[backup_sid].items():
                            if k not in loc or loc[k] is None:
                                loc[k] = v
                # Merge Open-Meteo (fills any remaining gaps)
                om_data = om_results.get(loc_key)
                if om_data:
                    for k, v in om_data.items():
                        if k == "hourly":
                            if v:
                                loc["forecast_hourly"] = v
                            continue
                        if k == "forecast_daily":
                            if v:
                                loc["forecast_daily"] = v
                            continue
                        if k not in loc or loc[k] is None:
                            loc[k] = v
                    # OM pressure is sea-level — always override DWD station-level
                    if "pressure" in om_data:
                        loc["pressure"] = om_data["pressure"]

                # CAMS UV (same data as the former ADS download) overrides the
                # GFS-based UV in the forecast payload when available.
                uv_data = uv_results.get(loc_key)
                if uv_data:
                    for key in (
                        "uv_index",
                        "uv_index_clear_sky",
                        "uv_index_max",
                        "uv_index_clear_sky_max",
                    ):
                        if uv_data.get(key) is not None:
                            loc[key] = uv_data[key]
                    if uv_data.get("uv_hourly"):
                        loc["uv_hourly"] = uv_data["uv_hourly"]

                # Compute condition via priority chain
                if "weather_code" in loc and loc["weather_code"] is not None:
                    dwd_ww = int(loc["weather_code"])
                else:
                    dwd_ww = None
                mosmix_ww = None
                om_wmo = loc.get("weather_code_om")
                if om_wmo is not None:
                    om_wmo = int(om_wmo)
                cloud_cover = loc.get("cloud_cover")
                precip = loc.get("precipitation")
                temp = loc.get("temperature")

                loc["condition"] = resolve_condition(
                    dwd_ww=dwd_ww,
                    mosmix_ww=mosmix_ww,
                    openmeteo_wmo=om_wmo,
                    cloud_cover=cloud_cover,
                    precipitation=precip,
                    temperature=temp,
                )
                if loc.get("weather_code") is None and om_wmo is not None:
                    loc["weather_code"] = om_wmo
                wc = loc.get("weather_code")
                loc["weather_code_text"] = WW_CODE_TO_TEXT.get(int(wc)) if wc is not None else None

                # UV max fallback from the forecast endpoint (GFS). The
                # air-quality series above already supplied today's CAMS max,
                # so only fill the gap when that request failed.
                if (
                    om_data
                    and "uv_index_max" in om_data
                    and loc.get("uv_index_max") is None
                ):
                    today = datetime.now(UTC).date()
                    if self._uv_max_date.get(loc_key) != today:
                        loc["uv_index_max"] = om_data["uv_index_max"]
                        self._uv_max_date[loc_key] = today

                # rain_24h / snow_24h from Open-Meteo daily forecast (today's sum)
                if om_data and "forecast_daily" in om_data and om_data["forecast_daily"]:
                    today_fc = om_data["forecast_daily"][0]
                    if "precipitation" in today_fc and today_fc["precipitation"] is not None:
                        loc["rain_24h"] = today_fc["precipitation"]
                    if "snowfall_sum" in today_fc and today_fc["snowfall_sum"] is not None:
                        loc["snow_24h"] = today_fc["snowfall_sum"]

                # Apparent temperature (only compute Steadman if OM didn't provide)
                if ("apparent_temperature" not in loc or loc["apparent_temperature"] is None) and "temperature" in loc:
                    t = loc["temperature"]
                    h = loc.get("humidity")
                    w = loc.get("wind_speed")
                    if h is not None and w is not None:
                        loc["apparent_temperature"] = apparent_temperature(t, h, w)
                    elif h is not None:
                        loc["apparent_temperature"] = apparent_temperature(t, h, 0)
                    else:
                        loc["apparent_temperature"] = t

                # Solar radiation from Open-Meteo hourly (take current hour)
                if (
                    ("solar_radiation" not in loc or loc["solar_radiation"] is None)
                    and om_data
                    and "hourly" in om_data
                ):
                    now_hour = datetime.now(UTC).strftime("%Y-%m-%dT%H:00")
                    for h_entry in om_data["hourly"]:
                        h_ts = h_entry.get("ts")
                        if h_ts:
                            h_iso = datetime.fromtimestamp(h_ts, tz=UTC).strftime("%Y-%m-%dT%H:00")
                            if h_iso == now_hour and "solar_radiation" in h_entry:
                                loc["solar_radiation"] = h_entry["solar_radiation"]
                                break

                # Fresh snow (snow_rate) + snow depth from Open-Meteo hourly
                if ("fresh_snow" not in loc or loc["fresh_snow"] is None) and om_data and "hourly" in om_data:
                    for h_entry in om_data["hourly"]:
                        val = h_entry.get("snow_rate")
                        if val is not None and val > 0:
                            loc["fresh_snow"] = val
                            break
                if ("snow_depth" not in loc or loc["snow_depth"] is None) and om_data and "hourly" in om_data:
                    for h_entry in om_data["hourly"]:
                        val = h_entry.get("snow_depth")
                        if val is not None:
                            loc["snow_depth"] = val
                            break

                # precip_probability from OM hourly (take first hourly entry)
                if ("precip_probability" not in loc or loc["precip_probability"] is None) and om_data and "hourly" in om_data:
                    for h_entry in om_data["hourly"]:
                        val = h_entry.get("precip_probability")
                        if val is not None:
                            loc["precip_probability"] = val
                            break

                # Defaults for fields that are often None in the data
                if loc.get("fresh_snow") is None:
                    loc["fresh_snow"] = 0
                if loc.get("rain_24h") is None:
                    loc["rain_24h"] = 0
                if loc.get("snow_24h") is None:
                    loc["snow_24h"] = 0

            return {
                "locations": result_locations,
                "stations_count": len(self._stations),
                "last_update": datetime.now(UTC).isoformat(),
            }

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._health_state = False
            now_ts = datetime.now(UTC).timestamp()
            if now_ts - self._last_warning_ts > 900:
                _LOGGER.warning("Weather data update failed: %s", exc)
                self._last_warning_ts = now_ts
            if old_data is not None:
                return old_data
            raise UpdateFailed(f"Weather data update failed: {exc}") from exc
        else:
            self._health_state = True

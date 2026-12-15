from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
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
from homeassistant.util import dt as dt_util

from .const import (
    CDC_10MIN_PRODUCTS,
    CDC_DAILY_PRODUCTS,
    CDC_HOURLY_PRODUCTS,
    CONF_ENABLE_FORECAST,
    CONF_ENABLE_UV,
    CONF_SCAN_INTERVAL,
    DAILY_OBS_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    DWD_CDC_10MIN,
    DWD_CDC_DAILY,
    DWD_CDC_HOURLY,
    DWD_ICON_SCAN_INTERVAL,
    HOURLY_OBS_SCAN_INTERVAL,
    OPEN_METEO_CODE_TEXT,
    UV_SCAN_INTERVAL,
    WW_CODE_TO_TEXT,
    CDCProduct,
    apparent_temperature,
    is_daytime_at,
    resolve_condition,
    resolve_location_specs,
)
from .openmeteo import (
    fetch_openmeteo_dwd_icon,
    fetch_openmeteo_uv,
    fetch_openmeteo_weather,
    uv_at_time,
)
from .station_mapping import DWDStation, fetch_stations, find_nearest_stations

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class _UVCacheEntry:
    position: tuple[float, float]
    attempted_at: float = 0
    updated_at: float | None = None
    payload: dict | None = None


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
        self._catalog_retry_at = 0.0
        # CAMS UV comes from Open-Meteo's air-quality endpoint, which updates
        # a few times per day; no need to re-request it on every 10-min tick.
        self._uv_cache: dict[str, _UVCacheEntry] = {}
        self._icon_cache: dict[str, _UVCacheEntry] = {}
        self._observation_cache: dict[str, dict[str, Any]] = {}

    @property
    def health_state(self) -> bool:
        return self.last_update_success and any(
            not loc.get("stale") for loc in (self.data or {}).get("locations", {}).values()
        )

    @property
    def _session(self) -> aiohttp.ClientSession:
        return aiohttp_client.async_get_clientsession(self.hass)

    async def _ensure_stations(self) -> list[DWDStation]:
        """Cache a nonempty CDC catalog; retry outages after a short backoff."""
        if self._stations_fetched:
            return self._stations
        async with self._stations_lock:
            if not self._stations_fetched and time.monotonic() >= self._catalog_retry_at:
                self._catalog_retry_at = time.monotonic() + 60
                fetched = await fetch_stations(self._session)
                if fetched:
                    self._stations[:] = fetched
                    self._stations_fetched = True
        return self._stations

    async def _fetch_uv(self, loc) -> tuple[str, dict | None]:
        """Return this location's CAMS UV payload, cached for an hour.

        On failure the previous payload is reused so a transient Open-Meteo
        hiccup does not blank the UV sensors.
        """
        now = time.time()
        cached = self._uv_cache.get(loc.loc_key)
        position = (loc.latitude, loc.longitude)
        if cached is None or cached.position != position:
            cached = self._uv_cache[loc.loc_key] = _UVCacheEntry(position)
        if now - cached.attempted_at >= UV_SCAN_INTERVAL:
            cached.attempted_at = now
            data = await fetch_openmeteo_uv(self._session, *position)
            if data:
                cached.updated_at = now
                cached.payload = data
                return loc.loc_key, data
        if cached.payload and (series := cached.payload.get("uv_hourly")):
            zone = await dt_util.async_get_time_zone(cached.payload.get("timezone", "Europe/Berlin")) or UTC
            recomputed = uv_at_time(series, zone)
            if "air_quality_current" in cached.payload:
                recomputed["air_quality_current"] = cached.payload["air_quality_current"]
            return loc.loc_key, recomputed
        return loc.loc_key, None

    async def _fetch_dwd_icon(self, loc) -> tuple[str, dict | None]:
        """Return 2 km DWD ICON-D2 15-min solar & convective metrics, cached 15 min."""
        now = time.time()
        cached = self._icon_cache.get(loc.loc_key)
        position = (loc.latitude, loc.longitude)
        if cached is None or cached.position != position:
            cached = self._icon_cache[loc.loc_key] = _UVCacheEntry(position)
        if now - cached.attempted_at >= DWD_ICON_SCAN_INTERVAL:
            cached.attempted_at = now
            data = await fetch_openmeteo_dwd_icon(self._session, *position)
            if data:
                cached.updated_at = now
                cached.payload = data
                return loc.loc_key, data
        if cached.payload and (series := cached.payload.get("icon_minutely_15")):
            nearest = min(series, key=lambda s: abs(s["ts"] - now))
            if abs(nearest["ts"] - now) <= 30 * 60:
                refreshed = {"icon_minutely_15": series}
                for key, val in nearest.items():
                    if key != "ts":
                        refreshed[key] = val
                return loc.loc_key, refreshed
        return loc.loc_key, None

    @staticmethod
    def _parse_observation(raw: bytes, product: CDCProduct) -> dict[str, float]:
        """Extract the header and newest nonempty row on a worker thread."""
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for name in archive.namelist():
                if not name.startswith("produkt_"):
                    continue
                with archive.open(name) as member:
                    header = [col.strip() for col in member.readline().decode("latin-1").split(";")]
                    last = b""
                    for line in member:
                        if line.strip():
                            last = line
                break
            else:
                return {}
        result = {}
        for col, value in zip(header, last.decode("latin-1").split(";"), strict=False):
            if col == "MESS_DATUM":
                stamp = value.strip()
                formats = {8: "%Y%m%d", 10: "%Y%m%d%H", 12: "%Y%m%d%H%M"}
                try:
                    result["observed_at"] = datetime.strptime(stamp, formats[len(stamp)]).replace(tzinfo=UTC).timestamp()
                except (KeyError, ValueError):
                    return {}
            if col not in product.fields:
                continue
            try:
                number = float(value)
            except ValueError:
                continue
            if number == -999 or (col in {"V_N", "NM"} and not 0 <= number <= 8):
                continue
            field, scale = product.fields[col]
            result[field] = round(number * scale, 1)
        return result if result.keys() - {"observed_at"} else {}

    async def _get_observation(
        self, base: str, product: CDCProduct, station_id: str, ttl: int = 0,
    ) -> dict[str, float]:
        url = f"{base}/{product.directory}/{product.filename.format(station_id)}"
        # Recheck the observation time even on a local cache hit or HTTP 304.
        oldest = time.time() - (2 * 86400 if ttl else 2 * 3600)

        def fresh(values: dict[str, float]) -> dict[str, float]:
            return values if values.get("observed_at", oldest) >= oldest else {}

        cached = self._observation_cache.get(url)
        if cached and time.monotonic() - cached["ts"] < ttl:
            return fresh(cached["values"])
        headers = cached["validators"] if cached else None
        try:
            async with asyncio.timeout(15), self._session.get(url, headers=headers) as resp:
                if resp.status == 304 and cached:
                    cached["ts"] = time.monotonic()
                    return fresh(cached["values"])
                if resp.status != 200:
                    return {}
                raw = await resp.read()
                validators = {
                    request: resp.headers[response]
                    for request, response in (("If-None-Match", "ETag"), ("If-Modified-Since", "Last-Modified"))
                    if response in resp.headers
                }
            values = await self.hass.async_add_executor_job(self._parse_observation, raw, product)
        except (TimeoutError, aiohttp.ClientError, zipfile.BadZipFile, OSError) as exc:
            _LOGGER.debug("CDC product %s unavailable: %s", url, exc)
            return {}
        if ttl:
            if len(self._observation_cache) >= 256 and url not in self._observation_cache:
                oldest_url = min(self._observation_cache, key=lambda key: self._observation_cache[key]["ts"])
                del self._observation_cache[oldest_url]
            self._observation_cache[url] = {"ts": time.monotonic(), "values": values, "validators": validators}
        return fresh(values)

    def _station_supports_cdc(self, station_id: str, prod_key: str) -> bool:
        """Return True if station publishes prod_key (or catalog lacks tags)."""
        for st in self._stations:
            if st.station_id == station_id:
                if any(p.startswith("cdc:") for p in st.products):
                    return f"cdc:{prod_key}" in st.products
                return True
        return True

    async def _fetch_obs(self, station_id: str) -> dict[str, float]:
        result = {}
        for base, products, ttl in (
            (DWD_CDC_10MIN, CDC_10MIN_PRODUCTS, 0),
            (DWD_CDC_HOURLY, CDC_HOURLY_PRODUCTS, HOURLY_OBS_SCAN_INTERVAL),
        ):
            for prod_key, product in products.items():
                if not self._station_supports_cdc(station_id, prod_key):
                    continue
                if all(field in result for field, _ in product.fields.values()):
                    continue
                values = await self._get_observation(base, product, station_id, ttl)
                for field, value in values.items():
                    if field == "observed_at":
                        result[field] = max(result.get(field, 0), value)
                    else:
                        result.setdefault(field, value)
        return result

    async def _fetch_daily_data(self, station_id: str) -> dict[str, float]:
        result = {}
        for prod_key, product in CDC_DAILY_PRODUCTS.items():
            if not self._station_supports_cdc(station_id, prod_key):
                continue
            result.update(
                await self._get_observation(
                    DWD_CDC_DAILY, product, station_id, DAILY_OBS_SCAN_INTERVAL
                )
            )
        return result

    async def _async_update_data(self) -> dict[str, Any]:
        old_data = self.data
        try:
            location_specs = resolve_location_specs(self.hass, self.entry)
            if location_specs and not self._stations_fetched:
                await self._ensure_stations()

            BACKUP_DEPTH = 3

            result_locations: dict[str, dict] = {}
            all_station_ids: set[str] = set()
            location_top_stations: dict[str, list[str]] = {}

            for loc in location_specs:
                top_stations = find_nearest_stations(loc.latitude, loc.longitude, self._stations, n=BACKUP_DEPTH)
                top_ids = [s[0].station_id for s in top_stations]
                location_top_stations[loc.loc_key] = top_ids
                all_station_ids.update(top_ids)
                result_locations[loc.loc_key] = {
                    "location_name": loc.name,
                    "source_entity": loc.source_entity,
                    "station_id": top_ids[0] if top_ids else None,
                    "station_name": top_stations[0][0].name if top_stations else None,
                    "station_distance_km": top_stations[0][1] if top_stations else None,
                    "latitude": loc.latitude,
                    "longitude": loc.longitude,
                }

            station_ids = list(all_station_ids)
            obs_tasks = [
                asyncio.create_task(self._fetch_obs(sid)) for sid in station_ids
            ]
            daily_tasks = [
                asyncio.create_task(self._fetch_daily_data(sid))
                for sid in station_ids
            ]
            # Gather both families together. Gathering independently means one
            # unexpected parser error can no longer leave sibling tasks
            # unawaited ("Task exception was never retrieved").
            obs_values, daily_values = await asyncio.gather(
                asyncio.gather(*obs_tasks, return_exceptions=True),
                asyncio.gather(*daily_tasks, return_exceptions=True),
            )
            obs_results: dict[str, dict] = {}
            daily_results: dict[str, dict] = {}
            for sid, result in zip(station_ids, obs_values, strict=True):
                if isinstance(result, BaseException):
                    _LOGGER.debug(
                        "CDC observation fetch failed for %s: %s", sid, result
                    )
                    obs_results[sid] = {}
                else:
                    obs_results[sid] = result
            for sid, result in zip(station_ids, daily_values, strict=True):
                if isinstance(result, BaseException):
                    _LOGGER.debug("CDC daily fetch failed for %s: %s", sid, result)
                    daily_results[sid] = {}
                else:
                    daily_results[sid] = result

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

            # CAMS UV (plus piggybacked AQ current) & DWD ICON-D2 15-min solar/convective.
            uv_results: dict[str, dict | None] = {}
            if self.entry.options.get(CONF_ENABLE_UV, True):
                uv_tasks = [
                    asyncio.create_task(self._fetch_uv(loc)) for loc in location_specs
                ]
                for task in asyncio.as_completed(uv_tasks):
                    loc_key, result = await task
                    uv_results[loc_key] = result

            icon_results: dict[str, dict | None] = {}
            if self.entry.options.get(CONF_ENABLE_FORECAST, True):
                icon_tasks = [
                    asyncio.create_task(self._fetch_dwd_icon(loc))
                    for loc in location_specs
                ]
                for task in asyncio.as_completed(icon_tasks):
                    loc_key, result = await task
                    icon_results[loc_key] = result

            observation_times: list[str] = []
            updated_at = datetime.now(UTC).isoformat()
            for loc_key in result_locations:
                loc = result_locations[loc_key]
                top_ids = location_top_stations.get(loc_key, [])

                source_updates = {}
                if observations := [obs_results[sid] for sid in top_ids if obs_results.get(sid)]:
                    newest = max((obs.get("observed_at", 0) for obs in observations), default=0)
                    source_updates["cdc"] = datetime.fromtimestamp(newest, UTC).isoformat() if newest else updated_at
                om_data = om_results.get(loc_key) or {}
                if om_data.keys() - {"forecast_daily", "hourly", "current_time", "timezone", "uv_index_max"}:
                    observed_at = om_data.get("current_time")
                    source_updates["open_meteo"] = datetime.fromtimestamp(observed_at, UTC).isoformat() if observed_at else updated_at
                if not source_updates:
                    previous = (old_data or {}).get("locations", {}).get(loc_key, {})
                    if (loc["latitude"], loc["longitude"]) == (previous.get("latitude"), previous.get("longitude")):
                        loc.update(previous)
                    loc["stale"] = True
                    continue
                observation_times.extend(source_updates.values())
                loc["source_updates"] = source_updates
                for backup_sid in top_ids:
                    if backup_sid in obs_results:
                        for k, v in obs_results[backup_sid].items():
                            if k != "observed_at" and loc.get(k) is None:
                                loc[k] = v
                for backup_sid in top_ids:
                    if backup_sid in daily_results:
                        for k, v in daily_results[backup_sid].items():
                            if k != "observed_at" and loc.get(k) is None:
                                loc[k] = v
                # Merge Open-Meteo (fills any remaining gaps)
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

                # Merge 2 km DWD ICON-D2 15-min solar irradiance & convective metrics.
                if icon_data := icon_results.get(loc_key):
                    if (cached_icon := self._icon_cache.get(loc_key)) and cached_icon.updated_at is not None:
                        source_updates["dwd_icon"] = datetime.fromtimestamp(
                            cached_icon.updated_at, UTC
                        ).isoformat()
                    for icon_key in (
                        "direct_normal_irradiance",
                        "diffuse_radiation",
                        "cape",
                        "lightning_potential",
                        "freezing_level_height",
                    ):
                        if icon_data.get(icon_key) is not None:
                            loc[icon_key] = icon_data[icon_key]
                    if loc.get("solar_radiation") is None and icon_data.get("solar_radiation") is not None:
                        loc["solar_radiation"] = icon_data["solar_radiation"]
                    if loc.get("precipitation") is None and icon_data.get("precipitation_icon") is not None:
                        loc["precipitation"] = icon_data["precipitation_icon"]
                    if loc.get("snow_rate") is None and icon_data.get("snow_rate_icon") is not None:
                        loc["snow_rate"] = icon_data["snow_rate_icon"]

                # CAMS UV (same data as the former ADS download) overrides the
                # GFS-based UV in the forecast payload when available, and shares
                # the air-quality current block with the radar coordinator.
                uv_data = uv_results.get(loc_key)
                if uv_data:
                    cached_uv = self._uv_cache.get(loc_key)
                    if cached_uv and cached_uv.updated_at is not None:
                        source_updates["uv"] = datetime.fromtimestamp(cached_uv.updated_at, UTC).isoformat()
                        if "air_quality_current" in uv_data:
                            loc["air_quality_current"] = uv_data["air_quality_current"]
                            loc["aq_fetched_at"] = cached_uv.updated_at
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

                # Compute condition via priority chain (day/night aware).
                if "weather_code" in loc and loc["weather_code"] is not None:
                    dwd_ww = int(loc["weather_code"])
                else:
                    dwd_ww = None
                om_wmo = loc.get("weather_code_om")
                if om_wmo is not None:
                    om_wmo = int(om_wmo)
                cloud_cover = loc.get("cloud_cover")
                precip = loc.get("precipitation")
                temp = loc.get("temperature")

                loc["condition"] = resolve_condition(
                    dwd_ww=dwd_ww,
                    mosmix_ww=None,
                    openmeteo_wmo=om_wmo,
                    cloud_cover=cloud_cover,
                    precipitation=precip,
                    temperature=temp,
                    is_daytime=is_daytime_at(loc["latitude"], loc["longitude"]),
                )
                if dwd_ww is not None:
                    loc["weather_code_text"] = WW_CODE_TO_TEXT.get(dwd_ww)
                elif om_wmo is not None:
                    loc["weather_code"] = om_wmo
                    loc["weather_code_text"] = OPEN_METEO_CODE_TEXT.get(om_wmo)

                # Prefer measured DWD CDC daily RSK for rain_24h; fall back to Open-Meteo daily sum.
                if loc.get("rain_24h_cdc") is not None:
                    loc["rain_24h"] = loc["rain_24h_cdc"]
                if om_data and "forecast_daily" in om_data and om_data["forecast_daily"]:
                    today_fc = om_data["forecast_daily"][0]
                    if loc.get("rain_24h") is None and today_fc.get("precipitation") is not None:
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

                # Fill current measurements only from the current hour. A missing
                # forecast is unknown, and a later snow shower is not fresh snow now.
                hour = int(time.time()) // 3600
                for fc in (om_data or {}).get("hourly", []):
                    if int(fc["ts"]) // 3600 != hour:
                        continue
                    for field, source in (("solar_radiation", "solar_radiation"), ("fresh_snow", "snow_rate"),
                                          ("snow_depth", "snow_depth"), ("precip_probability", "precip_probability")):
                        if loc.get(field) is None and fc.get(source) is not None:
                            loc[field] = fc[source]
                    break

            if location_specs and not observation_times:
                raise UpdateFailed("No weather observations or Open-Meteo data available")
            return {
                "locations": result_locations,
                "stations_count": len(self._stations),
                "last_update": max(observation_times, default=(old_data or {}).get("last_update")),
            }

        except UpdateFailed:
            raise
        except Exception as exc:
            raise UpdateFailed(f"Weather data update failed: {exc}") from exc

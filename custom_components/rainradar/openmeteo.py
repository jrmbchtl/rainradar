from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging

import aiohttp
from homeassistant.util import dt as dt_util

from .const import (
    OPEN_METEO_AIR_QUALITY_BASE,
    OPEN_METEO_BASE,
    OPEN_METEO_DWD_ICON_BASE,
)

_LOGGER = logging.getLogger(__name__)

AIR_QUALITY_CURRENT_PARAMS = (
    "european_aqi,us_aqi,pm2_5,pm10,nitrogen_dioxide,ozone,"
    "sulphur_dioxide,carbon_monoxide,ammonia,dust,aerosol_optical_depth,"
    "alder_pollen,birch_pollen,grass_pollen,mugwort_pollen,olive_pollen,ragweed_pollen"
)

_AQ_CURRENT_FIELD_MAP: dict[str, tuple[str, int]] = {
    "european_aqi": ("aqi_european", 1),
    "us_aqi": ("aqi_us", 1),
    "pm2_5": ("pm2_5", 1),
    "pm10": ("pm10", 1),
    "nitrogen_dioxide": ("nitrogen_dioxide", 1),
    "ozone": ("ozone", 1),
    "sulphur_dioxide": ("sulphur_dioxide", 1),
    "carbon_monoxide": ("carbon_monoxide", 1),
    "ammonia": ("ammonia", 1),
    "dust": ("dust", 1),
    "aerosol_optical_depth": ("aerosol_optical_depth", 2),
    "alder_pollen": ("alder_pollen", 1),
    "birch_pollen": ("birch_pollen", 1),
    "grass_pollen": ("grass_pollen", 1),
    "mugwort_pollen": ("mugwort_pollen", 1),
    "olive_pollen": ("olive_pollen", 1),
    "ragweed_pollen": ("ragweed_pollen", 1),
}


def _parse_air_quality_current(current: dict | None) -> dict:
    if not isinstance(current, dict) or not current:
        return {}
    result: dict = {}
    for src_key, (dst_key, decimals) in _AQ_CURRENT_FIELD_MAP.items():
        val = current.get(src_key)
        if val is not None:
            try:
                result[dst_key] = round(float(val), decimals)
            except (ValueError, TypeError):
                pass
    return result


async def fetch_openmeteo_weather(
    session: aiohttp.ClientSession,
    lat: float,
    lon: float,
) -> dict | None:
    """Fetch current readings, 168 hourly samples and 14 local forecast days."""
    try:
        current_params = (
            "temperature_2m,relative_humidity_2m,apparent_temperature,"
            "precipitation,rain,snowfall,weather_code,cloud_cover,"
            "pressure_msl,wind_speed_10m,wind_direction_10m,"
            "wind_gusts_10m,visibility,dew_point_2m,uv_index"
        )
        hourly_params = (
            "temperature_2m,precipitation_probability,precipitation,"
            "rain,snowfall,snow_depth,visibility,uv_index,"
            "sunshine_duration,shortwave_radiation,weather_code,"
            "wind_speed_10m,wind_direction_10m,cloud_cover"
        )
        daily_params = (
            "uv_index_max,precipitation_sum,snowfall_sum,"
            "temperature_2m_max,temperature_2m_min,"
            "precipitation_probability_max,"
            "wind_speed_10m_max,wind_direction_10m_dominant,weather_code"
        )

        url = (
            f"{OPEN_METEO_BASE}?latitude={lat}&longitude={lon}"
            f"&current={current_params}"
            f"&hourly={hourly_params}"
            f"&daily={daily_params}"
            "&timezone=auto&timeformat=unixtime&wind_speed_unit=kmh&forecast_hours=168&forecast_days=14"
        )

        async with asyncio.timeout(15):
            async with session.get(url) as resp:
                if resp.status != 200:
                    _LOGGER.debug("Open-Meteo fetch failed: HTTP %s", resp.status)
                    return None
                data = await resp.json()

        result: dict = {}
        current = data.get("current") or {}
        current_time = current.get("time")
        if current_time is not None and abs(datetime.now(UTC).timestamp() - current_time) > 2 * 3600:
            current = {}  # Forecasts can still be valid when the current reading is stale.
        hourly = data.get("hourly", {})
        daily = data.get("daily", {})

        # Current
        current_fields = {
            "temperature_2m": "temperature",
            "relative_humidity_2m": "humidity",
            "apparent_temperature": "apparent_temperature",
            "weather_code": "weather_code_om",
            "cloud_cover": "cloud_cover",
            "pressure_msl": "pressure",
            "wind_speed_10m": "wind_speed",
            "wind_direction_10m": "wind_direction",
            "wind_gusts_10m": "wind_gust",
            "visibility": "visibility",
            "dew_point_2m": "dew_point",
            "uv_index": "uv_index",
        }
        for src_key, dst_key in current_fields.items():
            val = current.get(src_key)
            if val is not None:
                result[dst_key] = round(float(val), 1)

        # Current precipitation is an amount over the provider's interval;
        # Rainradar exposes an hourly rate (snowfall arrives in cm).
        interval = current.get("interval")
        if interval and interval > 0:
            for src, dest, scale in (("precipitation", "precipitation", 1),
                                     ("rain", "rain_rate", 1), ("snowfall", "snow_rate", 10)):
                if current.get(src) is not None:
                    result[dest] = round(current[src] * scale * 3600 / interval, 1)
        if "visibility" in result:
            result["visibility"] = round(result["visibility"] / 1000, 1)

        # UV max (daily)
        uv_max_list = daily.get("uv_index_max")
        dates = daily.get("time", [])
        zone = await dt_util.async_get_time_zone(data.get("timezone", "Europe/Berlin")) or UTC
        if (uv_max_list and dates and uv_max_list[0] is not None
                and datetime.fromtimestamp(dates[0], zone).date() == datetime.now(zone).date()):
            result["uv_index_max"] = round(float(uv_max_list[0]), 1)

        # Hourly forecast
        hourly_times = hourly.get("time", [])
        if hourly_times:
            hourly_result = []
            hourly_fields = {
                "temperature_2m": "temperature",
                "precipitation_probability": "precip_probability",
                "precipitation": "precipitation",
                "rain": "rain_rate",
                "snowfall": "snow_rate",
                "snow_depth": "snow_depth",
                "uv_index": "uv_index",
                "sunshine_duration": "sunshine_duration",
                "shortwave_radiation": "solar_radiation",
                "weather_code": "weather_code_om",
                "visibility": "visibility",
                "wind_speed_10m": "wind_speed",
                "wind_direction_10m": "wind_direction",
                "cloud_cover": "cloud_cover",
            }
            for i, timestamp in enumerate(hourly_times):
                if i >= 168:
                    break
                if not isinstance(timestamp, (int, float)):
                    continue
                entry = {"ts": timestamp}
                for src_key, dst_key in hourly_fields.items():
                    arr = hourly.get(src_key)
                    if arr and i < len(arr):
                        val = arr[i]
                        if val is not None:
                            entry[dst_key] = float(val)
                if "snow_rate" in entry:
                    entry["snow_rate"] = round(entry["snow_rate"] * 10, 1)  # cm/h → mm/h
                if "sunshine_duration" in entry:
                    entry["sunshine_duration"] = round(entry["sunshine_duration"] / 3600, 2)
                if "visibility" in entry:
                    entry["visibility"] = round(entry["visibility"] / 1000, 1)
                if "snow_depth" in entry:
                    entry["snow_depth"] = round(entry["snow_depth"] * 100, 1)  # m → cm
                if len(entry) > 1:
                    hourly_result.append(entry)
            if hourly_result:
                result["hourly"] = hourly_result

        # Daily forecast (14 days)
        daily_times = daily.get("time", [])
        if daily_times:
            daily_forecast = []
            daily_fields = {
                "temperature_2m_max": "temperature",
                "temperature_2m_min": "templow",
                "precipitation_sum": "precipitation",
                "snowfall_sum": "snowfall_sum",
                "precipitation_probability_max": "precip_probability",
                "wind_speed_10m_max": "wind_speed",
                "wind_direction_10m_dominant": "wind_direction",
                "weather_code": "weather_code_om",
                "uv_index_max": "uv_index",
            }
            for i, timestamp in enumerate(daily_times):
                if i >= 14:
                    break
                if not isinstance(timestamp, (int, float)):
                    continue
                entry = {"ts": timestamp}
                for src_key, dst_key in daily_fields.items():
                    arr = daily.get(src_key)
                    if arr and i < len(arr):
                        val = arr[i]
                        if val is not None:
                            entry[dst_key] = round(float(val), 1)
                if len(entry) > 1:
                    daily_forecast.append(entry)
            if daily_forecast:
                result["forecast_daily"] = daily_forecast

        if result:
            result["timezone"] = str(zone)
            if current.get("time") is not None:
                result["current_time"] = current["time"]
        return result or None

    except TimeoutError:
        _LOGGER.debug("Open-Meteo fetch timeout")
        return None
    except Exception as exc:
        _LOGGER.debug("Open-Meteo fetch error: %s", exc)
        return None


def uv_at_time(series: list[dict], zone) -> dict:
    """Select current UV and local-day highs from a fresh or cached series."""
    result: dict = {"uv_hourly": series, "timezone": str(zone)}

    now_ts = datetime.now(UTC).timestamp()
    best = min(series, key=lambda e: abs(e["ts"] - now_ts))
    if abs(best["ts"] - now_ts) <= 3 * 3600:
        if "uv_index" in best:
            result["uv_index"] = best["uv_index"]
        if "uv_index_clear_sky" in best:
            result["uv_index_clear_sky"] = best["uv_index_clear_sky"]

    local_date = datetime.now(zone).date()
    today = [e for e in series if datetime.fromtimestamp(e["ts"], zone).date() == local_date]
    uv_today = [e["uv_index"] for e in today if e.get("uv_index") is not None]
    clear_today = [
        e["uv_index_clear_sky"]
        for e in today
        if e.get("uv_index_clear_sky") is not None
    ]
    if uv_today:
        result["uv_index_max"] = round(max(uv_today), 1)
    if clear_today:
        result["uv_index_clear_sky_max"] = round(max(clear_today), 1)

    return result


async def fetch_openmeteo_uv(
    session: aiohttp.ClientSession,
    lat: float,
    lon: float,
) -> dict | None:
    """Fetch the hourly UV index from Open-Meteo's air-quality endpoint.

    This endpoint serves the CAMS global ``uvbed``/``uvbedcs`` fields x 40, i.e.
    the exact quantity the integration used to download from the Copernicus ADS
    directly — but without an account, ``cdsapi``, a queue or a run-window
    check. The forecast endpoint's ``uv_index`` is GFS-based and differs from
    CAMS, so it is only used as a fallback.

    Returns ``uv_hourly`` plus the current values and today's maxima, or None.
    """
    try:
        url = (
            f"{OPEN_METEO_AIR_QUALITY_BASE}?latitude={lat}&longitude={lon}"
            f"&current={AIR_QUALITY_CURRENT_PARAMS}"
            f"&hourly=uv_index,uv_index_clear_sky"
            "&timezone=auto&timeformat=unixtime&forecast_days=5"
        )
        async with asyncio.timeout(15):
            async with session.get(url) as resp:
                if resp.status != 200:
                    _LOGGER.debug("Open-Meteo UV fetch failed: HTTP %s", resp.status)
                    return None
                data = await resp.json()

        hourly = data.get("hourly") or {}
        times = hourly.get("time") or []
        uv_values = hourly.get("uv_index") or []
        clear_values = hourly.get("uv_index_clear_sky") or []

        series: list[dict] = []
        for i, timestamp in enumerate(times):
            uv = uv_values[i] if i < len(uv_values) else None
            clear = clear_values[i] if i < len(clear_values) else None
            if uv is None and clear is None:
                continue
            if not isinstance(timestamp, (int, float)):
                continue
            entry: dict = {"ts": timestamp}
            if uv is not None:
                entry["uv_index"] = round(float(uv), 1)
            if clear is not None:
                entry["uv_index_clear_sky"] = round(float(clear), 1)
            series.append(entry)

        if not series:
            return None

        zone = await dt_util.async_get_time_zone(data.get("timezone", "Europe/Berlin")) or UTC
        out = uv_at_time(series, zone)
        if aq_current := _parse_air_quality_current(data.get("current")):
            out["air_quality_current"] = aq_current
        return out

    except TimeoutError:
        _LOGGER.debug("Open-Meteo UV fetch timeout")
        return None
    except Exception as exc:
        _LOGGER.debug("Open-Meteo UV fetch error: %s", exc)
        return None


async def fetch_openmeteo_air_quality(
    session: aiohttp.ClientSession,
    lat: float,
    lon: float,
) -> dict | None:
    """Fetch current air quality, particulates, and CAMS pollen from Open-Meteo."""
    try:
        url = (
            f"{OPEN_METEO_AIR_QUALITY_BASE}?latitude={lat}&longitude={lon}"
            f"&current={AIR_QUALITY_CURRENT_PARAMS}"
        )
        async with asyncio.timeout(15):
            async with session.get(url) as resp:
                if resp.status != 200:
                    _LOGGER.debug("Open-Meteo AQ fetch failed: HTTP %s", resp.status)
                    return None
                data = await resp.json()

        result = _parse_air_quality_current(data.get("current"))
        return result if result else None

    except TimeoutError:
        _LOGGER.debug("Open-Meteo AQ fetch timeout")
        return None
    except Exception as exc:
        _LOGGER.debug("Open-Meteo AQ fetch error: %s", exc)
        return None


async def fetch_openmeteo_dwd_icon(
    session: aiohttp.ClientSession,
    lat: float,
    lon: float,
) -> dict | None:
    """Fetch 2 km DWD ICON-D2 15-min solar irradiance and convective metrics."""
    try:
        params = (
            "shortwave_radiation,direct_normal_irradiance,diffuse_radiation,"
            "precipitation,snowfall,cape,lightning_potential,freezing_level_height"
        )
        url = (
            f"{OPEN_METEO_DWD_ICON_BASE}?latitude={lat}&longitude={lon}"
            f"&minutely_15={params}"
            "&timezone=auto&timeformat=unixtime&forecast_minutely_15=16"
        )
        async with asyncio.timeout(15):
            async with session.get(url) as resp:
                if resp.status != 200:
                    _LOGGER.debug("Open-Meteo DWD ICON fetch failed: HTTP %s", resp.status)
                    return None
                data = await resp.json()

        m15 = data.get("minutely_15") or {}
        times = m15.get("time") or []
        if not times:
            return None

        field_specs = (
            ("shortwave_radiation", "solar_radiation", 1.0),
            ("direct_normal_irradiance", "direct_normal_irradiance", 1.0),
            ("diffuse_radiation", "diffuse_radiation", 1.0),
            # 15-min precipitation sum (mm) -> hourly rate (mm/h)
            ("precipitation", "precipitation_icon", 4.0),
            # 15-min snowfall sum (cm) -> hourly rate (mm/h)
            ("snowfall", "snow_rate_icon", 40.0),
            ("cape", "cape", 1.0),
            ("lightning_potential", "lightning_potential", 1.0),
            ("freezing_level_height", "freezing_level_height", 1.0),
        )

        series: list[dict] = []
        for i, ts in enumerate(times):
            if not isinstance(ts, (int, float)):
                continue
            sample: dict = {"ts": ts}
            for src_key, dst_key, scale in field_specs:
                arr = m15.get(src_key)
                if arr and i < len(arr) and arr[i] is not None:
                    sample[dst_key] = round(float(arr[i]) * scale, 1)
            if len(sample) > 1:
                series.append(sample)

        if not series:
            return None

        now_ts = datetime.now(UTC).timestamp()
        nearest = min(series, key=lambda s: abs(s["ts"] - now_ts))
        result: dict = {"icon_minutely_15": series}
        if abs(nearest["ts"] - now_ts) <= 30 * 60:
            for key, val in nearest.items():
                if key != "ts":
                    result[key] = val
        return result
    except TimeoutError:
        _LOGGER.debug("Open-Meteo DWD ICON fetch timeout")
        return None
    except Exception as exc:
        _LOGGER.debug("Open-Meteo DWD ICON fetch error: %s", exc)
        return None


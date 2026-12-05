from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.components.weather import (
    Forecast,
    WeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_ENABLE_FORECAST,
    CONF_ENABLE_UV,
    DOMAIN,
    INTEGRATION_VERSION,
    resolve_condition,
    resolve_location_specs,
)
from .weather_coordinator import WeatherDataCoordinator

CONDITION_ICONS = {
    "sunny": "mdi:weather-sunny",
    "partlycloudy": "mdi:weather-partly-cloudy",
    "cloudy": "mdi:weather-cloudy",
    "fog": "mdi:weather-fog",
    "rainy": "mdi:weather-rainy",
    "snowy": "mdi:weather-snowy",
    "lightning": "mdi:weather-lightning",
    "exceptional": "mdi:alert",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = entry.runtime_data
    weather_coordinator = runtime.weather_coordinator
    entities: list[WeatherEntity] = []

    location_specs = runtime.locations or resolve_location_specs(hass, entry)
    for loc in location_specs:
        entities.append(
            RainradarWeatherEntity(
                weather_coordinator,
                entry,
                loc.loc_key,
                loc.name,
                loc.slug,
            )
        )

    async_add_entities(entities)


class RainradarWeatherEntity(CoordinatorEntity, WeatherEntity):
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_native_wind_speed_unit = UnitOfSpeed.KILOMETERS_PER_HOUR
    _attr_native_visibility_unit = UnitOfLength.KILOMETERS
    _attr_has_entity_name = True

    @property
    def supported_features(self) -> WeatherEntityFeature:
        """Advertise forecast support only while the feature is enabled.

        The toggle used to gate the data but not the capability, so HA kept
        requesting (and caching) empty forecasts for a disabled feature.
        """
        if not self._forecast_enabled():
            return WeatherEntityFeature(0)
        return (
            WeatherEntityFeature.FORECAST_DAILY
            | WeatherEntityFeature.FORECAST_HOURLY
            | WeatherEntityFeature.FORECAST_TWICE_DAILY
        )

    def __init__(
        self,
        coordinator: WeatherDataCoordinator,
        entry: ConfigEntry,
        loc_key: str,
        loc_name: str,
        slug: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._loc_key = loc_key
        self._loc_name = loc_name
        self._slug = slug
        self._radar_refresh_count = 0
        self._mosmix_cache: list[dict] | None = None
        self._forecast_signature: tuple[Any, ...] | None = None
        self._merged_cache: list[dict] | None = None
        self._merged_cache_signature: tuple[Any, ...] | None = None
        self._attr_unique_id = f"{DOMAIN}_weather_{slug}"
        self._attr_name = loc_name
        self._attr_device_info = {
            "identifiers": {(DOMAIN, f"{entry.entry_id}_{slug}")},
            "name": f"Rainradar {loc_name}",
            "manufacturer": "DWD",
            "model": "Weather Station",
            "sw_version": INTEGRATION_VERSION,
        }

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        radar_coord = self._radar_coord
        if radar_coord:
            self.async_on_remove(
                radar_coord.async_add_listener(self._radar_update_listener)
            )

    @callback
    def _radar_update_listener(self):
        self._radar_refresh_count += 1
        mosmix = self._mosmix_forecast()
        if mosmix:
            self._mosmix_cache = mosmix
        self.async_write_ha_state()

        # Only tell HA to rebuild the forecast cache when the forecast inputs
        # actually changed (a new MOSMIX run, new hourly OM data, or a new CAMS
        # run). Radar ticks every 10 minutes and used to re-expand daily +
        # hourly + twice-daily forecasts on every one of them. Content-based,
        # not identity-based: the radar coordinator rebuilds those lists on
        # every tick, so `id()` would always differ.
        signature = self._forecast_input_signature()
        if signature == self._forecast_signature:
            return
        self._forecast_signature = signature
        self._merged_cache_signature = None
        self.hass.async_create_task(
            self.async_update_listeners(["daily", "hourly", "twice_daily"])
        )

    def _forecast_input_signature(self) -> tuple[Any, ...]:
        """Cheap content signature of everything a forecast expansion reads."""
        om = self._om_hourly_forecast() or []
        mosmix = self._mosmix_cache or self._mosmix_forecast() or []
        uv = self._uv_series()
        return (
            len(om),
            om[0].get("ts") if om else None,
            om[-1].get("ts") if om else None,
            len(mosmix),
            mosmix[0].get("ts") if mosmix else None,
            mosmix[-1].get("ts") if mosmix else None,
            len(uv),
            uv[0].get("ts") if uv else None,
            uv[-1].get("ts") if uv else None,
            self._forecast_enabled(),
        )

    @property
    def available(self) -> bool:
        if not (self.coordinator.last_update_success and self.coordinator.data):
            return False
        temperature = self._loc_data().get("temperature")
        return temperature is not None

    def _loc_data(self) -> dict:
        data = self.coordinator.data or {}
        return data.get("locations", {}).get(self._loc_key, {})

    @property
    def condition(self):
        loc = self._loc_data()
        cond = loc.get("condition")
        if cond:
            return cond
        code = loc.get("weather_code")
        if code is not None and isinstance(code, (int, float)):
            from .const import condition_from_dwd_ww
            return condition_from_dwd_ww(int(code))
        return None

    @property
    def icon(self) -> str | None:
        cond = self.condition
        return CONDITION_ICONS.get(cond, "mdi:weather-cloudy") if cond else "mdi:weather-cloudy"

    @property
    def native_temperature(self):
        return self._loc_data().get("temperature")

    @property
    def native_apparent_temperature(self):
        return self._loc_data().get("apparent_temperature")

    @property
    def native_precipitation(self):
        return self._loc_data().get("precipitation")

    @property
    def humidity(self):
        return self._loc_data().get("humidity")

    @property
    def native_pressure(self):
        return self._loc_data().get("pressure")

    @property
    def native_wind_speed(self):
        return self._loc_data().get("wind_speed")

    @property
    def wind_bearing(self):
        return self._loc_data().get("wind_direction")

    @property
    def native_wind_gust_speed(self):
        return self._loc_data().get("wind_gust")

    @property
    def native_visibility(self):
        return self._loc_data().get("visibility")

    @property
    def native_dew_point(self):
        return self._loc_data().get("dew_point")

    @property
    def native_uv_index(self):
        if not self._uv_enabled():
            return None
        return self._loc_data().get("uv_index")

    @property
    def cloud_coverage(self):
        return self._loc_data().get("cloud_cover")

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        loc_data = self._loc_data()
        attrs = {
            "station_name": loc_data.get("station_name"),
            "station_distance_km": loc_data.get("station_distance_km"),
            "station_id": loc_data.get("station_id"),
            "source_entity": loc_data.get("source_entity"),
            "radar_refresh_count": self._radar_refresh_count,
        }
        return {k: v for k, v in attrs.items() if v is not None}

    @property
    def _radar_coord(self):
        runtime = self._entry.runtime_data
        if runtime is None:
            return None
        return runtime.radar_coordinator

    def _mosmix_forecast(self):
        radar_coord = self._radar_coord
        if not radar_coord or not radar_coord.last_update_success or not radar_coord.data:
            return None
        return radar_coord.data.get("mosmix_by_location", {}).get(self._loc_key)

    def _uv_series(self) -> list[dict]:
        """CAMS all-sky UV hourly series (from Open-Meteo) for this location."""
        if not self._uv_enabled():
            return []
        series = self._loc_data().get("uv_hourly")
        return series if isinstance(series, list) else []

    def _forecast_enabled(self) -> bool:
        return self._entry.options.get(CONF_ENABLE_FORECAST, True)

    def _uv_enabled(self) -> bool:
        return self._entry.options.get(CONF_ENABLE_UV, True)

    def _merged_hourly(self) -> list[dict] | None:
        om = self._om_hourly_forecast()
        mosmix = self._mosmix_cache or self._mosmix_forecast()
        # Both hourly and twice-daily call this; memoize on content so the
        # merge runs once per data change, not once per forecast query.
        signature = (
            len(om) if om else 0,
            om[0].get("ts") if om else None,
            om[-1].get("ts") if om else None,
            len(mosmix) if mosmix else 0,
            mosmix[0].get("ts") if mosmix else None,
            mosmix[-1].get("ts") if mosmix else None,
        )
        if (
            self._merged_cache_signature == signature
            and self._merged_cache is not None
        ):
            return self._merged_cache
        if not mosmix:
            merged = om
        elif not om:
            merged = mosmix
        else:
            by_ts = {fc["ts"]: fc for fc in mosmix}
            merged = []
            for fc in om:
                if fc["ts"] in by_ts:
                    merged.append(by_ts[fc["ts"]])
                    del by_ts[fc["ts"]]
                else:
                    merged.append(fc)
            for ts in sorted(by_ts):
                merged.append(by_ts[ts])
        self._merged_cache_signature = signature
        self._merged_cache = merged
        return merged

    def _om_daily_forecast(self):
        return self._loc_data().get("forecast_daily")

    def _om_hourly_forecast(self):
        return self._loc_data().get("forecast_hourly")

    def _fc_to_forecast(self, fc: dict, is_daytime: bool | None = None) -> dict | None:
        ts = fc.get("ts")
        if ts is None:
            return None
        entry: dict[str, Any] = {
            "datetime": datetime.fromtimestamp(ts, tz=UTC).isoformat(),
        }
        if is_daytime is not None:
            entry["is_daytime"] = is_daytime
        if "temperature" in fc:
            entry["native_temperature"] = fc["temperature"]
        if "temp_max" in fc:
            # A daily/aggregated entry carries both a mean and the day's high;
            # the high is the correct `native_temperature` for HA's daily
            # forecast. Prefer it over the mean.
            entry["native_temperature"] = fc["temp_max"]
        if "temp_min" in fc:
            entry["native_templow"] = fc["temp_min"]
        elif "templow" in fc:
            entry["native_templow"] = fc["templow"]
        if "precipitation" in fc:
            entry["native_precipitation"] = fc["precipitation"]
        if "precip_probability" in fc:
            entry["precipitation_probability"] = int(fc["precip_probability"])
        if "wind_speed" in fc:
            entry["native_wind_speed"] = fc["wind_speed"]
        if "wind_direction" in fc:
            entry["wind_bearing"] = fc["wind_direction"]
        if "wind_gust" in fc:
            entry["native_wind_gust_speed"] = fc["wind_gust"]
        if "cloud_cover" in fc:
            entry["cloud_coverage"] = fc["cloud_cover"]
        if "humidity" in fc:
            entry["humidity"] = fc["humidity"]
        if "uv_index" in fc:
            entry["uv_index"] = fc["uv_index"]
        if "weather_code" in fc:
            try:
                entry["condition"] = resolve_condition(
                    dwd_ww=int(fc["weather_code"]),
                    mosmix_ww=None,
                    openmeteo_wmo=None,
                    cloud_cover=fc.get("cloud_cover"),
                    precipitation=fc.get("precipitation"),
                    temperature=fc.get("temperature"),
                )
            except (ValueError, TypeError):
                pass
        elif "condition" not in entry:
            # Forecast entries without a weather code derive one from the
            # available quantities, so the weather entity still renders.
            entry["condition"] = self._derive_condition(fc)
        return entry

    @staticmethod
    def _derive_condition(fc: dict) -> str | None:
        """Derive an HA condition from cloud / precipitation / temperature."""
        temp = fc.get("temperature")
        precip = fc.get("precipitation") or 0.0
        cloud = fc.get("cloud_cover")
        if temp is not None and precip > 0 and temp < 1.5:
            return "snowy"
        if precip >= 7.5:
            return "pouring"
        if precip > 0.2:
            return "rainy"
        if cloud is not None:
            if cloud >= 87.5:
                return "cloudy"
            if cloud >= 37.5:
                return "partlycloudy"
            return "sunny"
        if temp is not None:
            return "partlycloudy"
        return None

    def _fc_list(self, raw: list[dict], is_daytime: bool | None = None) -> list[Forecast]:
        result = []
        for fc in raw:
            entry = self._fc_to_forecast(fc, is_daytime)
            if entry:
                result.append(entry)
        return result

    async def async_forecast_daily(self) -> list[Forecast] | None:
        if not self._forecast_enabled():
            return []
        om_daily = self._om_daily_forecast()
        if om_daily:
            return self._fc_list(self._apply_uv_to_daily(om_daily))
        mosmix = self._mosmix_forecast()
        if not mosmix:
            return []
        daily: dict[str, dict] = {}
        for fc in mosmix:
            dt = datetime.fromtimestamp(fc["ts"], tz=UTC)
            day_key = dt.strftime("%Y-%m-%d")
            if day_key not in daily:
                daily[day_key] = {"ts": fc["ts"], "temp_min": None, "temp_max": None}
            d = daily[day_key]
            for k in ("temperature", "precipitation", "precip_probability",
                      "wind_speed", "wind_direction", "wind_gust",
                      "cloud_cover", "humidity", "uv_index", "weather_code"):
                if k in fc and (k not in d or d.get(k) is None):
                    d[k] = fc[k]
            t = fc.get("temperature")
            if t is not None:
                if d["temp_min"] is None or t < d["temp_min"]:
                    d["temp_min"] = t
                if d["temp_max"] is None or t > d["temp_max"]:
                    d["temp_max"] = t
        raw_daily: list[dict] = []
        for day_key in sorted(daily):
            d = daily[day_key]
            d["ts"] = datetime.strptime(day_key + "T12:00:00+00:00",
                                         "%Y-%m-%dT%H:%M:%S%z").timestamp()
            for sentinel in ("temp_min", "temp_max"):
                if d.get(sentinel) is None:
                    d.pop(sentinel, None)
            raw_daily.append(d)
        return self._fc_list(self._apply_uv_to_daily(raw_daily))

    async def async_forecast_hourly(self) -> list[Forecast] | None:
        if not self._forecast_enabled():
            return []
        merged = self._merged_hourly()
        if merged:
            merged = self._attach_uv(merged)
            return self._fc_list(merged)
        return []

    def _attach_uv(self, entries: list[dict]) -> list[dict]:
        """Return a copy of the forecast with CAMS all-sky UV attached.

        Copy-on-write: these dicts are also held by the weather coordinator's
        cached payload and the radar coordinator's MOSMIX result. Mutating them
        in place leaked UV values into unrelated consumers and made the result
        depend on call order. CAMS values override the GFS-based UV that the
        forecast endpoint puts into the Open-Meteo hourly entries.
        """
        series = self._uv_series()
        if not series:
            return entries
        by_hour: dict[int, float] = {}
        for uv in series:
            value = uv.get("uv_index")
            if value is None:
                continue
            dt = datetime.fromtimestamp(uv["ts"], tz=UTC)
            by_hour[int(dt.replace(minute=0, second=0).timestamp())] = value
        result: list[dict] = []
        for entry in entries:
            ts = entry.get("ts")
            if ts is None:
                result.append(entry)
                continue
            hour_key = int(
                datetime.fromtimestamp(ts, tz=UTC).replace(
                    minute=0, second=0
                ).timestamp()
            )
            if hour_key in by_hour:
                result.append({**entry, "uv_index": by_hour[hour_key]})
            else:
                result.append(entry)
        return result

    def _apply_uv_to_daily(self, entries: list[dict]) -> list[dict]:
        """Override each daily entry's UV max with the CAMS hourly maximum.

        The daily forecast comes from the forecast endpoint (GFS UV); the
        CAMS series covers the first five days, so later days keep the
        Open-Meteo value.
        """
        series = self._uv_series()
        if not series:
            return entries
        by_day: dict[str, float] = {}
        for uv in series:
            value = uv.get("uv_index")
            if value is None:
                continue
            day = datetime.fromtimestamp(uv["ts"], tz=UTC).strftime("%Y-%m-%d")
            if value > by_day.get(day, float("-inf")):
                by_day[day] = value
        if not by_day:
            return entries
        result: list[dict] = []
        for entry in entries:
            ts = entry.get("ts")
            if ts is None:
                result.append(entry)
                continue
            day = datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d")
            if day in by_day:
                result.append({**entry, "uv_index": by_day[day]})
            else:
                result.append(entry)
        return result

    async def async_forecast_twice_daily(self) -> list[Forecast] | None:
        if not self._forecast_enabled():
            return []
        merged = self._merged_hourly()
        if merged:
            return self._twice_daily_from_hourly(self._attach_uv(merged))
        return []

    def _twice_daily_from_hourly(self, hourly: list[dict]) -> list[Forecast]:
        periods: dict[str, dict] = {}
        for fc in hourly:
            dt = datetime.fromtimestamp(fc["ts"], tz=UTC)
            hour = dt.hour
            if hour < 6:
                day_key = (dt - timedelta(days=1)).strftime("%Y-%m-%d")
                is_day = False
            else:
                day_key = dt.strftime("%Y-%m-%d")
                is_day = 6 <= hour < 18
            period_key = f"{day_key}_{'day' if is_day else 'night'}"
            if period_key not in periods:
                periods[period_key] = {"ts": fc["ts"], "is_daytime": is_day,
                                       "count": 0, "temp_sum": 0}
            p = periods[period_key]
            p["count"] += 1
            t = fc.get("temperature")
            if t is not None:
                p["temp_sum"] += t
                if "temp_min" not in p or t < p["temp_min"]:
                    p["temp_min"] = t
                if "temp_max" not in p or t > p["temp_max"]:
                    p["temp_max"] = t
            for k in ("precipitation", "precip_probability",
                      "wind_speed", "wind_direction", "wind_gust",
                      "cloud_cover", "humidity", "uv_index", "weather_code"):
                if k in fc and (k not in p or p.get(k) is None):
                    p[k] = fc[k]
        result = []
        for period_key in sorted(periods):
            p = periods[period_key]
            if p["count"] > 0:
                p["temperature"] = round(p["temp_sum"] / p["count"], 1)
            entry = self._fc_to_forecast(p, is_daytime=p["is_daytime"])
            if entry:
                result.append(entry)
        return result

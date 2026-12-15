from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import groupby
from typing import Any
from zoneinfo import ZoneInfo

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
    is_daytime_at,
    resolve_condition,
    resolve_location_specs,
)
from .weather_coordinator import WeatherDataCoordinator

_CONDITION_SEVERITY = {
    "sunny": 1,
    "clear-night": 1,
    "partlycloudy": 2,
    "cloudy": 3,
    "fog": 4,
    "windy": 5,
    "windy-variant": 5,
    "rainy": 6,
    "snowy": 7,
    "snowy-rainy": 8,
    "pouring": 9,
    "hail": 10,
    "lightning": 11,
    "lightning-rainy": 12,
    "exceptional": 0,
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
    _attr_native_precipitation_unit = UnitOfLength.MILLIMETERS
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
        self._forecast_signature: tuple[Any, ...] | None = None
        self._merged_cache: list[dict] | None = None
        self._merged_cache_signature: tuple[Any, ...] | None = None
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_weather_{slug}"
        # The weather entity is the main feature of the location device, so it
        # takes the device name ("Rainradar <location>") instead of repeating
        # the location in its own name.
        self._attr_name = None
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
        self._handle_coordinator_update()

    @callback
    def _handle_coordinator_update(self) -> None:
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
        self._entry.async_create_background_task(
            self.hass,
            self.async_update_listeners(["daily", "hourly", "twice_daily"]),
            f"{DOMAIN}_forecast_listeners_{self._attr_unique_id}",
        )

    def _forecast_input_signature(self) -> tuple[Any, ...]:
        """Cheap content signature of everything a forecast expansion reads."""
        # Coordinators publish new lists instead of modifying old series in place.
        # Retaining the inputs makes equal grids with revised values compare unequal.
        return (
            self._om_hourly_forecast(), self._om_daily_forecast(), self._mosmix_forecast(),
            self._uv_series(), self._loc_data().get("timezone"), self._forecast_enabled(),
        )

    @property
    def available(self) -> bool:
        if not (self.coordinator.last_update_success and self.coordinator.data):
            return False
        temperature = self._loc_data().get("temperature")
        return temperature is not None and not self._loc_data().get("stale", False)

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
            return resolve_condition(
                dwd_ww=int(code),
                mosmix_ww=None,
                openmeteo_wmo=None,
                cloud_cover=None,
                precipitation=None,
                temperature=None,
                is_daytime=is_daytime_at(loc.get("latitude"), loc.get("longitude")),
            )
        return None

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
    def uv_index(self):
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
        if not radar_coord or not radar_coord.data:
            return None
        # A tracker can move between the independent weather and radar polls.
        loc = self._loc_data()
        position = radar_coord.data.get("locations", {}).get(self._loc_key, {}).get("position")
        if position != [loc.get("latitude"), loc.get("longitude")]:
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
        mosmix = self._mosmix_forecast()
        signature = (om, mosmix)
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
            by_ts = {fc["ts"]: fc for fc in om}
            for fc in mosmix:
                ts = fc["ts"]
                by_ts[ts] = {**by_ts.get(ts, {}), **fc}
            merged = [by_ts[ts] for ts in sorted(by_ts)]
        self._merged_cache_signature = signature
        self._merged_cache = merged
        return merged

    def _location_timezone(self):
        return ZoneInfo(self._loc_data().get("timezone", "Europe/Berlin"))

    def _om_daily_forecast(self):
        return self._loc_data().get("forecast_daily")

    def _om_hourly_forecast(self):
        return self._loc_data().get("forecast_hourly")

    def _fc_to_forecast(
        self,
        fc: dict,
        is_daytime: bool | None = None,
        *,
        include_templow: bool = True,
    ) -> dict | None:
        ts = fc.get("ts")
        if ts is None:
            return None
        entry: dict[str, Any] = {
            "datetime": datetime.fromtimestamp(ts, tz=UTC).isoformat(),
        }
        if is_daytime is not None:
            entry["is_daytime"] = is_daytime
            effective_daytime = is_daytime
        elif not include_templow:
            loc = self._loc_data()
            effective_daytime = is_daytime_at(
                loc.get("latitude"), loc.get("longitude"), ts
            )
        else:
            effective_daytime = True
        if "temperature" in fc:
            entry["native_temperature"] = fc["temperature"]
        elif "temp_max" in fc:
            entry["native_temperature"] = fc["temp_max"]
        if include_templow:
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
        if self._uv_enabled() and "uv_index" in fc:
            entry["uv_index"] = fc["uv_index"]
        if "weather_code" in fc or "weather_code_om" in fc:
            try:
                entry["condition"] = resolve_condition(
                    dwd_ww=None,
                    mosmix_ww=fc.get("weather_code"),
                    openmeteo_wmo=fc.get("weather_code_om"),
                    cloud_cover=fc.get("cloud_cover"),
                    precipitation=fc.get("precipitation"),
                    temperature=fc.get("temperature"),
                    is_daytime=effective_daytime,
                )
            except (ValueError, TypeError):
                pass
        elif "condition" not in entry:
            # Forecast entries without a weather code derive one from the
            # available quantities, so the weather entity still renders.
            entry["condition"] = self._derive_condition(fc, is_daytime=effective_daytime)
        return entry

    @staticmethod
    def _derive_condition(fc: dict, *, is_daytime: bool = True) -> str | None:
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
            return "sunny" if is_daytime else "clear-night"
        if temp is not None:
            return "partlycloudy"
        return None

    def _fc_list(
        self,
        raw: list[dict],
        is_daytime: bool | None = None,
        *,
        include_templow: bool = True,
    ) -> list[Forecast]:
        result = []
        for fc in raw:
            entry = self._fc_to_forecast(
                fc, is_daytime, include_templow=include_templow
            )
            if entry:
                result.append(entry)
        return result

    async def async_forecast_daily(self) -> list[Forecast] | None:
        if not self._forecast_enabled():
            return []
        om_daily = self._om_daily_forecast()
        if om_daily:
            return self._fc_list(self._apply_uv_to_daily(om_daily))
        hourly = self._merged_hourly()
        if not hourly:
            return []
        zone = self._location_timezone()
        raw_daily = []
        for day, hours in groupby(hourly, key=lambda fc: datetime.fromtimestamp(fc["ts"], zone).date()):
            summary = self._period_summary(list(hours))
            summary["ts"] = datetime.combine(day, datetime.min.time(), zone).timestamp()
            raw_daily.append(summary)
        return self._fc_list(self._apply_uv_to_daily(raw_daily))

    async def async_forecast_hourly(self) -> list[Forecast] | None:
        if not self._forecast_enabled():
            return []
        merged = self._merged_hourly()
        if merged:
            merged = self._attach_uv(merged)
            return self._fc_list(merged, include_templow=False)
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
            day = datetime.fromtimestamp(uv["ts"], tz=self._location_timezone()).strftime("%Y-%m-%d")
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
            day = datetime.fromtimestamp(ts, tz=self._location_timezone()).strftime("%Y-%m-%d")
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
        zone = self._location_timezone()

        def period(fc: dict):
            local = datetime.fromtimestamp(fc["ts"], zone)
            return (local - timedelta(hours=6)).date(), 6 <= local.hour < 18

        result = []
        for (_day, is_day), hours in groupby(hourly, key=period):
            entry = self._fc_to_forecast(self._period_summary(list(hours)), is_daytime=is_day)
            if entry:
                result.append(entry)
        return result

    @staticmethod
    def _period_summary(hours: list[dict]) -> dict:
        """Aggregate measured values and choose a representative weather code."""
        result: dict[str, Any] = {"ts": hours[0]["ts"]}
        for field, key, aggregate in (
            ("temperature", "temp_min", min), ("temperature", "temperature", max),
            ("precipitation", "precipitation", sum), ("uv_index", "uv_index", max),
            ("precip_probability", "precip_probability", max), ("wind_speed", "wind_speed", max),
            ("wind_gust", "wind_gust", max),
        ):
            values = [hour[field] for hour in hours if hour.get(field) is not None]
            if values:
                result[key] = round(aggregate(values), 2)
        for mean_field in ("cloud_cover", "humidity", "wind_direction"):
            vals = [hour[mean_field] for hour in hours if hour.get(mean_field) is not None]
            if vals:
                result[mean_field] = round(sum(vals) / len(vals), 1)
        best_rank = -1
        best_hour: dict | None = None
        for hour in hours:
            if "weather_code" not in hour and "weather_code_om" not in hour:
                continue
            cond = resolve_condition(
                dwd_ww=None,
                mosmix_ww=hour.get("weather_code"),
                openmeteo_wmo=hour.get("weather_code_om"),
                cloud_cover=hour.get("cloud_cover"),
                precipitation=hour.get("precipitation"),
                temperature=hour.get("temperature"),
                is_daytime=True,
            )
            rank = _CONDITION_SEVERITY.get(cond, 0)
            if rank > best_rank:
                best_rank = rank
                best_hour = hour
        if best_hour is not None:
            if "weather_code" in best_hour:
                result["weather_code"] = best_hour["weather_code"]
            if "weather_code_om" in best_hour:
                result["weather_code_om"] = best_hour["weather_code_om"]
        return result

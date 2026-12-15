from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_APPARENT_TEMPERATURE,
    ATTR_CLOUD_COVERAGE,
    ATTR_CONDITION,
    ATTR_DEW_POINT,
    ATTR_FRESH_SNOW,
    ATTR_HUMIDITY,
    ATTR_PRECIP_PROBABILITY,
    ATTR_PRECIPITATION,
    ATTR_PRESSURE,
    ATTR_RAIN_2H_TOTAL,
    ATTR_RAIN_24H,
    ATTR_RAIN_RATE,
    ATTR_RAIN_SLOTS,
    ATTR_SNOW_24H,
    ATTR_SNOW_DEPTH,
    ATTR_SNOW_RATE,
    ATTR_SOLAR_RADIATION,
    ATTR_SOURCE_ENTITY,
    ATTR_STATION_DISTANCE,
    ATTR_STATION_ID,
    ATTR_STATION_NAME,
    ATTR_SUNSHINE_DURATION,
    ATTR_TEMPERATURE,
    ATTR_TEMPERATURE_FORECAST,
    ATTR_UV_INDEX,
    ATTR_UV_INDEX_CLEAR_SKY,
    ATTR_UV_INDEX_CLEAR_SKY_MAX,
    ATTR_UV_INDEX_MAX,
    ATTR_VISIBILITY,
    ATTR_WARNING_COUNT,
    ATTR_WARNING_HEADLINE,
    ATTR_WARNING_LEVEL,
    ATTR_WEATHER_CODE,
    ATTR_WEATHER_CODE_TEXT,
    ATTR_WIND_DIRECTION,
    ATTR_WIND_GUST,
    ATTR_WIND_SPEED,
    CONF_ENABLE_AIR_QUALITY,
    CONF_ENABLE_FIRE_DANGER,
    CONF_ENABLE_FORECAST,
    CONF_ENABLE_PARTICULATES,
    CONF_ENABLE_POLLEN,
    CONF_ENABLE_THERMAL_STRESS,
    CONF_ENABLE_UV,
    CONF_ENABLE_WARNINGS,
    DOMAIN,
    INTEGRATION_VERSION,
    SENSOR_TYPES,
    resolve_location_specs,
)
from .radar_coordinator import RadarDataCoordinator
from .weather_coordinator import WeatherDataCoordinator

SENSOR_KEY_MAP = {
    "temperature": ATTR_TEMPERATURE,
    "humidity": ATTR_HUMIDITY,
    "pressure": ATTR_PRESSURE,
    "dew_point": ATTR_DEW_POINT,
    "cloud_cover": ATTR_CLOUD_COVERAGE,
    "wind_speed": ATTR_WIND_SPEED,
    "wind_direction": ATTR_WIND_DIRECTION,
    "wind_gust": ATTR_WIND_GUST,
    "precipitation": ATTR_PRECIPITATION,
    "precip_probability": ATTR_PRECIP_PROBABILITY,
    "rain_rate": ATTR_RAIN_RATE,
    "snow_rate": ATTR_SNOW_RATE,
    "fresh_snow": ATTR_FRESH_SNOW,
    "snow_depth": ATTR_SNOW_DEPTH,
    "rain_24h": ATTR_RAIN_24H,
    "snow_24h": ATTR_SNOW_24H,
    "solar_radiation": ATTR_SOLAR_RADIATION,
    "direct_normal_irradiance": "direct_normal_irradiance",
    "sunshine_duration": ATTR_SUNSHINE_DURATION,
    "visibility": ATTR_VISIBILITY,
    "weather_code": ATTR_WEATHER_CODE,
    "weather_code_text": ATTR_WEATHER_CODE_TEXT,
    "apparent_temperature": ATTR_APPARENT_TEMPERATURE,
    "surface_temp_5cm": "surface_temp_5cm",
    "thunderstorm_probability": "thunderstorm_probability",
    "freezing_rain_probability": "freezing_rain_probability",
    "fog_probability": "fog_probability",
    "cape": "cape",
    "freezing_level_height": "freezing_level_height",
    "uv_index": ATTR_UV_INDEX,
    "uv_index_max": ATTR_UV_INDEX_MAX,
    "uv_index_clear_sky": ATTR_UV_INDEX_CLEAR_SKY,
    "uv_index_clear_sky_max": ATTR_UV_INDEX_CLEAR_SKY_MAX,
    "condition": ATTR_CONDITION,
    "station_name": ATTR_STATION_NAME,
    "station_id": ATTR_STATION_ID,
    "station_distance": ATTR_STATION_DISTANCE,
    "rain_slots": ATTR_RAIN_SLOTS,
    "rain_2h_total": ATTR_RAIN_2H_TOTAL,
    "warning_level": ATTR_WARNING_LEVEL,
    "warning_headline": ATTR_WARNING_HEADLINE,
    "warning_count": ATTR_WARNING_COUNT,
    "ozone": "ozone",
    "air_quality": "aqi_european",
    "pm2_5": "pm2_5",
    "pm10": "pm10",
    "nitrogen_dioxide": "nitrogen_dioxide",
    "sulphur_dioxide": "sulphur_dioxide",
    "carbon_monoxide": "carbon_monoxide",
    "ammonia": "ammonia",
    "dust": "dust",
    "aerosol_optical_depth": "aerosol_optical_depth",
    "pollen_risk": "pollen_risk",
    "alder_pollen": "alder_pollen",
    "birch_pollen": "birch_pollen",
    "grass_pollen": "grass_pollen",
    "mugwort_pollen": "mugwort_pollen",
    "olive_pollen": "olive_pollen",
    "ragweed_pollen": "ragweed_pollen",
    "thermal_stress": "thermal_stress",
    "forest_fire_danger": "forest_fire_danger",
    "grassland_fire_danger": "grassland_fire_danger",
    "soil_temp_2cm": "soil_temp_2cm",
    "soil_temp_5cm": "soil_temp_5cm",
    "soil_temp_10cm": "soil_temp_10cm",
}

FORECAST_SENSOR_KEYS = frozenset({
    "precip_probability",
    "direct_normal_irradiance",
    "surface_temp_5cm",
    "thunderstorm_probability",
    "freezing_rain_probability",
    "fog_probability",
    "cape",
    "freezing_level_height",
})
UV_SENSOR_KEYS = frozenset({
    "uv_index",
    "uv_index_max",
    "uv_index_clear_sky",
    "uv_index_clear_sky_max",
})
WARNING_SENSOR_KEYS = frozenset({"warning_level", "warning_headline", "warning_count"})
AIR_QUALITY_SENSOR_KEYS = frozenset({"air_quality", "ozone"})
PARTICULATE_SENSOR_KEYS = frozenset({
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "sulphur_dioxide",
    "carbon_monoxide",
    "ammonia",
    "dust",
    "aerosol_optical_depth",
})
POLLEN_SENSOR_KEYS = frozenset({
    "pollen_risk",
    "alder_pollen",
    "birch_pollen",
    "grass_pollen",
    "mugwort_pollen",
    "olive_pollen",
    "ragweed_pollen",
})
THERMAL_STRESS_SENSOR_KEYS = frozenset({"thermal_stress"})
FIRE_DANGER_SENSOR_KEYS = frozenset({"forest_fire_danger", "grassland_fire_danger"})

RADAR_COORD_SENSOR_KEYS = (
    frozenset({
        "rain_2h_total",
        "surface_temp_5cm",
        "thunderstorm_probability",
        "freezing_rain_probability",
        "fog_probability",
    })
    | WARNING_SENSOR_KEYS
    | AIR_QUALITY_SENSOR_KEYS
    | PARTICULATE_SENSOR_KEYS
    | POLLEN_SENSOR_KEYS
    | THERMAL_STRESS_SENSOR_KEYS
    | FIRE_DANGER_SENSOR_KEYS
)

CORE_SENSORS = ("temperature", "humidity", "wind_speed", "wind_direction", "condition")
OPTIONAL_SENSORS = (
    "pressure", "dew_point", "cloud_cover", "wind_gust",
    "precipitation", "precip_probability",
    "rain_rate", "snow_rate", "fresh_snow", "snow_depth",
    "rain_24h", "snow_24h",
    "solar_radiation", "direct_normal_irradiance", "sunshine_duration",
    "visibility", "weather_code", "weather_code_text",
    "apparent_temperature", "surface_temp_5cm",
    "thunderstorm_probability", "freezing_rain_probability", "fog_probability",
    "cape", "freezing_level_height",
    "uv_index", "uv_index_max",
    "uv_index_clear_sky", "uv_index_clear_sky_max",
    "rain_2h_total",
    "warning_level", "warning_headline", "warning_count",
    "ozone", "air_quality",
    "pm2_5", "pm10", "nitrogen_dioxide", "sulphur_dioxide",
    "carbon_monoxide", "ammonia", "dust", "aerosol_optical_depth",
    "pollen_risk", "alder_pollen", "birch_pollen", "grass_pollen",
    "mugwort_pollen", "olive_pollen", "ragweed_pollen",
    "thermal_stress",
    "forest_fire_danger", "grassland_fire_danger",
    "soil_temp_2cm", "soil_temp_5cm", "soil_temp_10cm",
)
DEBUG_STATION_SENSORS = ("station_name", "station_id", "station_distance")

def _enabled_sensor_keys(entry: ConfigEntry) -> set[str]:
    """Return the per-location sensor keys whose backing option toggle is enabled."""
    keys = set(CORE_SENSORS) | set(OPTIONAL_SENSORS)
    options = entry.options
    if not options.get(CONF_ENABLE_FORECAST, True):
        keys.difference_update(FORECAST_SENSOR_KEYS)
    if not options.get(CONF_ENABLE_UV, True):
        keys.difference_update(UV_SENSOR_KEYS)
    if not options.get(CONF_ENABLE_WARNINGS, True):
        keys.difference_update(WARNING_SENSOR_KEYS)
    if not options.get(CONF_ENABLE_AIR_QUALITY, True):
        keys.difference_update(AIR_QUALITY_SENSOR_KEYS)
    if not options.get(CONF_ENABLE_PARTICULATES, False):
        keys.difference_update(PARTICULATE_SENSOR_KEYS)
    if not options.get(CONF_ENABLE_POLLEN, False):
        keys.difference_update(POLLEN_SENSOR_KEYS)
    if not options.get(CONF_ENABLE_THERMAL_STRESS, False):
        keys.difference_update(THERMAL_STRESS_SENSOR_KEYS)
    if not options.get(CONF_ENABLE_FIRE_DANGER, False):
        keys.difference_update(FIRE_DANGER_SENSOR_KEYS)
    return keys


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = entry.runtime_data
    weather_coordinator = runtime.weather_coordinator
    radar_coordinator = runtime.radar_coordinator
    entities: list[SensorEntity] = []

    entities.append(
        RainradarFramesSensor(
            radar_coordinator,
            entry,
            SensorEntityDescription(
                key="radar_frames",
                translation_key="radar_frames",
                icon="mdi:radar",
                state_class=SensorStateClass.MEASUREMENT,
            ),
        )
    )
    entities.append(
        RainradarStationsSensor(
            weather_coordinator,
            entry,
            SensorEntityDescription(
                key="stations",
                translation_key="stations",
                icon="mdi:weather-cloudy",
                state_class=SensorStateClass.MEASUREMENT,
            ),
        )
    )

    location_specs = runtime.locations or resolve_location_specs(hass, entry)
    enabled_keys = _enabled_sensor_keys(entry)
    for loc in location_specs:
        for sensor_key in CORE_SENSORS + OPTIONAL_SENSORS:
            if sensor_key not in enabled_keys:
                continue
            if sensor_key not in SENSOR_TYPES:
                continue
            desc = SENSOR_TYPES[sensor_key]
            entities.append(
                RainradarLocationSensor(
                    weather_coordinator,
                    radar_coordinator,
                    entry,
                    loc.loc_key,
                    loc.name,
                    loc.slug,
                    SensorEntityDescription(
                        key=f"{sensor_key}_{loc.slug}",
                        translation_key=sensor_key,
                        native_unit_of_measurement=desc.get("unit"),
                        icon=desc.get("icon"),
                        device_class=desc.get("device_class"),
                        state_class=desc.get("state_class"),
                        options=desc.get("options"),
                    ),
                    sensor_key,
                )
            )
        entities.append(
            RainradarRainSlotsSensor(
                radar_coordinator, entry, loc.loc_key, loc.name, loc.slug,
            )
        )

        if entry.options.get(CONF_ENABLE_FORECAST, True):
            entities.append(
                RainradarTemperatureForecastSensor(
                    radar_coordinator, entry, loc.loc_key, loc.name, loc.slug,
                )
            )

        for sensor_key in DEBUG_STATION_SENSORS:
            desc = SENSOR_TYPES[sensor_key]
            entities.append(
                RainradarDebugStationSensor(
                    weather_coordinator,
                    entry,
                    loc.loc_key,
                    loc.name,
                    loc.slug,
                    SensorEntityDescription(
                        key=f"{sensor_key}_{loc.slug}",
                        translation_key=sensor_key,
                        native_unit_of_measurement=desc.get("unit"),
                        icon=desc.get("icon"),
                        device_class=desc.get("device_class"),
                        state_class=desc.get("state_class"),
                    ),
                    sensor_key,
                )
            )

    entities.append(
        RainradarHealthSensor(
            weather_coordinator,
            entry,
            SensorEntityDescription(
                key="weather_health",
                translation_key="weather_health",
                icon="mdi:heart-pulse",
                device_class=SensorDeviceClass.ENUM,
                options=["on", "off"],
            ),
            "weather_coordinator",
        )
    )
    entities.append(
        RainradarHealthSensor(
            radar_coordinator,
            entry,
            SensorEntityDescription(
                key="radar_health",
                translation_key="radar_health",
                icon="mdi:radar",
                device_class=SensorDeviceClass.ENUM,
                options=["on", "off"],
            ),
            "radar_coordinator",
        )
    )

    _cleanup_deprecated_entities(hass, entry)
    async_add_entities(entities)


def _cleanup_deprecated_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    registry = er.async_get(hass)
    removed = ("_alerts", "_sunshine", "_solar_ghi", "_solar_direct", "_cloud_cover_low",
               "_cloud_cover_mid", "_cloud_cover_high", "_wind_speed_100m", "_wind_direction_100m",
               "_rain_risk_24h", "_frost_risk_24h", "_heat_risk_24h", "_uv_index_max_today")
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain == "sensor" and entity.platform == DOMAIN and entity.unique_id.endswith(removed):
            registry.async_remove(entity.entity_id)


def _common_device_info(entry: ConfigEntry, suffix: str, name: str, model: str) -> dict:
    return {
        "identifiers": {(DOMAIN, f"{entry.entry_id}_{suffix}")},
        "name": name,
        "manufacturer": "DWD",
        "model": model,
        "sw_version": INTEGRATION_VERSION,
    }


class RainradarFramesSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"frames"})

    def __init__(
        self,
        coordinator: RadarDataCoordinator,
        entry: ConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_radar_frames"
        self._attr_device_info = _common_device_info(
            entry, "summary", "Rainradar", "Weather Data"
        )

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self.coordinator.data is not None

    @property
    def native_value(self):
        data = self.coordinator.data
        if not data:
            return None
        radar_frames = data.get("radar_frames") or {}
        return (
            len(radar_frames.get("past", []))
            + len(radar_frames.get("nowcast", []))
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data = self.coordinator.data
        if not data:
            return None
        return {
            "frames": data.get("radar_frames") or {},
            "last_update": data.get("last_update"),
            "frame_error": data.get("frame_error"),
        }


class RainradarStationsSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WeatherDataCoordinator,
        entry: ConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_stations"
        self._attr_device_info = _common_device_info(
            entry, "summary", "Rainradar", "Weather Data"
        )

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self.coordinator.data is not None

    @property
    def native_value(self):
        data = self.coordinator.data
        if not data:
            return None
        return data.get("stations_count")

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return None


class RainradarLocationSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({
        "warnings",
        "species",
        "effects",
        "recommendations",
        "forecast_days",
    })

    def __init__(
        self,
        coordinator: WeatherDataCoordinator,
        radar_coordinator: RadarDataCoordinator,
        entry: ConfigEntry,
        loc_key: str,
        loc_name: str,
        slug: str,
        description: SensorEntityDescription,
        sensor_key: str,
    ) -> None:
        is_radar = sensor_key in RADAR_COORD_SENSOR_KEYS
        super().__init__(radar_coordinator if is_radar else coordinator)
        self._weather_coordinator = coordinator
        self._radar_coordinator = radar_coordinator
        self._is_radar = is_radar
        self._entry = entry
        self._loc_key = loc_key
        self._loc_name = loc_name
        self._slug = slug
        self._sensor_key = sensor_key
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{slug}_{sensor_key}"
        self._attr_device_info = _common_device_info(
            entry, slug, f"Rainradar {loc_name}", "Weather Station"
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._sensor_key == "precip_probability":
            self.async_on_remove(
                self._radar_coordinator.async_add_listener(self._on_peer_update)
            )

    @callback
    def _on_peer_update(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        loc = (self.coordinator.data or {}).get("locations", {}).get(self._loc_key)
        return self.coordinator.last_update_success and loc is not None and not loc.get("stale", False)

    @property
    def native_value(self):
        field = SENSOR_KEY_MAP[self._sensor_key]
        if self._sensor_key == "precip_probability":
            radar_loc = (self._radar_coordinator.data or {}).get("locations", {}).get(self._loc_key, {})
            if radar_loc.get(field) is not None:
                return radar_loc[field]
        loc = (self.coordinator.data or {}).get("locations", {}).get(self._loc_key, {})
        return loc.get(field)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data = self._weather_coordinator.data or {}
        loc_data = data.get("locations", {}).get(self._loc_key, {})
        radar_loc = (self._radar_coordinator.data or {}).get("locations", {}).get(self._loc_key, {})
        attrs: dict[str, Any] = {
            ATTR_STATION_NAME: loc_data.get(ATTR_STATION_NAME),
            ATTR_STATION_DISTANCE: loc_data.get(ATTR_STATION_DISTANCE),
            ATTR_STATION_ID: loc_data.get(ATTR_STATION_ID),
            ATTR_SOURCE_ENTITY: loc_data.get(ATTR_SOURCE_ENTITY),
        }
        key = self._sensor_key
        if key == "air_quality":
            for aq_key in ("aqi_us", "pm2_5", "pm10", "nitrogen_dioxide"):
                if radar_loc.get(aq_key) is not None:
                    attrs[aq_key] = radar_loc[aq_key]
        elif key in ("warning_level", "warning_headline", "warning_count"):
            if isinstance(top := radar_loc.get("warning_top"), dict):
                attrs.update({k: v for k, v in top.items() if v is not None})
            if key in ("warning_level", "warning_count") and radar_loc.get("warnings"):
                attrs["warnings"] = radar_loc["warnings"]
        elif key == "precipitation":
            for p_key in ("precip_duration_10m", "precip_indicator_10m"):
                if loc_data.get(p_key) is not None:
                    attrs[p_key] = loc_data[p_key]
            if radar_loc.get("precip_duration_1h") is not None:
                attrs["precip_duration_1h"] = radar_loc["precip_duration_1h"]
        elif key == "precip_probability":
            for pp_key in (
                "precip_prob_6h",
                "heavy_precip_prob_6h",
                "solid_precip_probability",
                "precip_duration_1h",
            ):
                if radar_loc.get(pp_key) is not None:
                    attrs[pp_key] = radar_loc[pp_key]
        elif key == "wind_gust":
            if loc_data.get("wind_gust_daily_max") is not None:
                attrs["wind_gust_daily_max"] = loc_data["wind_gust_daily_max"]
            for g_key in ("wind_gust_prob_25kt", "wind_gust_prob_40kt", "wind_gust_prob_55kt"):
                if radar_loc.get(g_key) is not None:
                    attrs[g_key] = radar_loc[g_key]
        elif key == "visibility":
            if radar_loc.get("low_visibility_probability") is not None:
                attrs["low_visibility_probability"] = radar_loc["low_visibility_probability"]
        elif key == "surface_temp_5cm":
            if radar_loc.get("min_surface_temp_12h") is not None:
                attrs["min_surface_temp_12h"] = radar_loc["min_surface_temp_12h"]
        elif key == "solar_radiation":
            for s_key in ("direct_normal_irradiance", "diffuse_radiation"):
                if loc_data.get(s_key) is not None:
                    attrs[s_key] = loc_data[s_key]
        elif key == "cape":
            if loc_data.get("lightning_potential") is not None:
                attrs["lightning_potential"] = loc_data["lightning_potential"]
        elif key == "pollen_risk":
            if isinstance(p_det := radar_loc.get("pollen_details"), dict):
                attrs.update(p_det)
        elif key == "thermal_stress":
            if isinstance(t_det := radar_loc.get("thermal_stress_details"), dict):
                attrs.update(t_det)
        elif key == "forest_fire_danger":
            if isinstance(f_det := radar_loc.get("forest_fire_details"), dict):
                attrs.update(f_det)
        elif key == "grassland_fire_danger" and isinstance(
            g_det := radar_loc.get("grassland_fire_details"), dict
        ):
            attrs.update(g_det)
        return {k: v for k, v in attrs.items() if v is not None}


class RainradarDebugStationSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WeatherDataCoordinator,
        entry: ConfigEntry,
        loc_key: str,
        loc_name: str,
        slug: str,
        description: SensorEntityDescription,
        sensor_key: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._loc_key = loc_key
        self._loc_name = loc_name
        self._slug = slug
        self._sensor_key = sensor_key
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{slug}_{sensor_key}"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_device_info = {
            "identifiers": {(DOMAIN, f"{entry.entry_id}_debug")},
            "name": "Rainradar Debug",
            "manufacturer": "DWD",
            "model": "Debug Info",
            "sw_version": INTEGRATION_VERSION,
        }

    @property
    def available(self) -> bool:
        if not (self.coordinator.last_update_success and self.coordinator.data):
            return False
        return self._loc_key in (self.coordinator.data.get("locations") or {})

    @property
    def native_value(self):
        data = self.coordinator.data
        if data is None:
            return None
        loc_data = data.get("locations", {}).get(self._loc_key, {})
        field = SENSOR_KEY_MAP.get(self._sensor_key)
        if field is None:
            return None
        return loc_data.get(field)


class RainradarRainSlotsSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "rain_slots"
    _attr_icon = "mdi:weather-rainy"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"slots", "next_rain"})

    def __init__(
        self,
        radar_coordinator: RadarDataCoordinator,
        entry: ConfigEntry,
        loc_key: str,
        loc_name: str,
        slug: str,
    ) -> None:
        super().__init__(radar_coordinator)
        self._loc_key = loc_key
        self._loc_name = loc_name
        self._slug = slug
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{slug}_rain_slots"
        self._attr_device_info = _common_device_info(
            entry, slug, f"Rainradar {loc_name}", "Weather Station"
        )

    @property
    def available(self) -> bool:
        loc = (self.coordinator.data or {}).get("locations", {}).get(self._loc_key)
        return self.coordinator.last_update_success and loc is not None

    @property
    def native_value(self):
        data = self.coordinator.data
        if not data:
            return None
        loc_data = data.get("locations", {}).get(self._loc_key, {})
        slots = loc_data.get("rain_slots")
        return len(slots) if isinstance(slots, list) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data = self.coordinator.data
        if not data:
            return None
        loc_data = data.get("locations", {}).get(self._loc_key, {})
        slots = loc_data.get("rain_slots")
        if not isinstance(slots, list):
            return None
        next_ts = slots[0].get("start") if slots else None
        return {"slots": slots, "next_rain": next_ts}


class RainradarTemperatureForecastSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "temperature_forecast_4h"
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_icon = "mdi:thermometer-chevron-up"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"forecast"})

    def __init__(
        self,
        radar_coordinator: RadarDataCoordinator,
        entry: ConfigEntry,
        loc_key: str,
        loc_name: str,
        slug: str,
    ) -> None:
        super().__init__(radar_coordinator)
        self._loc_key = loc_key
        self._loc_name = loc_name
        self._slug = slug
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{slug}_temperature_forecast_4h"
        self._attr_device_info = _common_device_info(
            entry, slug, f"Rainradar {loc_name}", "Weather Station"
        )

    @property
    def available(self) -> bool:
        loc = (self.coordinator.data or {}).get("locations", {}).get(self._loc_key)
        return self.coordinator.last_update_success and loc is not None

    @property
    def native_value(self):
        data = self.coordinator.data
        if not data:
            return None
        loc_data = data.get("locations", {}).get(self._loc_key, {})
        forecast = loc_data.get(ATTR_TEMPERATURE_FORECAST, [])
        if isinstance(forecast, list) and len(forecast) > 0:
            return forecast[0].get("temperature")
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data = self.coordinator.data
        if not data:
            return None
        loc_data = data.get("locations", {}).get(self._loc_key, {})
        forecast = loc_data.get(ATTR_TEMPERATURE_FORECAST, [])
        if not isinstance(forecast, list):
            forecast = []
        return {"forecast": forecast}


class RainradarHealthSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator,
        entry: ConfigEntry,
        description: SensorEntityDescription,
        coordinator_name: str,
    ) -> None:
        super().__init__(coordinator)
        self._coordinator_name = coordinator_name
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_{description.key}"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_device_info = {
            "identifiers": {(DOMAIN, f"{entry.entry_id}_debug")},
            "name": "Rainradar Debug",
            "manufacturer": "DWD",
            "model": "Debug Info",
            "sw_version": INTEGRATION_VERSION,
        }

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str:
        ok = bool(self.coordinator.last_update_success) and bool(
            getattr(self.coordinator, "health_state", True)
        )
        return "on" if ok else "off"

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return {
            "last_update_success": self.coordinator.last_update_success,
            "health_state": getattr(self.coordinator, "health_state", True),
            "last_update": (self.coordinator.data or {}).get("last_update"),
        }

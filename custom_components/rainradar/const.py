from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
import json
import math
from pathlib import Path
from typing import NamedTuple

from astral import Observer
from astral.sun import elevation
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    UnitOfDensity,
    UnitOfIrradiance,
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolumetricFlux,
)


class LocationSpec(NamedTuple):
    loc_key: str
    name: str
    source_entity: str
    latitude: float | None
    longitude: float | None
    slug: str


DOMAIN = "rainradar"

CONF_LOCATIONS = "locations"
CONF_NAME = "name"
CONF_LATITUDE = "latitude"
CONF_LONGITUDE = "longitude"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_DEVICE_TRACKER = "device_tracker"
CONF_ZONES = "zones"
CONF_DEVICE_TRACKERS = "device_trackers"
CONF_TRACKED_LOCATION_NAME = "tracked_location_name"
CONF_CENTER_ENTITY = "center_entity"
CONF_ENABLE_FORECAST = "enable_forecast"

CONF_ENABLE_UV = "enable_uv"
CONF_ENABLE_WARNINGS = "enable_warnings"
CONF_ENABLE_AIR_QUALITY = "enable_air_quality"
CONF_ENABLE_POLLEN = "enable_pollen"
CONF_ENABLE_PARTICULATES = "enable_particulates"
CONF_ENABLE_THERMAL_STRESS = "enable_thermal_stress"
CONF_ENABLE_FIRE_DANGER = "enable_fire_danger"

# Option keys that belonged to the removed WeatherNext 3 support. Migration
# strips them; the sensor cleanup below uses them to remove orphaned entities.
WEATHERNEXT_OPTION_KEYS = (
    "enable_weathernext",
    "enable_wn_overlay",
    "enable_pkg_solar",
    "enable_pkg_wind",
    "enable_pkg_probability",
    "wn_gcp_project_id",
)
DEFAULT_SCAN_INTERVAL = 600
# Each optional source has its own cadence within the configured polling interval.
FORECAST_SCAN_INTERVAL = 3600  # MOSMIX-S & MOSMIX-L (DWD publishes hourly)
UV_SCAN_INTERVAL = 3600  # UV index (Open-Meteo CAMS)
WARNINGS_SCAN_INTERVAL = 1800  # DWD WarnWetter JSON
AIR_QUALITY_SCAN_INTERVAL = 1800  # Open-Meteo air quality
HOURLY_OBS_SCAN_INTERVAL = 1800  # CDC hourly observation zips
DAILY_OBS_SCAN_INTERVAL = 10800  # CDC daily observation zips
DWD_ICON_SCAN_INTERVAL = 900  # Open-Meteo DWD ICON-D2 15-min solar/convective feed
POLLEN_SCAN_INTERVAL = 21600  # DWD s31fg.json pollen forecast
THERMAL_STRESS_SCAN_INTERVAL = 21600  # DWD gt.json & biowetter.json
FIRE_DANGER_SCAN_INTERVAL = 21600  # DWD WBI & GLFI daily fire danger CSVs

PAST_FRAMES = 24
NOWCAST_FRAMES = 24
FRAME_INTERVAL_MIN = 5

DWD_WMS_BASE = "https://maps.dwd.de/geoserver/dwd/ows"
DWD_OPENDATA = "https://opendata.dwd.de"
DWD_CDC_CLIMATE = f"{DWD_OPENDATA}/climate_environment/CDC/observations_germany/climate"
DWD_CDC_HOURLY = f"{DWD_CDC_CLIMATE}/hourly"
DWD_CDC_10MIN = f"{DWD_CDC_CLIMATE}/10_minutes"
DWD_CDC_DAILY = f"{DWD_CDC_CLIMATE}/daily"
DWD_MOSMIX_BASE = f"{DWD_OPENDATA}/weather/local_forecasts/mos/MOSMIX_S/all_stations/kml"
DWD_MOSMIX_L_SINGLE_BASE = (
    f"{DWD_OPENDATA}/weather/local_forecasts/mos/MOSMIX_L/single_stations"
)
DWD_POLLEN_URL = f"{DWD_OPENDATA}/climate_environment/health/alerts/s31fg.json"
DWD_THERMAL_STRESS_URL = f"{DWD_OPENDATA}/climate_environment/health/alerts/gt.json"
DWD_BIOWETTER_URL = f"{DWD_OPENDATA}/climate_environment/health/alerts/biowetter.json"
DWD_FIRE_DANGER_BASE = (
    f"{DWD_OPENDATA}/climate_environment/CDC/derived_germany/fire_danger_index"
)
OPEN_METEO_BASE = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_DWD_ICON_BASE = "https://api.open-meteo.com/v1/dwd-icon"
OPEN_METEO_AIR_QUALITY_BASE = "https://air-quality-api.open-meteo.com/v1/air-quality"

DWD_WMS_RADAR_LAYER = "Niederschlagsradar"
DWD_WMS_RADAR_STYLE = "niederschlagsradar"
DWD_WMS_FORMAT = "image/png"
DWD_WMS_VERSION = "1.1.1"

INTEGRATION_VERSION = "0.9.2"

CONCENTRATION_GRAINS_PER_CUBIC_METER = "grains/m³"
UNIT_JOULES_PER_KILOGRAM = "J/kg"

CONDITION_OPTIONS = [
    "clear-night",
    "cloudy",
    "exceptional",
    "fog",
    "hail",
    "lightning",
    "lightning-rainy",
    "partlycloudy",
    "pouring",
    "rainy",
    "snowy",
    "snowy-rainy",
    "sunny",
    "windy",
    "windy-variant",
]

POLLEN_RISK_OPTIONS = [
    "none",
    "low",
    "low_moderate",
    "moderate",
    "moderate_high",
    "high",
]

THERMAL_STRESS_OPTIONS = [
    "none",
    "slight",
    "moderate",
    "strong",
    "extreme",
]

ATTR_TEMPERATURE = "temperature"
ATTR_HUMIDITY = "humidity"
ATTR_WIND_SPEED = "wind_speed"
ATTR_WIND_DIRECTION = "wind_direction"
ATTR_WIND_GUST = "wind_gust"
ATTR_PRESSURE = "pressure"
ATTR_DEW_POINT = "dew_point"
ATTR_CLOUD_COVERAGE = "cloud_cover"
ATTR_PRECIPITATION = "precipitation"
ATTR_WEATHER_CODE_TEXT = "weather_code_text"
ATTR_RAIN_SLOTS = "rain_slots"
ATTR_RAIN_2H_TOTAL = "rain_2h_total"
ATTR_PRECIP_PROBABILITY = "precip_probability"
ATTR_RAIN_RATE = "rain_rate"
ATTR_SNOW_RATE = "snow_rate"
ATTR_FRESH_SNOW = "fresh_snow"
ATTR_SNOW_DEPTH = "snow_depth"
ATTR_RAIN_24H = "rain_24h"
ATTR_SNOW_24H = "snow_24h"
ATTR_SOLAR_RADIATION = "solar_radiation"
ATTR_SUNSHINE_DURATION = "sunshine_duration"
ATTR_VISIBILITY = "visibility"
ATTR_WEATHER_CODE = "weather_code"
ATTR_APPARENT_TEMPERATURE = "apparent_temperature"
ATTR_UV_INDEX = "uv_index"
ATTR_UV_INDEX_MAX = "uv_index_max"
ATTR_UV_INDEX_CLEAR_SKY = "uv_index_clear_sky"
ATTR_UV_INDEX_CLEAR_SKY_MAX = "uv_index_clear_sky_max"
ATTR_CONDITION = "condition"
ATTR_STATION_NAME = "station_name"
ATTR_STATION_ID = "station_id"
ATTR_STATION_DISTANCE = "station_distance_km"
ATTR_SOURCE_ENTITY = "source_entity"
ATTR_LAST_UPDATE = "last_update"
ATTR_FRAME_ERROR = "frame_error"
ATTR_WARNING_LEVEL = "warning_level"
ATTR_WARNING_HEADLINE = "warning_headline"
ATTR_WARNING_COUNT = "warning_count"
ATTR_TEMPERATURE_FORECAST = "temperature_forecast_4h"


SENSOR_TYPES: dict[str, dict] = {
    "temperature": {
        "unit": UnitOfTemperature.CELSIUS,
        "icon": "mdi:thermometer",
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "temperature_forecast_4h": {
        "unit": UnitOfTemperature.CELSIUS,
        "icon": "mdi:thermometer-chevron-up",
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "humidity": {
        "unit": PERCENTAGE,
        "icon": "mdi:water-percent",
        "device_class": SensorDeviceClass.HUMIDITY,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "pressure": {
        "unit": UnitOfPressure.HPA,
        "icon": "mdi:gauge",
        "device_class": SensorDeviceClass.ATMOSPHERIC_PRESSURE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "dew_point": {
        "unit": UnitOfTemperature.CELSIUS,
        "icon": "mdi:water-thermometer",
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "cloud_cover": {
        "unit": PERCENTAGE,
        "icon": "mdi:weather-cloudy",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "wind_speed": {
        "unit": UnitOfSpeed.KILOMETERS_PER_HOUR,
        "icon": "mdi:weather-windy",
        "device_class": SensorDeviceClass.WIND_SPEED,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "wind_direction": {
        "unit": DEGREE,
        "icon": "mdi:compass",
        "device_class": SensorDeviceClass.WIND_DIRECTION,
        "state_class": SensorStateClass.MEASUREMENT_ANGLE,
    },
    "wind_gust": {
        "unit": UnitOfSpeed.KILOMETERS_PER_HOUR,
        "icon": "mdi:weather-windy-variant",
        "device_class": SensorDeviceClass.WIND_SPEED,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "precipitation": {
        "unit": UnitOfVolumetricFlux.MILLIMETERS_PER_HOUR,
        "icon": "mdi:weather-rainy",
        "device_class": SensorDeviceClass.PRECIPITATION_INTENSITY,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "precip_probability": {
        "unit": PERCENTAGE,
        "icon": "mdi:water-percent",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "rain_rate": {
        "unit": UnitOfVolumetricFlux.MILLIMETERS_PER_HOUR,
        "icon": "mdi:weather-rainy",
        "device_class": SensorDeviceClass.PRECIPITATION_INTENSITY,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "snow_rate": {
        "unit": UnitOfVolumetricFlux.MILLIMETERS_PER_HOUR,
        "icon": "mdi:snowflake",
        "device_class": SensorDeviceClass.PRECIPITATION_INTENSITY,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "fresh_snow": {
        "unit": UnitOfLength.CENTIMETERS,
        "icon": "mdi:snowflake-alert",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "snow_depth": {
        "unit": UnitOfLength.CENTIMETERS,
        "icon": "mdi:snowflake-thermometer",
        "device_class": SensorDeviceClass.DISTANCE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "rain_24h": {
        "unit": UnitOfLength.MILLIMETERS,
        "icon": "mdi:weather-rainy",
        "device_class": SensorDeviceClass.PRECIPITATION,
        "state_class": SensorStateClass.TOTAL,
    },
    "snow_24h": {
        "unit": UnitOfLength.CENTIMETERS,
        "icon": "mdi:snowflake",
        "device_class": SensorDeviceClass.PRECIPITATION,
        "state_class": SensorStateClass.TOTAL,
    },
    "solar_radiation": {
        "unit": UnitOfIrradiance.WATTS_PER_SQUARE_METER,
        "icon": "mdi:white-balance-sunny",
        "device_class": SensorDeviceClass.IRRADIANCE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "direct_normal_irradiance": {
        "unit": UnitOfIrradiance.WATTS_PER_SQUARE_METER,
        "icon": "mdi:solar-power",
        "device_class": SensorDeviceClass.IRRADIANCE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "sunshine_duration": {
        "unit": UnitOfTime.HOURS,
        "icon": "mdi:white-balance-sunny",
        "device_class": SensorDeviceClass.DURATION,
        "state_class": SensorStateClass.TOTAL_INCREASING,
    },
    "visibility": {
        "unit": UnitOfLength.KILOMETERS,
        "icon": "mdi:eye",
        "device_class": SensorDeviceClass.DISTANCE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "weather_code": {
        "unit": None,
        "icon": "mdi:weather-cloudy",
        "device_class": None,
        "state_class": None,
    },
    "weather_code_text": {
        "unit": None,
        "icon": "mdi:weather-cloudy",
        "device_class": None,
        "state_class": None,
    },
    "apparent_temperature": {
        "unit": UnitOfTemperature.CELSIUS,
        "icon": "mdi:thermometer",
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "surface_temp_5cm": {
        "unit": UnitOfTemperature.CELSIUS,
        "icon": "mdi:thermometer-low",
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "thunderstorm_probability": {
        "unit": PERCENTAGE,
        "icon": "mdi:weather-lightning",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "freezing_rain_probability": {
        "unit": PERCENTAGE,
        "icon": "mdi:weather-snowy-rainy",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "fog_probability": {
        "unit": PERCENTAGE,
        "icon": "mdi:weather-fog",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "cape": {
        "unit": UNIT_JOULES_PER_KILOGRAM,
        "icon": "mdi:flash-alert",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "freezing_level_height": {
        "unit": UnitOfLength.METERS,
        "icon": "mdi:snowflake-melt",
        "device_class": SensorDeviceClass.DISTANCE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "uv_index": {
        "unit": None,
        "icon": "mdi:weather-sunny-alert",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "uv_index_max": {
        "unit": None,
        "icon": "mdi:weather-sunny-alert",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "uv_index_clear_sky": {
        "unit": None,
        "icon": "mdi:weather-sunny-alert",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "uv_index_clear_sky_max": {
        "unit": None,
        "icon": "mdi:weather-sunny-alert",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "condition": {
        "unit": None,
        "icon": "mdi:weather-cloudy",
        "device_class": SensorDeviceClass.ENUM,
        "state_class": None,
        "options": CONDITION_OPTIONS,
    },
    "station_name": {
        "unit": None,
        "icon": "mdi:radio-tower",
        "device_class": None,
        "state_class": None,
    },
    "station_id": {
        "unit": None,
        "icon": "mdi:identifier",
        "device_class": None,
        "state_class": None,
    },
    "station_distance": {
        "unit": UnitOfLength.KILOMETERS,
        "icon": "mdi:map-marker-distance",
        "device_class": SensorDeviceClass.DISTANCE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "rain_slots": {
        "unit": None,
        "icon": "mdi:weather-rainy",
        "device_class": None,
        "state_class": None,
    },
    "rain_2h_total": {
        "unit": UnitOfLength.MILLIMETERS,
        "icon": "mdi:weather-rainy",
        "device_class": SensorDeviceClass.PRECIPITATION,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "warning_level": {
        "unit": None,
        "icon": "mdi:alert-octagram",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "warning_headline": {
        "unit": None,
        "icon": "mdi:alert-decagram",
        "device_class": None,
        "state_class": None,
    },
    "warning_count": {
        "unit": None,
        "icon": "mdi:alert-box",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "ozone": {
        "unit": UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        "icon": "mdi:alpha-o-circle-outline",
        "device_class": SensorDeviceClass.OZONE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "air_quality": {
        "unit": None,
        "icon": "mdi:air-filter",
        "device_class": SensorDeviceClass.AQI,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "pm2_5": {
        "unit": UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        "icon": "mdi:blur",
        "device_class": SensorDeviceClass.PM25,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "pm10": {
        "unit": UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        "icon": "mdi:blur-linear",
        "device_class": SensorDeviceClass.PM10,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "nitrogen_dioxide": {
        "unit": UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        "icon": "mdi:molecule",
        "device_class": SensorDeviceClass.NITROGEN_DIOXIDE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "sulphur_dioxide": {
        "unit": UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        "icon": "mdi:molecule",
        "device_class": SensorDeviceClass.SULPHUR_DIOXIDE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "carbon_monoxide": {
        "unit": UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        "icon": "mdi:molecule-co",
        "device_class": SensorDeviceClass.CO,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "ammonia": {
        "unit": UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        "icon": "mdi:molecule",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "dust": {
        "unit": UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        "icon": "mdi:weather-dust",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "aerosol_optical_depth": {
        "unit": None,
        "icon": "mdi:weather-hazy",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "pollen_risk": {
        "unit": None,
        "icon": "mdi:flower-pollen",
        "device_class": SensorDeviceClass.ENUM,
        "state_class": None,
        "options": POLLEN_RISK_OPTIONS,
    },
    "alder_pollen": {
        "unit": CONCENTRATION_GRAINS_PER_CUBIC_METER,
        "icon": "mdi:flower-pollen",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "birch_pollen": {
        "unit": CONCENTRATION_GRAINS_PER_CUBIC_METER,
        "icon": "mdi:flower-pollen",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "grass_pollen": {
        "unit": CONCENTRATION_GRAINS_PER_CUBIC_METER,
        "icon": "mdi:flower-pollen",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "mugwort_pollen": {
        "unit": CONCENTRATION_GRAINS_PER_CUBIC_METER,
        "icon": "mdi:flower-pollen",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "olive_pollen": {
        "unit": CONCENTRATION_GRAINS_PER_CUBIC_METER,
        "icon": "mdi:flower-pollen",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "ragweed_pollen": {
        "unit": CONCENTRATION_GRAINS_PER_CUBIC_METER,
        "icon": "mdi:flower-pollen",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "thermal_stress": {
        "unit": None,
        "icon": "mdi:sun-thermometer",
        "device_class": SensorDeviceClass.ENUM,
        "state_class": None,
        "options": THERMAL_STRESS_OPTIONS,
    },
    "forest_fire_danger": {
        "unit": None,
        "icon": "mdi:pine-tree-fire",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "grassland_fire_danger": {
        "unit": None,
        "icon": "mdi:fire-alert",
        "device_class": None,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "soil_temp_2cm": {
        "unit": UnitOfTemperature.CELSIUS,
        "icon": "mdi:thermometer",
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "soil_temp_5cm": {
        "unit": UnitOfTemperature.CELSIUS,
        "icon": "mdi:thermometer",
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
    "soil_temp_10cm": {
        "unit": UnitOfTemperature.CELSIUS,
        "icon": "mdi:thermometer",
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
    },
}


class CDCProduct(NamedTuple):
    directory: str
    filename: str
    # Provider column -> (sensor field, multiplier into its declared unit).
    fields: dict[str, tuple[str, float]]


CDC_10MIN_PRODUCTS = {
    "TU": CDCProduct(
        "air_temperature/now",
        "10minutenwerte_TU_{}_now.zip",
        {"TT_10": ("temperature", 1), "RF_10": ("humidity", 1)},
    ),
    "FF": CDCProduct(
        "wind/now",
        "10minutenwerte_wind_{}_now.zip",
        {"FF_10": ("wind_speed", 3.6), "DD_10": ("wind_direction", 1)},
    ),
    # mm per 10 minutes -> mm/h; RWS_DAU_10 is minutes (0..10), RWS_IND_10 is 0/1 flag.
    "RR": CDCProduct(
        "precipitation/now",
        "10minutenwerte_nieder_{}_now.zip",
        {
            "RWS_10": ("precipitation", 6),
            "RWS_DAU_10": ("precip_duration_10m", 1),
            "RWS_IND_10": ("precip_indicator_10m", 1),
        },
    ),
    # J/cm² over 600 seconds -> W/m².
    "SO": CDCProduct(
        "solar/now",
        "10minutenwerte_SOLAR_{}_now.zip",
        {"GS_10": ("solar_radiation", 10000 / 600)},
    ),
}
CDC_HOURLY_PRODUCTS = {
    "TU": CDCProduct(
        "air_temperature/recent",
        "stundenwerte_TU_{}_akt.zip",
        {"TT_TU": ("temperature", 1), "RF_TU": ("humidity", 1)},
    ),
    "FF": CDCProduct(
        "wind/recent",
        "stundenwerte_FF_{}_akt.zip",
        {"F": ("wind_speed", 3.6), "D": ("wind_direction", 1)},
    ),
    "RR": CDCProduct(
        "precipitation/recent",
        "stundenwerte_RR_{}_akt.zip",
        {"R1": ("precipitation", 1)},
    ),
    "TD": CDCProduct(
        "dew_point/recent",
        "stundenwerte_TD_{}_akt.zip",
        {"TD": ("dew_point", 1)},
    ),
    "N": CDCProduct(
        "cloudiness/recent",
        "stundenwerte_N_{}_akt.zip",
        {"V_N": ("cloud_cover", 12.5)},
    ),
    "VV": CDCProduct(
        "visibility/recent",
        "stundenwerte_VV_{}_akt.zip",
        {"V_VV": ("visibility", 0.001)},
    ),
}
CDC_DAILY_PRODUCTS = {
    "KL": CDCProduct(
        "kl/recent",
        "tageswerte_KL_{}_akt.zip",
        {
            "PM": ("pressure", 1),
            "TXK": ("temp_max", 1),
            "TNK": ("temp_min", 1),
            "SDK": ("sunshine_duration", 1),
            "NM": ("cloud_cover", 12.5),
            "UPM": ("humidity", 1),
            "RSK": ("rain_24h_cdc", 1),
            "SHK_TAG": ("snow_depth", 1),
            "FX": ("wind_gust_daily_max", 3.6),
        },
    ),
    "EB": CDCProduct(
        "soil_temperature/recent",
        "tageswerte_EB_{}_akt.zip",
        {
            "V_TE002M": ("soil_temp_2cm", 1),
            "V_TE005M": ("soil_temp_5cm", 1),
            "V_TE010M": ("soil_temp_10cm", 1),
        },
    ),
}

# DWD weather code to HA condition mapping
DWD_WW_TO_HA: dict[int, str] = {}
for _range, _cond in [
    ((0, 2), "sunny"),
    ((3, 8), "partlycloudy"),
    ((9, 12), "fog"),
    ((13, 13), "lightning"),
    ((14, 16), "rainy"),
    ((17, 17), "lightning"),
    ((18, 18), "windy"),
    ((20, 21), "rainy"),
    ((22, 22), "snowy"),
    ((23, 23), "snowy-rainy"),
    ((24, 25), "rainy"),
    ((26, 26), "snowy"),
    ((27, 27), "hail"),
    ((28, 28), "fog"),
    ((29, 29), "lightning"),
    ((36, 39), "snowy"),
    ((40, 49), "fog"),
    ((50, 59), "rainy"),
    ((60, 63), "rainy"),
    ((64, 65), "pouring"),
    ((66, 67), "rainy"),
    ((68, 69), "snowy-rainy"),
    ((70, 79), "snowy"),
    ((80, 81), "rainy"),
    ((82, 82), "pouring"),
    ((83, 84), "snowy-rainy"),
    ((85, 86), "snowy"),
    ((87, 90), "hail"),
    ((91, 99), "lightning-rainy"),
]:
    for _code in range(_range[0], _range[1] + 1):
        DWD_WW_TO_HA[_code] = _cond

# NOTE: no string keys here — this map is int-keyed and only ever read through
# int(code). "exceptional" is produced by condition_from_dwd_ww() for unknown
# codes and must not be inserted into the lookup table.

# DWD WW code to human-readable English text
# Based on WMO code table 4677 (present weather)
WW_CODE_TO_TEXT = {
    0: "Clear sky",
    1: "Clouds dissolving",
    2: "Sky unchanged",
    3: "Clouds forming",
    4: "Smoke haze",
    5: "Haze",
    6: "Widespread dust",
    7: "Dust raised by wind",
    8: "Dust whirls",
    9: "Duststorm within sight",
    10: "Mist",
    11: "Shallow fog patches",
    12: "Continuous shallow fog",
    13: "Lightning visible",
    14: "Precipitation within sight",
    15: "Distant precipitation",
    16: "Nearby precipitation",
    17: "Thunderstorm without rain",
    18: "Squalls",
    19: "Funnel clouds",
    20: "Recent drizzle",
    21: "Recent rain",
    22: "Recent snow",
    23: "Recent rain and snow",
    24: "Recent freezing drizzle",
    25: "Recent rain showers",
    26: "Recent snow showers",
    27: "Recent hail showers",
    28: "Recent fog",
    29: "Recent thunderstorm",
    30: "Slight duststorm",
    31: "Severe duststorm",
    32: "Slight sandstorm",
    33: "Severe sandstorm",
    34: "Slight drifting snow",
    35: "Severe drifting snow",
    36: "Slight blowing snow",
    37: "Severe blowing snow",
    38: "Slight blowing dust",
    39: "Severe blowing dust",
    40: "Fog at distance",
    41: "Fog in patches",
    42: "Fog thinning, sky visible",
    43: "Fog thinning, sky hidden",
    44: "Fog, sky visible",
    45: "Fog, sky hidden",
    46: "Fog thickening, sky visible",
    47: "Fog thickening, sky hidden",
    48: "Fog with rime, sky visible",
    49: "Fog with rime, sky hidden",
    50: "Slight drizzle",
    51: "Moderate drizzle",
    52: "Heavy drizzle",
    53: "Slight freezing drizzle",
    54: "Moderate freezing drizzle",
    55: "Heavy freezing drizzle",
    56: "Slight freezing rain",
    57: "Moderate freezing rain",
    58: "Slight rain and drizzle",
    59: "Moderate rain and drizzle",
    60: "Slight rain",
    61: "Moderate rain",
    62: "Heavy rain",
    63: "Slight freezing rain",
    64: "Moderate freezing rain",
    65: "Heavy freezing rain",
    66: "Slight freezing rain",
    67: "Moderate freezing rain",
    68: "Slight rain and snow",
    69: "Moderate rain and snow",
    70: "Slight snowfall",
    71: "Moderate snowfall",
    72: "Heavy snowfall",
    73: "Slight snow grains",
    74: "Moderate snow grains",
    75: "Heavy snow grains",
    76: "Diamond dust",
    77: "Snow grains",
    78: "Ice crystals",
    79: "Ice pellets",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Heavy rain showers",
    83: "Slight rain and snow showers",
    84: "Moderate rain and snow showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    87: "Slight snow pellet showers",
    88: "Heavy snow pellet showers",
    89: "Slight hail showers",
    90: "Heavy hail showers",
    91: "Slight rain with thunder",
    92: "Heavy rain with thunder",
    93: "Slight snow with thunder",
    94: "Heavy snow with thunder",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    97: "Heavy thunderstorm",
    98: "Thunderstorm with duststorm",
    99: "Thunderstorm with heavy hail",
}

# DWD Niederschlagsradar GetStyles bands, shared with the Lovelace legend.
# Estimate a band by its midpoint; the open-ended top band has only a lower bound.
with Path(__file__).with_name("radar_bands.json").open(encoding="utf-8") as _bands:
    PRECIP_COLORS = [
        (
            bytes.fromhex(band["color"][1:]),
            (band["min"] + band["max"]) / 2 if band["max"] is not None else band["min"],
        )
        for band in json.load(_bands)
    ]


@lru_cache(maxsize=4096)
def pixel_intensity(r: int, g: int, b: int) -> float | None:
    """Estimate precipitation intensity (mm/h) from a radar pixel RGB value.

    ``lru_cache`` keeps this exact (nearest-colour) search cheap: the DWD ramp
    has ~16 distinct colours, so after warm-up every pixel is a dict hit
    instead of a 16-entry linear scan per frame and location.
    """
    best = 0.1
    min_dist = float("inf")
    for (cr, cg, cb), val in PRECIP_COLORS:
        dist = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
        if dist < min_dist:
            min_dist = dist
            best = val
    # GeoServer also draws a magenta contour. Only rain ramp colors (with
    # a little PNG quantization tolerance) represent a rate.
    return best if min_dist <= 3 * 4**2 else None


def latlon_to_radar_pixel(lat: float, lon: float) -> tuple[int, int]:
    """Convert (lat, lon) to (col, row) in the 1200x900 radar composite image."""
    x = lon * _MERCATOR_X_SCALE
    y = math.log(math.tan(math.pi / 4 + lat * math.pi / 360.0)) * 6378137.0
    col = int((x - _RADAR_X_MIN) / _RADAR_X_SPAN * RADAR_IMG_WIDTH)
    row = int((_RADAR_Y_MAX - y) / _RADAR_Y_SPAN * RADAR_IMG_HEIGHT)
    return max(0, min(col, RADAR_IMG_WIDTH - 1)), max(0, min(row, RADAR_IMG_HEIGHT - 1))


# Open-Meteo WMO weather code to HA condition mapping
# https://open-meteo.com/en/docs#weathervariables
OPEN_METEO_WMO_TO_HA = {
    0: "sunny",
    1: "partlycloudy",
    2: "partlycloudy",
    3: "cloudy",
    45: "fog",
    48: "fog",
    51: "rainy",
    53: "rainy",
    55: "rainy",
    56: "rainy",
    57: "rainy",
    61: "rainy",
    63: "rainy",
    65: "pouring",
    66: "rainy",
    67: "rainy",
    71: "snowy",
    73: "snowy",
    75: "snowy",
    77: "snowy",
    80: "rainy",
    81: "rainy",
    82: "pouring",
    85: "snowy",
    86: "snowy",
    95: "lightning",
    96: "lightning",
    99: "lightning",
}


OPEN_METEO_CODE_TEXT = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snowfall",
    73: "Moderate snowfall",
    75: "Heavy snowfall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def is_daytime_at(
    lat: float | None, lon: float | None, ts: float | None = None
) -> bool:
    """Return True when the sun is above the horizon at (lat, lon, ts)."""
    if lat is None or lon is None:
        return True
    try:
        dt = (
            datetime.fromtimestamp(ts, tz=UTC)
            if ts is not None
            else datetime.now(UTC)
        )
        return elevation(Observer(latitude=lat, longitude=lon), dt) > -0.833
    except Exception:
        return True


def condition_from_openmeteo_wmo(code: int | None) -> str | None:
    """Map Open-Meteo WMO weather code to HA condition string."""
    if code is None or code < 0:
        return None
    return OPEN_METEO_WMO_TO_HA.get(code, "exceptional")


def _apply_day_night(cond: str, is_daytime: bool) -> str:
    if cond == "sunny" and not is_daytime:
        return "clear-night"
    return cond


def resolve_condition(
    dwd_ww: int | None,
    mosmix_ww: int | None,
    openmeteo_wmo: int | None,
    cloud_cover: float | None,
    precipitation: float | None,
    temperature: float | None,
    *,
    is_daytime: bool = True,
) -> str:
    """Resolve HA condition using priority chain.

    1. MOSMIX-S ww (most current, station-specific)
    2. DWD weather_code (WW product)
    3. Open-Meteo WMO weather code (global model, free)
    4. Derived from cloud_cover + precipitation
    5. Temperature fallback
    """
    for code in (mosmix_ww, dwd_ww):
        if code is not None and code >= 0:
            cond = condition_from_dwd_ww(code)
            if cond != "exceptional":
                return _apply_day_night(cond, is_daytime)
    if openmeteo_wmo is not None and openmeteo_wmo >= 0:
        cond = condition_from_openmeteo_wmo(openmeteo_wmo)
        if cond and cond != "exceptional":
            return _apply_day_night(cond, is_daytime)
    if cloud_cover is not None:
        if precipitation and float(precipitation) > 0:
            return "rainy"
        if cloud_cover > 80:
            return "cloudy"
        if cloud_cover > 40:
            return "partlycloudy"
        if cloud_cover <= 40:
            return _apply_day_night("sunny", is_daytime)
    if temperature is not None:
        return _apply_day_night(condition_from_temp(temperature), is_daytime)
    return "exceptional"


def condition_from_dwd_ww(code: int | None) -> str:
    """Map DWD present weather code to HA condition string."""
    if code is None or code < 0:
        return "exceptional"
    return DWD_WW_TO_HA.get(code, "exceptional")


def condition_from_temp(temp: float) -> str:
    """Derive condition from temperature (fallback)."""
    if temp >= 20:
        return "sunny"
    if temp >= 10:
        return "partlycloudy"
    if temp >= 5:
        return "cloudy"
    if temp >= -10:
        return "fog"
    return "exceptional"


def apparent_temperature(temp_c: float, humidity_pct: float, wind_kmh: float) -> float:
    """Calculate apparent (feels-like) temperature using Steadman formula."""
    try:
        if temp_c is None or humidity_pct is None:
            return temp_c
        vapor_pressure = (
            humidity_pct / 100 * 6.105 * math.exp(17.27 * temp_c / (237.7 + temp_c))
        )
        wind = (wind_kmh or 0) / 3.6  # Steadman uses m/s
        return round(temp_c + 0.33 * vapor_pressure - 0.7 * wind - 4.0, 1)
    except (TypeError, ValueError, OverflowError):
        return temp_c


def frames_cache_dir(hass_config_path: str, entry_id: str) -> Path:
    """Return the per-entry cache directory for prefetched radar frames.

    Lives under ``<config>/rainradar/frames/<entry_id>`` — NOT under
    ``.storage/`` which HA treats as internal state storage.
    """
    return Path(hass_config_path) / "rainradar" / "frames" / entry_id


def frames_url_prefix(entry_id: str) -> str:
    """Return the URL prefix under which prefetched frames are served."""
    return f"/rainradar/frames/{entry_id}"


def safe_frame_filename(timestamp: str) -> str:
    """Convert an ISO timestamp to a filesystem-safe PNG filename."""
    return f"{timestamp.replace(':', '-')}.png"


def normalize_entity_list(value: object) -> list[str]:
    """Coerce config-flow option values into a flat list of entity ids."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def location_slug(name: str) -> str:
    """Convert a location name to a consistent entity-friendly slug."""
    return name.lower().replace(" ", "_").replace("-", "_").replace(".", "_")


def _coordinates(attributes) -> tuple[float, float] | tuple[None, None]:
    try:
        lat = float(attributes[CONF_LATITUDE])
        lon = float(attributes[CONF_LONGITUDE])
    except (KeyError, TypeError, ValueError):
        return None, None
    if -90 <= lat <= 90 and -180 <= lon <= 180:
        return lat, lon
    return None, None


def resolve_location_specs(
    hass, entry, *, include_unavailable: bool = False
) -> list[LocationSpec]:
    """Resolve configured zones/trackers to LocationSpec list."""
    location_specs: list[LocationSpec] = []

    for loc in entry.options.get(CONF_LOCATIONS, []):
        if not isinstance(loc, dict):
            continue
        lat, lon = _coordinates(loc)
        name = loc.get(CONF_NAME, "unknown")
        if lat is not None and lon is not None and isinstance(name, str):
            location_specs.append(
                LocationSpec(
                    f"loc::{name}", name, "manual", lat, lon, location_slug(name)
                )
            )

    zones = normalize_entity_list(entry.options.get(CONF_ZONES))
    trackers = normalize_entity_list(entry.options.get(CONF_DEVICE_TRACKERS))
    if not trackers:
        trackers = normalize_entity_list(entry.options.get(CONF_DEVICE_TRACKER))
    for kind, entities in (("zone", zones), ("tracker", trackers)):
        for entity_id in dict.fromkeys(entities):
            state = hass.states.get(entity_id)
            attrs = state.attributes if state else {}
            lat, lon = (
                _coordinates(attrs)
                if state and state.state not in {"unavailable", "unknown"}
                else (None, None)
            )
            if (lat is None or lon is None) and not include_unavailable:
                continue
            location_specs.append(
                LocationSpec(
                    f"{kind}::{entity_id}",
                    attrs.get("friendly_name", entity_id),
                    entity_id,
                    lat,
                    lon,
                    location_slug(entity_id),
                )
            )
    return location_specs


def mercator_bbox(
    lon_min: float, lat_min: float, lon_max: float, lat_max: float
) -> str:
    """Project a lon/lat bbox to Web Mercator (EPSG:3857) meters for WMS 1.1.1."""
    x_min = lon_min * 20037508.342789244 / 180.0
    x_max = lon_max * 20037508.342789244 / 180.0
    y_min = math.log(math.tan(math.pi / 4 + lat_min * math.pi / 360.0)) * 6378137.0
    y_max = math.log(math.tan(math.pi / 4 + lat_max * math.pi / 360.0)) * 6378137.0
    return f"{x_min:.2f},{y_min:.2f},{x_max:.2f},{y_max:.2f}"


RADAR_BBOX_LONLAT = (-2.0, 42.0, 22.0, 60.0)
RADAR_BBOX_MERCATOR = mercator_bbox(*RADAR_BBOX_LONLAT)

# Pre-projected radar bbox corners. latlon_to_radar_pixel() is called for every
# location on every update, so recomputing the four log/tan constants each time
# was pure waste.
_MERCATOR_X_SCALE = 20037508.342789244 / 180.0
_RADAR_X_MIN = RADAR_BBOX_LONLAT[0] * _MERCATOR_X_SCALE
_RADAR_X_MAX = RADAR_BBOX_LONLAT[2] * _MERCATOR_X_SCALE
_RADAR_Y_MIN = (
    math.log(math.tan(math.pi / 4 + RADAR_BBOX_LONLAT[1] * math.pi / 360.0))
    * 6378137.0
)
_RADAR_Y_MAX = (
    math.log(math.tan(math.pi / 4 + RADAR_BBOX_LONLAT[3] * math.pi / 360.0))
    * 6378137.0
)
_RADAR_X_SPAN = _RADAR_X_MAX - _RADAR_X_MIN
_RADAR_Y_SPAN = _RADAR_Y_MAX - _RADAR_Y_MIN

GERMANY_BBOX_LONLAT = (5.0, 46.5, 16.0, 56.0)
RADAR_IMG_WIDTH = 1200
RADAR_IMG_HEIGHT = 900

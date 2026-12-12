"""Provider units, local forecast dates and same-grid revisions."""
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.rainradar.const import (
    CDC_10MIN_PRODUCTS,
    CDC_DAILY_PRODUCTS,
    CDC_HOURLY_PRODUCTS,
    DOMAIN,
)
from custom_components.rainradar.openmeteo import fetch_openmeteo_weather, uv_at_time
from custom_components.rainradar.weather import RainradarWeatherEntity
from custom_components.rainradar.weather_coordinator import WeatherDataCoordinator
from tests.test_fixes import _zip_with_text
from tests.test_uv import _FakeSession


@pytest.mark.parametrize(("product", "header", "values", "expected"), [
    (CDC_10MIN_PRODUCTS["RR"], "RWS_10", "0.5", {"precipitation": 3.0}),
    (CDC_10MIN_PRODUCTS["SO"], "GS_10", "12", {"solar_radiation": 200}),
    (CDC_10MIN_PRODUCTS["FF"], "FF_10;DD_10", "5;270", {"wind_speed": 18, "wind_direction": 270}),
    (CDC_HOURLY_PRODUCTS["TD"], "TT;TD", " 3.8;2.7", {"dew_point": 2.7}),
    (CDC_HOURLY_PRODUCTS["N"], "V_N_I; V_N", "P;7", {"cloud_cover": 87.5}),
    (CDC_HOURLY_PRODUCTS["N"], "V_N", "9", {}),
    (CDC_HOURLY_PRODUCTS["VV"], "V_VV_I;V_VV", "I;34550", {"visibility": 34.6}),
    (CDC_DAILY_PRODUCTS["EB"], "V_TE002M;V_TE005M", "-999;5.7", {"soil_temp_5cm": 5.7}),
])
def test_real_cdc_columns(product, header, values, expected):
    raw = _zip_with_text("produkt_test.txt", f"STATIONS_ID;{header};eor\n00433;{values};eor\n")
    assert WeatherDataCoordinator._parse_observation(raw, product) == expected


@pytest.mark.parametrize("month", [1, 7])
async def test_openmeteo_local_midnight_and_kmh(month, freezer):
    zone = ZoneInfo("Europe/Berlin")
    midnight = datetime(2026, month, 4, tzinfo=zone).timestamp()
    freezer.move_to(datetime.fromtimestamp(midnight + 1800, UTC))
    payload = {"timezone": "Europe/Berlin", "current": {
        "wind_speed_10m": 18, "wind_gusts_10m": 36, "precipitation": 0.5, "rain": 0.25,
        "snowfall": 0.05, "interval": 900, "weather_code": 3},
        "hourly": {"time": [midnight], "wind_speed_10m": [18], "snow_depth": [0.036], "weather_code": [80]},
        "daily": {"time": [midnight], "uv_index_max": [6], "wind_speed_10m_max": [36], "weather_code": [3]}}
    session = _FakeSession(payload)
    data = await fetch_openmeteo_weather(session, 52, 13)
    assert "timeformat=unixtime" in session.url and "wind_speed_unit=kmh" in session.url
    assert (data["wind_speed"], data["wind_gust"], data["rain_rate"], data["snow_rate"], data["precipitation"]) == (18, 36, 1, 2, 2)
    assert data["hourly"][0] == {"ts": midnight, "wind_speed": 18, "snow_depth": 3.6, "weather_code_om": 80}
    assert data["forecast_daily"][0] == {"ts": midnight, "wind_speed": 36, "uv_index": 6, "weather_code_om": 3}
    assert data["uv_index_max"] == 6
    series = [{"ts": midnight - 3600, "uv_index": 10}, {"ts": midnight, "uv_index": 1}]
    assert uv_at_time(series, zone)["uv_index_max"] == 1


async def test_forecast_revisions_preserve_provider_codes_and_local_periods(hass):
    ts = datetime(2026, 7, 4, 22, tzinfo=UTC).timestamp()  # midnight in Berlin
    location = {"latitude": 52.0, "longitude": 13.0, "timezone": "Europe/Berlin", "forecast_hourly": [
        {"ts": ts, "temperature": 12, "weather_code_om": 3, "humidity": 80}]}
    radar = MagicMock(data={"mosmix_by_location": {}, "locations": {"home": {"position": [52.0, 13.0]}}})
    weather = MagicMock(data={"locations": {"home": location}})
    entry = MockConfigEntry(domain=DOMAIN)
    entry.runtime_data = SimpleNamespace(radar_coordinator=radar)
    entity = RainradarWeatherEntity(weather, entry, "home", "Home", "home")
    entity.hass = hass
    entity.async_write_ha_state = MagicMock()
    entity.async_update_listeners = AsyncMock()
    entity._handle_coordinator_update()
    assert (await entity.async_forecast_hourly())[0]["condition"] == "cloudy"
    location["forecast_hourly"] = [{**location["forecast_hourly"][0], "weather_code_om": 80}]
    entity._handle_coordinator_update()
    assert (await entity.async_forecast_hourly())[0]["condition"] == "rainy"
    radar.data["mosmix_by_location"] = {"home": [
        {"ts": ts, "temperature": 8, "temp_max": 17, "weather_code": 85, "precipitation": 1},
        {"ts": ts + 3600, "temperature": 13, "precipitation": 2},
    ]}
    entity._radar_update_listener()
    entity._radar_update_listener()  # unchanged inputs must not push twice
    await hass.async_block_till_done()
    assert entity.async_update_listeners.await_count == 3
    hourly = (await entity.async_forecast_hourly())[0]
    assert (hourly["condition"], hourly["humidity"], hourly["native_temperature"]) == ("snowy", 80, 8)
    daily = (await entity.async_forecast_daily())[0]
    assert daily["datetime"] == datetime.fromtimestamp(ts, UTC).isoformat()
    assert (daily["native_templow"], daily["native_temperature"], daily["native_precipitation"]) == (8, 13, 3)
    assert (await entity.async_forecast_twice_daily())[0]["is_daytime"] is False

    location["latitude"] = 51.0  # Weather has already refreshed at the new coordinates.
    entity._handle_coordinator_update()
    assert (await entity.async_forecast_hourly())[0]["native_temperature"] == 12
    await hass.async_block_till_done()


async def test_old_current_readings_do_not_mask_an_outage(freezer):
    freezer.move_to("2026-12-11T08:00:00Z")
    now = datetime.now(UTC).timestamp()
    payload = {"current": {"time": now - 86400, "temperature_2m": 15},
               "hourly": {"time": [now], "temperature_2m": [2]}}
    data = await fetch_openmeteo_weather(_FakeSession(payload), 52, 13)
    assert data["hourly"] == [{"ts": now, "temperature": 2}]
    assert "temperature" not in data and "current_time" not in data

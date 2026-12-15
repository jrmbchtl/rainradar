"""Comprehensive tests for 0.9.2 bug fixes, translations, and Tier 1/2 features."""

from __future__ import annotations

from datetime import UTC, datetime
import gzip
import json
from pathlib import Path
import time
from unittest.mock import AsyncMock, MagicMock

from homeassistant import config_entries
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.rainradar import dwd_extra, mosmix
from custom_components.rainradar.const import (
    CDC_10MIN_PRODUCTS,
    CDC_DAILY_PRODUCTS,
    CONF_DEVICE_TRACKERS,
    CONF_ENABLE_AIR_QUALITY,
    CONF_ENABLE_FIRE_DANGER,
    CONF_ENABLE_FORECAST,
    CONF_ENABLE_PARTICULATES,
    CONF_ENABLE_POLLEN,
    CONF_ENABLE_THERMAL_STRESS,
    CONF_ENABLE_UV,
    CONF_ENABLE_WARNINGS,
    CONF_SCAN_INTERVAL,
    CONF_ZONES,
    DOMAIN,
    DWD_BIOWETTER_URL,
    DWD_POLLEN_URL,
    DWD_THERMAL_STRESS_URL,
    SENSOR_TYPES,
    LocationSpec,
    is_daytime_at,
    resolve_condition,
)
from custom_components.rainradar.dwd_extra import (
    FIRE_GRASSLAND_STATIONS_URL,
    FIRE_WOODLAND_STATIONS_URL,
    fetch_dwd_fire_danger,
    fetch_dwd_pollen,
    fetch_dwd_thermal_stress,
)
from custom_components.rainradar.openmeteo import (
    fetch_openmeteo_dwd_icon,
    fetch_openmeteo_uv,
    fetch_openmeteo_weather,
)
from custom_components.rainradar.radar_coordinator import RadarDataCoordinator
from custom_components.rainradar.sensor import (
    CORE_SENSORS,
    DEBUG_STATION_SENSORS,
    FIRE_DANGER_SENSOR_KEYS,
    FORECAST_SENSOR_KEYS,
    OPTIONAL_SENSORS,
    PARTICULATE_SENSOR_KEYS,
    POLLEN_SENSOR_KEYS,
    THERMAL_STRESS_SENSOR_KEYS,
)
from custom_components.rainradar.station_mapping import DWDStation
from custom_components.rainradar.warnings import (
    fetch_dwd_warnings,
    format_warning_details,
    normalize_warning_level,
    warning_level_from_warnings,
)
from custom_components.rainradar.weather import RainradarWeatherEntity
from custom_components.rainradar.weather_coordinator import WeatherDataCoordinator
from tests.mosmix_fixtures import build_kml, build_kmz
from tests.test_fixes import _zip_with_text
from tests.test_init import _patch_network
from tests.test_mosmix import _session_with_kmz

ROOT = Path(__file__).parent.parent
COMPONENT_DIR = ROOT / "custom_components" / "rainradar"


class _UrlSession:
    """Fake aiohttp ClientSession routing URLs through a callback."""

    def __init__(self, handler) -> None:
        self._handler = handler
        self.urls: list[str] = []

    def get(self, url: str, **_kwargs):
        self.urls.append(url)
        status, body = self._handler(url)
        resp = MagicMock()
        resp.status = status
        if isinstance(body, bytes):
            resp.read = AsyncMock(return_value=body)
            resp.json = AsyncMock(side_effect=lambda **_kw: json.loads(body.decode("utf-8")))
        else:
            raw = json.dumps(body).encode("utf-8")
            resp.read = AsyncMock(return_value=raw)
            resp.json = AsyncMock(return_value=body)
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=resp)
        ctx.__aexit__ = AsyncMock(return_value=False)
        return ctx


def _key_tree(obj):
    if isinstance(obj, dict):
        return {k: _key_tree(v) for k, v in obj.items()}
    return "leaf"


# ---------------------------------------------------------------------------
# 1. Hassfest manifest & translation invariants
# ---------------------------------------------------------------------------


def test_manifest_hassfest_key_order_and_no_homeassistant_key() -> None:
    manifest = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))
    keys = list(manifest.keys())
    assert "homeassistant" not in manifest
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])


def test_translations_match_strings_cover_all_sensors_and_have_no_urls() -> None:
    strings = json.loads((COMPONENT_DIR / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((COMPONENT_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
    de = json.loads((COMPONENT_DIR / "translations" / "de.json").read_text(encoding="utf-8"))

    assert strings == en
    assert _key_tree(strings) == _key_tree(de)

    for label, raw in (("strings.json", strings), ("en.json", en), ("de.json", de)):
        dumped = json.dumps(raw)
        assert "http://" not in dumped and "https://" not in dumped, f"URL in {label}"

    sensor_tr = strings["entity"]["sensor"]
    expected_sensor_keys = (
        set(CORE_SENSORS)
        | set(OPTIONAL_SENSORS)
        | set(DEBUG_STATION_SENSORS)
        | {
            "radar_frames",
            "stations",
            "weather_health",
            "radar_health",
            "rain_slots",
            "temperature_forecast_4h",
        }
    )
    assert expected_sensor_keys <= set(sensor_tr.keys())

    # Every ENUM sensor's options must be translated in both en and de.
    for key, desc in SENSOR_TYPES.items():
        if desc.get("device_class") == SensorDeviceClass.ENUM:
            options = set(desc["options"])
            assert set(en["entity"]["sensor"][key]["state"].keys()) == options
            assert set(de["entity"]["sensor"][key]["state"].keys()) == options


# ---------------------------------------------------------------------------
# 2. Config/options flow 8-toggle defaults & sensor gating
# ---------------------------------------------------------------------------


async def test_config_and_options_flow_new_toggles_default_off(hass: HomeAssistant) -> None:
    hass.states.async_set("zone.home", "zoning", {"latitude": 52.4, "longitude": 9.7})
    init = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    created = await hass.config_entries.flow.async_configure(
        init["flow_id"],
        {
            CONF_ZONES: ["zone.home"],
            CONF_DEVICE_TRACKERS: [],
            CONF_SCAN_INTERVAL: 600,
        },
    )
    await hass.async_block_till_done()
    assert created["type"] == FlowResultType.CREATE_ENTRY
    opts = created["options"]
    assert opts[CONF_ENABLE_FORECAST] is True
    assert opts[CONF_ENABLE_UV] is True
    assert opts[CONF_ENABLE_WARNINGS] is True
    assert opts[CONF_ENABLE_AIR_QUALITY] is True
    assert opts[CONF_ENABLE_POLLEN] is False
    assert opts[CONF_ENABLE_PARTICULATES] is False
    assert opts[CONF_ENABLE_THERMAL_STRESS] is False
    assert opts[CONF_ENABLE_FIRE_DANGER] is False


async def test_sensor_toggle_gating_for_all_eight_modules(hass: HomeAssistant) -> None:
    hass.states.async_set("zone.home", "zoning", {"latitude": 52.47, "longitude": 9.68})
    default_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=8,
        data={},
        options={
            CONF_ZONES: ["zone.home"],
            CONF_ENABLE_FORECAST: False,
            CONF_ENABLE_UV: True,
            CONF_ENABLE_WARNINGS: True,
            CONF_ENABLE_AIR_QUALITY: True,
            CONF_ENABLE_POLLEN: False,
            CONF_ENABLE_PARTICULATES: False,
            CONF_ENABLE_THERMAL_STRESS: False,
            CONF_ENABLE_FIRE_DANGER: False,
        },
    )
    default_entry.add_to_hass(hass)
    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(default_entry.entry_id)
        await hass.async_block_till_done()
        reg = er.async_get(hass)
        uids_off = {
            e.unique_id
            for e in reg.entities.values()
            if e.config_entry_id == default_entry.entry_id
        }
        for key in (
            FORECAST_SENSOR_KEYS
            | POLLEN_SENSOR_KEYS
            | PARTICULATE_SENSOR_KEYS
            | THERMAL_STRESS_SENSOR_KEYS
            | FIRE_DANGER_SENSOR_KEYS
            | {"temperature_forecast_4h"}
        ):
            assert f"rainradar_{default_entry.entry_id}_zone_home_{key}" not in uids_off

        # Now enable all 4 opt-in toggles + forecast and reload.
        hass.config_entries.async_update_entry(
            default_entry,
            options={
                **default_entry.options,
                CONF_ENABLE_FORECAST: True,
                CONF_ENABLE_POLLEN: True,
                CONF_ENABLE_PARTICULATES: True,
                CONF_ENABLE_THERMAL_STRESS: True,
                CONF_ENABLE_FIRE_DANGER: True,
            },
        )
        await hass.async_block_till_done()
        uids_on = {
            e.unique_id
            for e in reg.entities.values()
            if e.config_entry_id == default_entry.entry_id
        }
        for key in (
            FORECAST_SENSOR_KEYS
            | POLLEN_SENSOR_KEYS
            | PARTICULATE_SENSOR_KEYS
            | THERMAL_STRESS_SENSOR_KEYS
            | FIRE_DANGER_SENSOR_KEYS
            | {"temperature_forecast_4h"}
        ):
            assert f"rainradar_{default_entry.entry_id}_zone_home_{key}" in uids_on
    finally:
        for p in patches.values():
            p.stop()


# ---------------------------------------------------------------------------
# 3. Weather entity fixes (clear-night, hourly templow, _period_summary, icon)
# ---------------------------------------------------------------------------


async def test_weather_clear_night_hourly_no_templow_and_period_summary(
    hass: HomeAssistant,
) -> None:
    night_ts = datetime(2026, 6, 15, 0, 30, tzinfo=UTC).timestamp()  # 02:30 CEST
    noon_ts = datetime(2026, 6, 15, 11, 30, tzinfo=UTC).timestamp()  # 13:30 CEST

    assert is_daytime_at(52.5, 13.4, night_ts) is False
    assert is_daytime_at(52.5, 13.4, noon_ts) is True
    assert (
        resolve_condition(
            dwd_ww=0,
            mosmix_ww=None,
            openmeteo_wmo=None,
            cloud_cover=10.0,
            precipitation=0.0,
            temperature=14.0,
            is_daytime=False,
        )
        == "clear-night"
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        version=8,
        options={CONF_ZONES: ["zone.home"], CONF_ENABLE_FORECAST: True, CONF_ENABLE_UV: False},
    )
    weather_coord = MagicMock(data={"locations": {"zone::zone.home": {
        "latitude": 52.5,
        "longitude": 13.4,
        "temperature": 15.0,
        "condition": "clear-night",
    }}})
    weather_coord.last_update_success = True
    radar_coord = MagicMock(data={
        "locations": {"zone::zone.home": {"position": [52.5, 13.4]}},
        "mosmix_by_location": {
            "zone::zone.home": [
                {
                    "ts": night_ts,
                    "temperature": 12.0,
                    "temp_min": 9.5,  # 12h TN from MOSMIX must NOT leak onto hourly
                    "cloud_cover": 5.0,
                    "precipitation": 0.0,
                    "weather_code": 0,
                },
                {
                    "ts": noon_ts,
                    "temperature": 23.0,
                    "temp_min": 11.0,
                    "cloud_cover": 85.0,
                    "precipitation": 4.2,
                    "weather_code": 95,  # thunderstorm in afternoon
                },
            ]
        },
    })
    entry.runtime_data = MagicMock(radar_coordinator=radar_coord, weather_coordinator=weather_coord)
    entity = RainradarWeatherEntity(
        weather_coord, entry, "zone::zone.home", "Home", "zone_home"
    )
    entity.hass = hass

    # RainradarWeatherEntity must not override WeatherEntity.icon with a partial map.
    assert "icon" not in RainradarWeatherEntity.__dict__
    assert entity.condition == "clear-night"

    hourly = await entity.async_forecast_hourly()
    assert hourly is not None and len(hourly) == 2
    assert "native_templow" not in hourly[0]
    assert hourly[0]["condition"] == "clear-night"
    assert hourly[1]["condition"] == "lightning-rainy"

    daily = await entity.async_forecast_daily()
    assert daily is not None and len(daily) == 1
    assert daily[0]["native_temperature"] == 23.0
    assert daily[0]["native_templow"] == 12.0
    # Representative severity picks thunderstorm (95) rather than hours[0] clear (0).
    assert daily[0]["condition"] == "lightning-rainy"


# ---------------------------------------------------------------------------
# 4. DWD WarnWetter V16 gzip, binnenSee, heat levels 50/51, rich details
# ---------------------------------------------------------------------------


async def test_warnings_gzip_binnensee_heat_levels_and_details() -> None:
    poly = [52.3, 9.5, 52.3, 9.9, 52.6, 9.9, 52.6, 9.5]
    v16_payload = {
        "time": 1750000000000,
        "warnings": {
            "103241000": [
                {
                    "warnId": "w-storm",
                    "type": 1,
                    "level": 3,
                    "event": "STURMBÖEN",
                    "headLine": "Amtliche UNWETTERWARNUNG vor STURMBÖEN",
                    "description": "Böen bis 100 km/h.",
                    "instruction": "Fenster schließen.",
                    "start": 1750000000000,
                    "end": 1750007200000,
                    "altitudeStart": 200,
                    "altitudeEnd": None,
                    "regions": [{"polygon": poly}],
                }
            ]
        },
        "vorabInformation": [
            {
                "warnId": "w-heat",
                "level": 51,
                "event": "EXTREME HITZE",
                "headLine": "Vorabinformation EXTREME HITZE",
                "regions": [{"polygon": poly}],
            }
        ],
        "binnenSee": {
            "lake-1": {
                "warnId": "w-lake",
                "level": 50,
                "event": "STARKWIND",
                "headLine": "Binnenseewarnung",
                "regions": [{"polygon": poly}],
            }
        },
    }
    gz_bytes = gzip.compress(
        ("warnWetter.loadWarnings(" + json.dumps(v16_payload) + ");").encode("utf-8")
    )
    session = _UrlSession(lambda _url: (200, gz_bytes))
    parsed = await fetch_dwd_warnings(session)

    assert parsed is not None and len(parsed) == 3
    by_id = {w["warnId"]: w for w in parsed}
    assert by_id["w-heat"]["isVorabinfo"] is True
    assert by_id["w-lake"]["isLake"] is True
    assert normalize_warning_level(50) == 2
    assert normalize_warning_level(51) == 4
    assert warning_level_from_warnings(parsed) == 4

    details = format_warning_details(parsed)
    assert details[0]["warn_id"] == "w-heat"
    assert details[0]["level"] == 4
    assert details[0]["raw_level"] == 51
    storm_det = next(d for d in details if d["warn_id"] == "w-storm")
    assert storm_det["event"] == "STURMBÖEN"
    assert storm_det["instruction"] == "Fenster schließen."
    assert storm_det["altitude_start"] == 200
    assert storm_det["start"].endswith("+00:00")


# ---------------------------------------------------------------------------
# 5. DWD CDC daily KL / 10-min RR fields & station product gating
# ---------------------------------------------------------------------------


async def test_cdc_kl_and_rr_extra_fields_and_station_product_filter(
    hass: HomeAssistant,
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, version=8, options={CONF_ZONES: ["zone.home"]})
    tu_only = DWDStation("01001", "TU-Only", 52.4, 9.7, products={"TU", "cdc:10m_TU"})
    legacy_station = DWDStation("01002", "Legacy", 52.4, 9.7, products={"TU"})
    coord = WeatherDataCoordinator(hass, entry, stations=[tu_only, legacy_station])

    assert coord._station_supports_cdc("01001", "10m_TU") is True
    assert coord._station_supports_cdc("01001", "10m_SO") is False
    assert coord._station_supports_cdc("01002", "10m_SO") is True

    kl_zip = _zip_with_text(
        "produkt_klima_tag_01001.txt",
        "STATIONS_ID;MESS_DATUM;RSK;SHK_TAG;FX\n"
        "01001;20261215; 12.4 ; 8 ; 15.0 ;eor\n",
    )
    rr_zip = _zip_with_text(
        "produkt_zehn_min_rr_01001.txt",
        "STATIONS_ID;MESS_DATUM;RWS_10;RWS_DAU_10;RWS_IND_10\n"
        "01001;202612151200; 0.5 ; 7 ; 1 ;eor\n",
    )
    kl_data = WeatherDataCoordinator._parse_observation(kl_zip, CDC_DAILY_PRODUCTS["KL"])
    rr_data = WeatherDataCoordinator._parse_observation(rr_zip, CDC_10MIN_PRODUCTS["RR"])
    kl_data.pop("observed_at", None)
    rr_data.pop("observed_at", None)

    assert kl_data == {
        "rain_24h_cdc": 12.4,
        "snow_depth": 8.0,
        "wind_gust_daily_max": 54.0,
    }
    assert rr_data == {
        "precipitation": 3.0,
        "precip_duration_10m": 7.0,
        "precip_indicator_10m": 1.0,
    }


# ---------------------------------------------------------------------------
# 6. MOSMIX-S new elements, Rd02 drop, MOSMIX-L single-station & 4h temp merge
# ---------------------------------------------------------------------------


async def test_mosmix_s_new_fields_mosmix_l_merge_and_4h_temp_forecast(
    hass: HomeAssistant,
) -> None:
    mosmix._kml_cache.clear()
    mosmix._mosmix_l_cache.clear()

    s_kml = build_kml(
        {
            "10338": {
                "TTT": "280.15 282.15",
                "T5cm": "275.15 276.15",
                "wwM": "25 10",
                "FX1": "- 12.0",
                "FX3": "10.0 14.0",
                "FXh25": "40 50",
                "FXh40": "10 15",
                "FXh55": "1 2",
                "R602": "65 70",
                "R650": "5 10",
                "Rd02": "99 99",  # 24h Rd02 must be ignored
            }
        }
    )
    s_fc = (await mosmix.fetch_mosmix_forecasts(_session_with_kmz(build_kmz(s_kml)), {"10338"}))[
        "10338"
    ]
    assert "precip_probability" not in s_fc[0]
    assert s_fc[0]["surface_temp_5cm"] == pytest.approx(2.0, abs=0.1)
    assert s_fc[0]["fog_probability"] == 25.0
    # FX1 missing on step 0 -> FX3 fallback (10 m/s = 36 km/h); step 1 keeps FX1 (12 m/s = 43.2 km/h).
    assert s_fc[0]["wind_gust"] == pytest.approx(36.0, abs=0.1)
    assert s_fc[1]["wind_gust"] == pytest.approx(43.2, abs=0.1)
    assert s_fc[0]["wind_gust_prob_25kt"] == 40.0
    assert s_fc[0]["precip_prob_6h"] == 65.0
    assert s_fc[0]["heavy_precip_prob_6h"] == 5.0

    l_kml = build_kml(
        {
            "10338": {
                "R101": "55 80",
                "wwT": "15 30",
                "wwF": "0 5",
                "wwS": "10 20",
                "VV10": "20 10",
                "DRR1": "1800 3600",
                "TG": "272.15 -",
            }
        }
    )
    l_fc = await mosmix.fetch_mosmix_l_forecast(_session_with_kmz(build_kmz(l_kml)), "10338")
    assert l_fc is not None
    merged = mosmix.merge_mosmix_series(s_fc, l_fc)
    assert merged[0]["precip_probability"] == 55.0
    assert merged[0]["thunderstorm_probability"] == 15.0
    assert merged[0]["freezing_rain_probability"] == 0.0
    assert merged[0]["solid_precip_probability"] == 10.0
    assert merged[0]["low_visibility_probability"] == 20.0
    assert merged[0]["precip_duration_1h"] == 30.0
    assert merged[0]["min_surface_temp_12h"] == pytest.approx(-1.0, abs=0.1)

    # 4h temperature forecast overlays MOSMIX over Open-Meteo via _async_update_data.
    hass.states.async_set("zone.home", "zoning", {"latitude": 52.47, "longitude": 9.68})
    entry = MockConfigEntry(domain=DOMAIN, version=8, options={CONF_ZONES: ["zone.home"]})
    now_ts = float(int(time.time()))
    base_hour = float(int(now_ts) // 3600 * 3600)
    weather_coord = MagicMock(
        last_update_success=True,
        data={
            "locations": {
                "zone::zone.home": {
                    "latitude": 52.47,
                    "longitude": 9.68,
                    "forecast_hourly": [
                        {"ts": base_hour + h * 3600, "temperature": 6.0}
                        for h in range(7)
                    ],
                }
            }
        },
    )
    radar = RadarDataCoordinator(hass, entry)
    entry.runtime_data = MagicMock(weather_coordinator=weather_coord, radar_coordinator=radar)
    radar._mosmix_hydrated = True
    radar._mosmix_positions = {"zone::zone.home": [52.47, 9.68]}
    radar._last_fetch["mosmix"] = now_ts
    radar._mosmix_checked_at = now_ts
    radar._cached_mosmix = {
        "zone::zone.home": [
            {"ts": base_hour + h * 3600, "temperature": 12.0 + 2.0 * h}
            for h in range(7)
        ]
    }
    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        radar_data = await radar._async_update_data()
    finally:
        for p in patches.values():
            p.stop()
    points = radar_data["locations"]["zone::zone.home"]["temperature_forecast_4h"]
    assert len(points) == 16
    assert points[0]["temperature"] >= 12.0
    assert points[-1]["temperature"] > 16.0


# ---------------------------------------------------------------------------
# 7. Open-Meteo hourly snow_rate*10, unified air-quality/pollen & DWD ICON
# ---------------------------------------------------------------------------


async def test_openmeteo_hourly_snow_unified_aq_and_dwd_icon(hass: HomeAssistant) -> None:
    raw_now = datetime.now(UTC)
    now = raw_now.replace(minute=(raw_now.minute // 15) * 15, second=0, microsecond=0)
    ts_now = int(now.timestamp())

    om_session = _UrlSession(
        lambda _url: (
            200,
            {
                "timezone": "Europe/Berlin",
                "current": {"temperature_2m": -1.0, "interval": 3600, "snowfall": 0.4},
                "hourly": {
                    "time": [ts_now],
                    "temperature_2m": [-1.0],
                    "snowfall": [0.4],  # 0.4 cm == 4.0 mm
                },
                "daily": {"time": [ts_now]},
            },
        )
    )
    weather = await fetch_openmeteo_weather(om_session, 52.47, 9.68)
    assert weather is not None
    assert weather["snow_rate"] == pytest.approx(4.0)
    assert weather["hourly"][0]["snow_rate"] == pytest.approx(4.0)

    aq_session = _UrlSession(
        lambda _url: (
            200,
            {
                "timezone": "UTC",
                "current": {
                    "european_aqi": 28,
                    "us_aqi": 42,
                    "ozone": 61.5,
                    "pm2_5": 7.2,
                    "pm10": 14.1,
                    "nitrogen_dioxide": 9.4,
                    "sulphur_dioxide": 1.3,
                    "carbon_monoxide": 180.0,
                    "ammonia": 2.1,
                    "dust": 5.0,
                    "aerosol_optical_depth": 0.14,
                    "alder_pollen": 0.0,
                    "birch_pollen": 48.5,
                    "grass_pollen": 12.0,
                    "mugwort_pollen": 0.0,
                    "olive_pollen": 0.0,
                    "ragweed_pollen": 1.0,
                },
                "hourly": {
                    "time": [ts_now],
                    "uv_index": [3.6],
                    "uv_index_clear_sky": [4.4],
                },
            },
        )
    )
    uv_aq = await fetch_openmeteo_uv(aq_session, 52.47, 9.68)
    assert uv_aq is not None
    assert uv_aq["uv_index"] == 3.6
    aq_cur = uv_aq["air_quality_current"]
    assert aq_cur["aqi_european"] == 28
    assert aq_cur["ozone"] == 61.5
    assert aq_cur["dust"] == 5.0
    assert aq_cur["birch_pollen"] == 48.5

    icon_session = _UrlSession(
        lambda _url: (
            200,
            {
                "minutely_15": {
                    "time": [ts_now],
                    "shortwave_radiation": [510.0],
                    "direct_normal_irradiance": [640.0],
                    "diffuse_radiation": [130.0],
                    "precipitation": [0.5],  # 0.5 mm / 15 min -> 2.0 mm/h
                    "snowfall": [0.0],
                    "cape": [420.0],
                    "lightning_potential": [18.5],
                    "freezing_level_height": [2450.0],
                },
            },
        )
    )
    icon_data = await fetch_openmeteo_dwd_icon(icon_session, 52.47, 9.68)
    assert icon_data is not None
    assert len(icon_data["icon_minutely_15"]) == 1
    assert {k: v for k, v in icon_data.items() if k != "icon_minutely_15"} == {
        "solar_radiation": 510.0,
        "direct_normal_irradiance": 640.0,
        "diffuse_radiation": 130.0,
        "precipitation_icon": 2.0,
        "snow_rate_icon": 0.0,
        "cape": 420.0,
        "lightning_potential": 18.5,
        "freezing_level_height": 2450.0,
    }


# ---------------------------------------------------------------------------
# 8. DWD pollen, thermal stress / biowetter & fire danger + end-to-end sensors
# ---------------------------------------------------------------------------


async def test_dwd_pollen_thermal_stress_and_fire_danger_parsers() -> None:
    dwd_extra._wfs_zone_cache.clear()
    loc = LocationSpec("zone::zone.home", "Home", "zone.home", 52.37, 9.73, "zone_home")

    pollen_payload = {
        "content": [
            {
                "region_id": 30,
                "region_name": "Niedersachsen und Bremen",
                "partregion_id": 32,
                "partregion_name": "Östl. Niedersachsen",
                "Pollen": {
                    "Birke": {"today": "2", "tomorrow": "2-3", "dayafter_to": "1"},
                    "Graeser": {"today": "1-2", "tomorrow": "1", "dayafter_to": "0-1"},
                    "Erle": {"today": "0", "tomorrow": "0", "dayafter_to": "0"},
                },
            }
        ]
    }
    gt_payload = {
        "content": [
            {
                "city": "Hannover",
                "forecast": {
                    "today_03MEZ": "keine Wärmebelastung",
                    "today_09MEZ": "schwache Wärmebelastung",
                    "today_15MEZ": "starke Wärmebelastung",
                    "today_21MEZ": "mäßige Wärmebelastung",
                },
            }
        ]
    }
    bio_payload = {
        "zone": [
            {
                "id": "D",
                "name": "Östliches Niedersachsen",
                "today_morning": {
                    "effect": [
                        {"name": "Thermische Belastung", "value": "starke Wärmebelastung"},
                        {"name": "Herz-Kreislauf", "value": "deutlicher Einfluss"},
                    ],
                    "recomms": [{"name": "Allgemein", "value": "Viel trinken"}],
                },
                "today_afternoon": {
                    "effect": [
                        {"name": "Thermische Belastung", "value": "starke Wärmebelastung"}
                    ],
                    "recomms": [],
                },
            }
        ]
    }
    station_list = (
        "Stations_id;Stationshoehe;Geogr.Breite;Geogr.Laenge;Stationsname;Bundesland\n"
        "01975;55;52.4644;9.6779;Hannover;NI\n"
    ).encode("latin-1")
    wbi_csv_gz = gzip.compress(
        (
            "Termin;wbi_0;wbi_1;wbi_2;wbi_3;wbi_4\n"
            "2026-07-15;4;5;3;2;2\n"
        ).encode("latin-1")
    )
    glfi_csv_gz = gzip.compress(
        (
            "Termin;glfi_0;glfi_1;glfi_2\n"
            "2026-07-15;3;4;2\n"
        ).encode("latin-1")
    )

    def _route(url: str):
        if url == DWD_POLLEN_URL:
            return 200, pollen_payload
        if "Pollenfluggebiete" in url:
            return 200, {"features": [{"properties": {"GF": 32}}]}
        if url == DWD_THERMAL_STRESS_URL:
            return 200, gt_payload
        if url == DWD_BIOWETTER_URL:
            return 200, bio_payload
        if "Biowettergebiete" in url:
            return 200, {"features": [{"properties": {"GF": 4}}]}
        if url in (FIRE_WOODLAND_STATIONS_URL, FIRE_GRASSLAND_STATIONS_URL):
            return 200, station_list
        if "woodland_forecast_recent_1975" in url:
            return 200, wbi_csv_gz
        if "grassland_forecast_recent_1975" in url:
            return 200, glfi_csv_gz
        return 404, {}

    session = _UrlSession(_route)
    pollen = await fetch_dwd_pollen(session, [loc])
    assert pollen[loc.loc_key]["pollen_risk"] == "moderate_high"
    assert pollen[loc.loc_key]["pollen_details"]["dominant_pollen"] == ["birch"]
    assert pollen[loc.loc_key]["pollen_details"]["species"]["birch"]["tomorrow"] == "high"

    thermal = await fetch_dwd_thermal_stress(session, [loc])
    assert thermal[loc.loc_key]["thermal_stress"] in {"none", "slight", "moderate", "strong"}
    assert thermal[loc.loc_key]["thermal_stress_details"]["today_max"] == "strong"
    assert thermal[loc.loc_key]["thermal_stress_details"]["biowetter_zone"] == "D"

    w_stations: list[DWDStation] = []
    g_stations: list[DWDStation] = []
    fire = await fetch_dwd_fire_danger(session, [loc], w_stations, g_stations)
    assert fire[loc.loc_key]["forest_fire_danger"] == 4
    assert fire[loc.loc_key]["forest_fire_details"]["forecast_days"] == [4, 5, 3, 2, 2]
    assert fire[loc.loc_key]["grassland_fire_danger"] == 3


async def test_sensor_states_attributes_and_radar_availability_end_to_end(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set("zone.home", "zoning", {"latitude": 52.47, "longitude": 9.68})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=8,
        data={},
        options={
            CONF_ZONES: ["zone.home"],
            CONF_ENABLE_FORECAST: True,
            CONF_ENABLE_UV: True,
            CONF_ENABLE_WARNINGS: True,
            CONF_ENABLE_AIR_QUALITY: True,
            CONF_ENABLE_POLLEN: True,
            CONF_ENABLE_PARTICULATES: True,
            CONF_ENABLE_THERMAL_STRESS: True,
            CONF_ENABLE_FIRE_DANGER: True,
        },
    )
    entry.add_to_hass(hass)
    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        reg = er.async_get(hass)
        radar = entry.runtime_data.radar_coordinator
        radar.async_set_updated_data(
            {
                **(radar.data or {}),
                "locations": {
                    "zone::zone.home": {
                        "rain_2h_total": 1.2,
                        "rain_slots": [{"start": "12:00", "end": "12:15"}],
                        "temperature_forecast_4h": [{"time": 1, "temperature": 14.5}],
                        "precip_probability": 70.0,
                        "precip_prob_6h": 80.0,
                        "surface_temp_5cm": 3.5,
                        "min_surface_temp_12h": 0.5,
                        "thunderstorm_probability": 25.0,
                        "warning_level": 3,
                        "warning_count": 1,
                        "warning_headline": "Sturmböen",
                        "warning_top": {"event": "STURMBÖEN", "instruction": "Drinnen bleiben"},
                        "warnings": [{"warn_id": "w1", "event": "STURMBÖEN"}],
                        "aqi_european": 22,
                        "aqi_us": 35,
                        "ozone": 58.0,
                        "pm2_5": 6.4,
                        "dust": 4.1,
                        "pollen_risk": "moderate_high",
                        "pollen_details": {
                            "region_name": "Niedersachsen",
                            "dominant_pollen": ["birch"],
                            "species": {"birch": {"today": "moderate_high"}},
                        },
                        "birch_pollen": 55.0,
                        "thermal_stress": "strong",
                        "thermal_stress_details": {
                            "reference_city": "Hannover",
                            "today_max": "strong",
                            "effects": {"Herz-Kreislauf": "deutlich"},
                        },
                        "forest_fire_danger": 4,
                        "forest_fire_details": {
                            "fire_station_name": "Hannover",
                            "forecast_days": [4, 5],
                        },
                        "grassland_fire_danger": 3,
                    }
                },
            }
        )
        await hass.async_block_till_done()

        def _state(key: str):
            uid = f"rainradar_{entry.entry_id}_zone_home_{key}"
            eid = reg.async_get_entity_id("sensor", DOMAIN, uid)
            assert eid, f"missing sensor {key}"
            return hass.states.get(eid)

        assert _state("precip_probability").state == "70.0"
        assert _state("precip_probability").attributes["precip_prob_6h"] == 80.0
        assert _state("surface_temp_5cm").state == "3.5"
        assert _state("surface_temp_5cm").attributes["min_surface_temp_12h"] == 0.5
        assert _state("warning_level").state == "3"
        assert _state("warning_level").attributes["event"] == "STURMBÖEN"
        assert _state("air_quality").state == "22"
        assert _state("pm2_5").state == "6.4"
        assert _state("dust").state == "4.1"
        assert _state("pollen_risk").state == "moderate_high"
        assert _state("pollen_risk").attributes["dominant_pollen"] == ["birch"]
        assert _state("birch_pollen").state == "55.0"
        assert _state("thermal_stress").state == "strong"
        assert _state("thermal_stress").attributes["today_max"] == "strong"
        assert _state("forest_fire_danger").state == "4"
        assert _state("forest_fire_danger").attributes["fire_station_name"] == "Hannover"
        assert _state("grassland_fire_danger").state == "3"

        # Rain slots & 4h temp forecast must become unavailable if radar update fails.
        radar.last_update_success = False
        radar.async_update_listeners()
        await hass.async_block_till_done()
        assert _state("rain_slots").state == "unavailable"
        assert _state("temperature_forecast_4h").state == "unavailable"
    finally:
        for p in patches.values():
            p.stop()

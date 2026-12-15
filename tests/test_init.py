"""Integration setup / unload / migration tests.

These are regression tests for the two worst historical bugs:
- unload calling a nonexistent ``async_close`` (crash on every unload/reload)
- ``async_migrate_entry`` living on the config flow class where HA never
  resolves it (v1 entries could not migrate)
"""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.rainradar.const import DOMAIN
from tests.conftest import make_station

STATIONS = [
    make_station("01001", 53.63, 10.00, "Hamburg"),
    make_station("01975", 52.47, 9.68, "Hannover"),
]


def _patch_network():
    """Patch all outbound coordinator fetches with static data."""
    async def _fetch_stations(session):
        return STATIONS

    async def _fetch_obs(self, station_id):
        return {"temperature": 12.5, "humidity": 71.0}

    async def _fetch_daily(self, station_id):
        return {"pressure": 1013.0}

    async def _fetch_om(session, lat, lon):
        return None

    async def _fetch_frames(self):
        return {"past": [], "nowcast": []}

    async def _noop_data(*args, **kwargs):
        return {}

    return {
        "fetch_stations": patch(
            "custom_components.rainradar.weather_coordinator.fetch_stations",
            new=_fetch_stations,
        ),
        "fetch_obs": patch(
            "custom_components.rainradar.weather_coordinator.WeatherDataCoordinator._fetch_obs",
            new=_fetch_obs,
        ),
        "fetch_daily": patch(
            "custom_components.rainradar.weather_coordinator.WeatherDataCoordinator._fetch_daily_data",
            new=_fetch_daily,
        ),
        "fetch_om": patch(
            "custom_components.rainradar.weather_coordinator.fetch_openmeteo_weather",
            new=_fetch_om,
        ),
        "fetch_uv": patch(
            "custom_components.rainradar.weather_coordinator.fetch_openmeteo_uv",
            new=_fetch_om,
        ),
        "fetch_dwd_icon": patch(
            "custom_components.rainradar.weather_coordinator.fetch_openmeteo_dwd_icon",
            new=_fetch_om,
        ),
        "mosmix": patch(
            "custom_components.rainradar.radar_coordinator.fetch_mosmix_run",
            new=AsyncMock(return_value=None),
        ),
        "mosmix_l": patch(
            "custom_components.rainradar.radar_coordinator.fetch_mosmix_l_forecast",
            new=AsyncMock(return_value=None),
        ),
        "mosmix_stations": patch(
            "custom_components.rainradar.radar_coordinator.fetch_mosmix_stations",
            new=AsyncMock(return_value=[make_station("10338", 52.46, 9.68, "Hannover")]),
        ),
        "frames": patch(
            "custom_components.rainradar.radar_coordinator.RadarDataCoordinator._fetch_radar_frames",
            new=_fetch_frames,
        ),
        "warnings": patch(
            "custom_components.rainradar.radar_coordinator.fetch_dwd_warnings",
            new=AsyncMock(return_value=[]),
        ),
        "aq": patch(
            "custom_components.rainradar.radar_coordinator.fetch_openmeteo_air_quality",
            new=_noop_data,
        ),
        "pollen": patch(
            "custom_components.rainradar.radar_coordinator.fetch_dwd_pollen",
            new=_noop_data,
        ),
        "thermal_stress": patch(
            "custom_components.rainradar.radar_coordinator.fetch_dwd_thermal_stress",
            new=_noop_data,
        ),
        "fire_danger": patch(
            "custom_components.rainradar.radar_coordinator.fetch_dwd_fire_danger",
            new=_noop_data,
        ),
    }


async def test_setup_and_unload_v2_entry(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Setup creates coordinators in runtime_data; unload does not crash."""
    mock_config_entry.add_to_hass(hass)
    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

        assert mock_config_entry.state is ConfigEntryState.LOADED
        runtime = mock_config_entry.runtime_data
        assert runtime is not None
        assert runtime.weather_coordinator is not None
        assert runtime.radar_coordinator is not None
        # Shared station list got populated through the weather coordinator.
        assert runtime.stations == STATIONS
    finally:
        for p in patches.values():
            p.stop()

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_creates_sensors_and_weather_entities(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()
    finally:
        for p in patches.values():
            p.stop()

    state_ids = hass.states.async_entity_ids()
    assert any(e.startswith("sensor.") for e in state_ids)
    assert any(e.startswith("weather.") for e in state_ids)
    # Frames static path must live under the new (non-.storage) prefix.
    frame_sensors = [e for e in state_ids if "radar_frames" in e]
    assert frame_sensors


async def test_unload_without_setup_does_not_crash(hass: HomeAssistant) -> None:
    """Regression: unload used to raise AttributeError (async_close)."""
    entry = MockConfigEntry(domain=DOMAIN, title="Rainradar", version=2, data={}, options={})
    entry.add_to_hass(hass)
    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        for p in patches.values():
            p.stop()


async def test_v1_entry_migrates_to_v3(
    hass: HomeAssistant, v1_config_entry: MockConfigEntry
) -> None:
    """Regression: migration hook must be resolved from __init__.py."""
    v1_config_entry.add_to_hass(hass)
    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(v1_config_entry.entry_id)
        await hass.async_block_till_done()
    finally:
        for p in patches.values():
            p.stop()

    assert v1_config_entry.state is ConfigEntryState.LOADED
    assert v1_config_entry.version == 8
    # locations -> zones, legacy tracker mirrored
    assert v1_config_entry.options["zones"] == ["zone.home"]
    assert v1_config_entry.options["device_trackers"] == ["device_tracker.old_phone"]
    assert v1_config_entry.options["enable_warnings"] is True


async def test_migration_strips_weathernext_and_cams_leftovers(
    hass: HomeAssistant,
) -> None:
    """v4 -> v7: WeatherNext 3 and the CAMS ADS account are both gone.

    The entry must come back at v7 with no WeatherNext/CAMS option keys, no
    non-secret credential handle in ``data`` and the credential store deleted.
    """
    from homeassistant.helpers.storage import Store

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=4,
        data={"credentials_key": "flow-abc"},
        options={
            "zones": ["zone.home"],
            "enable_weathernext": True,
            "enable_wn_overlay": True,
            "enable_pkg_solar": True,
            "enable_pkg_wind": True,
            "enable_pkg_probability": True,
            "wn_gcp_project_id": "my-project",
            "enable_cams_uv": True,
        },
    )
    entry.add_to_hass(hass)

    cred_store = Store(hass, 1, f"{DOMAIN}_credentials", private=True)
    await cred_store.async_save(
        {
            entry.entry_id: {
                "wn_google_token": {"refresh_token": "rt"},
                "wn_account_email": "user@example.com",
                "wn_service_account_info": {"client_email": "x@y.z"},
                "cams_api_token": "user@example.com:secret",
            }
        }
    )

    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        for p in patches.values():
            p.stop()

    assert entry.version == 8
    for key in (
        "enable_weathernext",
        "enable_wn_overlay",
        "enable_pkg_solar",
        "enable_pkg_wind",
        "enable_pkg_probability",
        "wn_gcp_project_id",
        "enable_cams_uv",
        "cams_api_token",
    ):
        assert key not in entry.options, f"{key} should have been removed"

    assert "credentials_key" not in entry.data
    # The credential store only held the removed features' secrets.
    assert await cred_store.async_load() is None


async def test_migrate_rejects_future_version(hass: HomeAssistant) -> None:
    from custom_components.rainradar import async_migrate_entry

    entry = MockConfigEntry(domain=DOMAIN, title="Rainradar", version=9, data={}, options={})
    assert await async_migrate_entry(hass, entry) is False


async def test_reload_entry_via_update_listener(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Options updates must trigger a clean reload (no partial unload)."""
    mock_config_entry.add_to_hass(hass)
    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

        hass.config_entries.async_update_entry(
            mock_config_entry, options={**mock_config_entry.options, "scan_interval": 900}
        )
        await hass.async_block_till_done()
        assert mock_config_entry.state is ConfigEntryState.LOADED
    finally:
        for p in patches.values():
            p.stop()


async def test_setup_survives_first_refresh_failure(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, caplog
) -> None:
    """DWD being down at startup must not fail integration setup (WARNING only)."""
    mock_config_entry.add_to_hass(hass)

    async def _boom(self):
        from homeassistant.helpers.update_coordinator import UpdateFailed

        raise UpdateFailed("DWD down")

    patches = _patch_network()
    patches["first_refresh"] = patch(
        "custom_components.rainradar.weather_coordinator.WeatherDataCoordinator._async_update_data",
        new=_boom,
    )
    for p in patches.values():
        p.start()
    try:
        with caplog.at_level(logging.WARNING):
            assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
            await hass.async_block_till_done()
    finally:
        for p in patches.values():
            p.stop()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert not mock_config_entry.runtime_data.weather_coordinator.last_update_success
    assert any("DWD down" in r.message for r in caplog.records)


async def test_v2_entry_migrates_to_current_version(hass: HomeAssistant) -> None:
    """v2 entries gain the current option defaults and end up at v8."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=2,
        data={},
        options={"zones": ["zone.home"], "scan_interval": 600},
    )
    entry.add_to_hass(hass)
    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        for p in patches.values():
            p.stop()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.version == 8
    assert "enable_cams_uv" not in entry.options
    assert not any(key.startswith(("enable_wn_", "enable_pkg_")) for key in entry.options)
    assert "enable_weathernext" not in entry.options


async def test_core_minimum_also_applies_to_manual_install(hass):
    from custom_components.rainradar import async_setup

    with patch("custom_components.rainradar.HA_VERSION", "2026.12.1"):
        assert not await async_setup(hass, {})


@pytest.mark.parametrize("storage_mode", [True, False])
async def test_register_card_serves_bundle_for_storage_and_yaml(hass, hass_client_no_auth, storage_mode):
    from homeassistant.components import frontend
    from homeassistant.components.lovelace import LovelaceData
    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.resources import (
        ResourceStorageCollection,
        ResourceYAMLCollection,
    )
    from homeassistant.setup import async_setup_component

    from custom_components.rainradar import _register_card
    from custom_components.rainradar.const import INTEGRATION_VERSION

    old = {"id": "old", "type": "js", "url": "/rainradar/v0.8.0/rainradar-card.js"}
    other = {"id": "user", "type": "module", "url": "/local/user-card.js"}
    if storage_mode:
        resources = ResourceStorageCollection(hass, AsyncMock())
        await resources.store.async_save({"items": [old, other]})
    else:
        resources = ResourceYAMLCollection([old, other])
    hass.data[LOVELACE_DATA] = LovelaceData("storage" if storage_mode else "yaml", {}, resources, {})
    hass.data[frontend.DATA_EXTRA_MODULE_URL] = set()
    assert await async_setup_component(hass, "http", {})
    await _register_card(hass)
    await _register_card(hass)
    url = f"/rainradar/v{INTEGRATION_VERSION}/rainradar-card.js"
    if storage_mode:
        assert {item["url"]: item["type"] for item in resources.async_items()} == {other["url"]: "module", url: "js"}
        assert not hass.data[frontend.DATA_EXTRA_MODULE_URL]
    else:
        assert resources.async_items() == [old, other]
        assert hass.data[frontend.DATA_EXTRA_MODULE_URL] == {url}
    client = await hass_client_no_auth()
    response = await client.get(url)
    assert response.status == 200 and INTEGRATION_VERSION in await response.text()


@pytest.mark.parametrize(("version", "stored_key"), [(1, "locations"), (7, "zones")])
async def test_migration_preserves_named_coordinates(hass, version, stored_key):
    from custom_components.rainradar import async_migrate_entry
    from custom_components.rainradar.const import resolve_location_specs

    manual = {"name": "Cabin", "latitude": 52.5, "longitude": 13.4}
    entry = MockConfigEntry(domain=DOMAIN, version=version, options={stored_key: [manual, "zone.home"]})
    entry.add_to_hass(hass)
    assert await async_migrate_entry(hass, entry)
    assert entry.options["locations"] == [manual]
    assert entry.options["zones"] == ["zone.home"]
    assert resolve_location_specs(hass, entry)[0].loc_key == "loc::Cabin"

"""Regression tests for the 0.7.0 audit fix pass.

Covers the credential hand-off, the CDC response cache, the single-decode
frame sampler, the 4 h interpolation window, the sensor fan-out and the
v5 -> v6 migration.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import time
from unittest.mock import AsyncMock, MagicMock, patch
import zipfile

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from PIL import Image
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.rainradar.const import (
    CDC_10MIN_PRODUCTS,
    CDC_HOURLY_PRODUCTS,
    CONF_ENABLE_AIR_QUALITY,
    CONF_ENABLE_UV,
    CONF_ENABLE_WARNINGS,
    CONF_SCAN_INTERVAL,
    CONF_ZONES,
    DOMAIN,
)
from custom_components.rainradar.radar_coordinator import (
    RadarDataCoordinator,
    _sample_frames,
    _slots_from_pixels,
)
from custom_components.rainradar.sensor import _enabled_sensor_keys
from tests.test_init import _patch_network


def _zip_with_text(name: str, text: str) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, text.encode("latin-1"))
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, status: int, body: bytes = b"", headers: dict | None = None):
        self.status = status
        self._body = body
        self.headers = headers or {}

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakeSession:
    def __init__(self, responses: list[_FakeResponse]):
        self._responses = responses
        self.calls: list[dict] = []

    def get(self, url, headers=None):
        self.calls.append({"url": url, "headers": headers or {}})
        return self._responses.pop(0)


async def test_user_flow_creates_v8_entry_without_secrets(
    hass: HomeAssistant,
) -> None:
    """The flow no longer stores any credential handle or CAMS options."""
    hass.states.async_set("zone.home", "zoning", {"latitude": 52.47, "longitude": 9.68})

    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONES: ["zone.home"],
                "device_trackers": [],
                CONF_SCAN_INTERVAL: 600,
                "enable_forecast": True,
                "enable_uv": True,
                CONF_ENABLE_WARNINGS: True,
                "enable_air_quality": True,
            },
        )
        await hass.async_block_till_done()
    finally:
        for p in patches.values():
            p.stop()

    assert result["type"] == FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.version == 8
    assert entry.data == {}
    assert "enable_cams_uv" not in entry.options
    assert not hasattr(entry.runtime_data, "cams_coordinator")


async def test_v5_entry_drops_icon_eu_option(hass: HomeAssistant) -> None:
    """v5 -> v6: the removed ICON-EU toggle must not linger in options."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=5,
        data={},
        options={
            CONF_ZONES: ["zone.home"],
            "enable_icon_eu": True,
            "enable_uv": True,
        },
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

    assert entry.version == 8
    assert "enable_icon_eu" not in entry.options


async def test_cdc_cache_skips_refetch_and_handles_304(hass: HomeAssistant) -> None:
    """B2/B3: hourly zips are cached, then revalidated with a conditional GET."""
    from custom_components.rainradar.weather_coordinator import WeatherDataCoordinator

    entry = MockConfigEntry(domain=DOMAIN, version=6, data={}, options={})
    entry.add_to_hass(hass)
    coordinator = WeatherDataCoordinator(hass, entry, [])

    payload = _zip_with_text("produkt_tu_stunde_20260101.txt", "STATIONS_ID;TT_TU\n1;12.5\n")
    session = _FakeSession(
        [
            _FakeResponse(
                200,
                payload,
                {"ETag": '"abc"', "Last-Modified": "Wed, 01 Jan 2026 10:00:00 GMT"},
            ),
            _FakeResponse(304),
        ]
    )

    with patch(
        "custom_components.rainradar.weather_coordinator.aiohttp_client.async_get_clientsession",
        return_value=session,
    ):
        first = await coordinator._get_observation(
            "https://example.invalid", CDC_HOURLY_PRODUCTS["TU"], "01001", 3600
        )
        assert first == {"temperature": 12.5}
        # Second call inside the TTL must not touch the network at all.
        second = await coordinator._get_observation(
            "https://example.invalid", CDC_HOURLY_PRODUCTS["TU"], "01001", 3600
        )
        assert second == first
        assert len(session.calls) == 1

        # Expire the TTL and let the server answer 304.
        url = "https://example.invalid/air_temperature/recent/stundenwerte_TU_01001_akt.zip"
        coordinator._observation_cache[url]["ts"] = time.monotonic() - 10_000
        third = await coordinator._get_observation(
            "https://example.invalid", CDC_HOURLY_PRODUCTS["TU"], "01001", 3600
        )

    assert third == first
    assert len(session.calls) == 2
    assert session.calls[1]["headers"]["If-None-Match"] == '"abc"'
    assert session.calls[1]["headers"]["If-Modified-Since"].startswith("Wed, 01 Jan")


async def test_cdc_10min_is_never_cached(hass: HomeAssistant) -> None:
    """The 10-minute "now" products must always be fetched fresh."""
    from custom_components.rainradar.weather_coordinator import WeatherDataCoordinator

    entry = MockConfigEntry(domain=DOMAIN, version=6, data={}, options={})
    entry.add_to_hass(hass)
    coordinator = WeatherDataCoordinator(hass, entry, [])

    payload = _zip_with_text("produkt_tu_10min.txt", "STATIONS_ID;TT_TU\n1;12.5\n")
    session = _FakeSession([_FakeResponse(200, payload), _FakeResponse(200, payload)])

    with patch(
        "custom_components.rainradar.weather_coordinator.aiohttp_client.async_get_clientsession",
        return_value=session,
    ):
        await coordinator._get_observation(
            "https://example.invalid", CDC_10MIN_PRODUCTS["TU"], "01001"
        )
        await coordinator._get_observation(
            "https://example.invalid", CDC_10MIN_PRODUCTS["TU"], "01001"
        )

    assert len(session.calls) == 2


def test_sample_frames_decodes_each_frame_once() -> None:
    """B1: one decode per frame, sampled at every location."""
    opened: list[str] = []

    class _FakeImg:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def convert(self, mode):
            return self

        def getpixel(self, xy):
            return (10, 200, 10, 255)

    def _open(path):
        opened.append(str(path))
        return _FakeImg()

    points = {"a": (0, 0), "b": (5, 5), "c": (9, 9)}
    frame_paths = [("2026-01-01T10:00:00Z", "one.png"), ("2026-01-01T10:05:00Z", "two.png")]

    with patch("PIL.Image.open", side_effect=_open):
        sampled = _sample_frames(frame_paths, points)

    assert len(opened) == len(frame_paths), "frame decoded more than once"
    assert set(sampled) == set(points)
    assert all(len(series) == len(frame_paths) for series in sampled.values())


def test_slots_from_pixels_closes_gap_and_totals() -> None:
    """Rain slots split on dry frames and accumulate intensity *interval."""
    pixels = [
        ("2026-01-01T10:00:00Z", (255, 255, 255, 0)),
        ("2026-01-01T10:05:00Z", (255, 0, 0, 255)),  # midpoint of 30-45 mm/h band
        ("2026-01-01T10:10:00Z", (255, 0, 0, 255)),
        ("2026-01-01T10:15:00Z", (255, 255, 255, 0)),
    ]
    slots, total = _slots_from_pixels(pixels)
    assert len(slots) == 1
    assert total == 6.25  # 37.5 mm/h * 2 * (5/60 h)


def test_interpolate_4h_returns_points_only_between_samples() -> None:
    """B4/A2: interpolation is O(log n) and bounded by the data, not extrapolated."""
    coordinator = MagicMock()
    now = 1_700_000_000.0
    entries = [
        {"ts": now, "temperature": 10.0},
        {"ts": now + 3600, "temperature": 14.0},
        {"ts": now + 7200, "temperature": 12.0},
    ]
    result = RadarDataCoordinator._interpolate_hourly_to_4h(entries, now)
    assert result
    assert all(now <= row["time"] <= now + 7200 for row in result)
    assert result[0]["temperature"] == 10.0
    # 4 identical 15-minute slots between the first two hourly samples.
    at_half = [row for row in result if row["time"] == now + 1800]
    assert at_half and at_half[0]["temperature"] == 12.0
    assert coordinator is not None


async def test_mosmix_result_survives_restart(hass: HomeAssistant) -> None:
    """B5: a restart inside the hourly run window must not re-download MOSMIX."""
    from datetime import UTC, datetime

    now = datetime.now(UTC).timestamp()
    calls: list[set[str]] = []

    async def _fetch(session, ids):
        calls.append(set(ids))
        return now - now % 3600, {
            sid: [{"ts": now + 3600, "temperature": 10.0}] for sid in ids
        }

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=6,
        data={},
        options={
            CONF_ZONES: ["zone.home"],
            "device_trackers": [],
            "scan_interval": 600,
            "enable_forecast": True,
            "enable_uv": True,
            CONF_ENABLE_WARNINGS: True,
            "enable_air_quality": False,
        },
    )
    entry.add_to_hass(hass)
    patches = _patch_network()
    patches["mosmix"] = patch(
        "custom_components.rainradar.radar_coordinator.fetch_mosmix_run",
        new=_fetch,
    )
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert calls, "initial radar refresh should have fetched MOSMIX"
        assert entry.runtime_data.radar_coordinator.data.get("mosmix_by_location")

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    finally:
        for p in patches.values():
            p.stop()

    assert len(calls) == 1, "restart re-downloaded MOSMIX inside the run window"
    assert entry.runtime_data.radar_coordinator.data.get("mosmix_by_location")


def test_enabled_sensor_keys_follows_toggles() -> None:
    """B6: disabled sources do not get permanently-unknown entities."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=6,
        data={},
        options={
            CONF_ENABLE_UV: False,
            CONF_ENABLE_WARNINGS: False,
            CONF_ENABLE_AIR_QUALITY: False,
        },
    )
    keys = _enabled_sensor_keys(entry)
    assert "uv_index" not in keys
    assert "uv_index_max" not in keys
    assert "uv_index_clear_sky" not in keys
    assert "uv_index_clear_sky_max" not in keys
    assert not {"warning_level", "warning_headline", "warning_count"} & keys
    assert "air_quality" not in keys
    assert "temperature" in keys

    enabled = _enabled_sensor_keys(
        MockConfigEntry(
            domain=DOMAIN,
            version=7,
            data={},
            options={CONF_ENABLE_UV: True},
        )
    )
    assert {"uv_index", "uv_index_max", "uv_index_clear_sky"} <= enabled


async def test_remove_entry_releases_persistent_state(
    hass: HomeAssistant, hass_client_no_auth
) -> None:
    """C2/A8: deleting an entry removes its secrets, stores, route and frames."""
    from homeassistant.helpers.storage import Store

    from custom_components.rainradar import _FRAMES_PATH_REGISTERED_KEY
    from custom_components.rainradar.const import frames_cache_dir, frames_url_prefix

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=6,
        data={},
        options={
            CONF_ZONES: ["zone.home"],
            "device_trackers": [],
            CONF_SCAN_INTERVAL: 600,
            "enable_forecast": True,
            "enable_uv": True,
            CONF_ENABLE_WARNINGS: True,
            "enable_air_quality": False,
        },
    )
    entry.add_to_hass(hass)
    mosmix_store = Store(hass, 1, f"{DOMAIN}_mosmix_{entry.entry_id}", private=True)
    await mosmix_store.async_save({"saved_at": time.time(), "by_location": {}})

    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

        frame_dir = frames_cache_dir(hass.config.path(""), entry.entry_id)
        assert frame_dir.is_dir(), "setup should create the frames cache dir"
        assert entry.entry_id in hass.data[_FRAMES_PATH_REGISTERED_KEY]
        route = frames_url_prefix(entry.entry_id)
        assert any(
            getattr(r, "canonical", None) == route
            for r in hass.http.app.router.resources()
        ), "frames route was not registered"

        assert await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        for p in patches.values():
            p.stop()

    assert not frame_dir.exists(), "frames cache dir survived entry removal"
    assert entry.entry_id not in hass.data[_FRAMES_PATH_REGISTERED_KEY]
    assert not any(
        getattr(r, "canonical", None) == route
        for r in hass.http.app.router.resources()
    ), "frames route survived entry removal"
    assert not Path(mosmix_store.path).exists()


def test_attach_uv_is_copy_on_write(hass: HomeAssistant) -> None:
    """A5/B7: attaching UV must not mutate the cached forecast dicts."""
    from custom_components.rainradar.weather import RainradarWeatherEntity

    entry = MockConfigEntry(domain=DOMAIN, version=7, data={}, options={})
    coordinator = MagicMock()
    coordinator.data = {
        "locations": {
            "zone::zone.home": {
                "uv_hourly": [{"ts": 3600.0, "uv_index": 3.5}],
            }
        }
    }
    entity = RainradarWeatherEntity(
        coordinator, entry, "zone::zone.home", "Home", "home"
    )
    entries = [{"ts": 3600.0, "temperature": 12.5}]

    attached = entity._attach_uv(entries)

    assert attached[0]["uv_index"] == 3.5
    assert "uv_index" not in entries[0], "mutated the shared forecast dict"
    assert attached[0] is not entries[0]
    assert attached[0]["temperature"] == 12.5


async def test_v6_entry_drops_cams_options_and_store(hass: HomeAssistant) -> None:
    """v6 -> v7: CAMS option keys and the ADS credential store are removed."""
    from homeassistant.helpers.storage import Store

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=6,
        data={"credentials_key": "legacy-flow-id"},
        options={
            CONF_ZONES: ["zone.home"],
            "device_trackers": [],
            CONF_SCAN_INTERVAL: 600,
            "enable_forecast": True,
            "enable_cams_uv": True,
            "cams_api_token": "user@example.com:secret",
            # CAMS was independent of the Open-Meteo UV toggle; migration must
            # fold it in so the user keeps UV entities.
            CONF_ENABLE_UV: False,
            CONF_ENABLE_WARNINGS: True,
            "enable_air_quality": True,
        },
    )
    entry.add_to_hass(hass)
    cred_store = Store(hass, 1, f"{DOMAIN}_credentials", private=True)
    await cred_store.async_save(
        {entry.entry_id: {"cams_api_token": "user@example.com:secret"}}
    )

    patches = _patch_network()
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    finally:
        for p in patches.values():
            p.stop()

    assert entry.version == 8
    assert "enable_cams_uv" not in entry.options
    assert "cams_api_token" not in entry.options
    assert entry.options[CONF_ENABLE_UV] is True
    assert "credentials_key" not in entry.data
    assert await cred_store.async_load() is None
    assert entry.runtime_data.locations


async def test_forecast_frame_is_replaced_by_observation(hass, tmp_path):
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    radar = RadarDataCoordinator(hass, entry)
    radar._cache_dir = tmp_path
    start, valid, later = (f"2026-12-11T10:{minute}:00Z" for minute in ("00", "05", "10"))
    def png(color):
        buf = BytesIO()
        Image.new("RGB", (1200, 900), color).save(buf, "PNG")
        return buf.getvalue()

    wet, dry = png("#fe0000"), png("white")
    session = _FakeSession([_FakeResponse(200, dry), _FakeResponse(200, wet),
                            _FakeResponse(200, dry), _FakeResponse(200, wet)])
    with patch("custom_components.rainradar.radar_coordinator.aiohttp_client.async_get_clientsession", return_value=session):
        first = await radar._prefetch_frames({"past": [start], "nowcast": [valid]})
        second = await radar._prefetch_frames({"past": [start, valid], "nowcast": [later]})
        again = await radar._prefetch_frames({"past": [start, valid], "nowcast": [later]})
    assert second == again
    assert len(session.calls) == 4
    predicted, observed = first["nowcast"][0], second["past"][1]
    assert predicted["ts"] == observed["ts"] and predicted["url"] != observed["url"]
    for frame, expected in ((predicted, (254, 0, 0, 255)), (observed, (255, 255, 255, 0))):
        with Image.open(tmp_path / frame["url"].removeprefix(radar._url_prefix + "/")) as image:
            assert image.getpixel((0, 0)) == expected
    # Processing failure must not replace a published PNG or leave a partial file.
    path = tmp_path / "existing.png"
    path.write_bytes(wet)
    with pytest.raises(OSError):
        radar._write_frame(path, b"not a PNG")
    assert path.read_bytes() == wet and not list(tmp_path.rglob("*.tmp"))


async def test_radar_and_warning_outage_do_not_mean_dry_or_clear(hass, mock_config_entry):
    from datetime import UTC, datetime, timedelta

    mock_config_entry.add_to_hass(hass)
    radar = RadarDataCoordinator(hass, mock_config_entry)
    now = datetime.now(UTC).replace(microsecond=0)
    def frame(minutes):
        stamp = (now + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"ts": stamp, "url": "/frame.png"}

    frames = {"past": [frame(0)], "nowcast": [frame(i * 5) for i in range(1, 25)]}
    key = "zone::zone.home"
    dry = [(f["ts"], (255, 255, 255, 0)) for f in frames["nowcast"]]
    radar._last_frame_error = "provider offline"
    with patch.object(radar, "_fetch_radar_frames", new=AsyncMock(side_effect=[
        {"past": [], "nowcast": []}, {"past": [], "nowcast": []}, frames])), patch.object(
        radar, "_refresh_mosmix", return_value=False
    ), patch("custom_components.rainradar.radar_coordinator.fetch_dwd_warnings", side_effect=[None, [], []]), patch(
        "custom_components.rainradar.radar_coordinator._sample_frames", return_value={key: dry}
    ):
        await radar.async_refresh()
        assert not radar.last_update_success and not radar.health_state and radar.data is None
        await radar.async_refresh()
        assert not radar.health_state
        loc = radar.data["locations"][key]
        assert loc["warning_count"] == 0 and loc["rain_2h_total"] is None
        radar._last_frame_error = None
        await radar.async_refresh()
    assert radar.health_state and radar.data["locations"][key]["rain_2h_total"] == 0
    assert _slots_from_pixels([("2026-12-11T10:00:00Z", (125, 125, 125, 0))]) is None
    assert _slots_from_pixels([("2026-12-11T10:00:00Z", (255, 0, 255, 255))]) is None


async def test_optional_sources_expire_independently_when_radar_is_offline(hass, freezer):
    """One location's successful AQ refresh cannot refresh another location's sample."""
    freezer.move_to("2026-12-11T12:00:00Z")
    tracker = "device_tracker.phone"
    phone = f"tracker::{tracker}"
    home = "zone::zone.home"
    hass.states.async_set("zone.home", "0", {"latitude": 52.0, "longitude": 10.0})
    hass.states.async_set(tracker, "home", {"latitude": 52.0, "longitude": 10.0})
    entry = MockConfigEntry(domain=DOMAIN, options={"zones": ["zone.home"], "device_trackers": [tracker]})
    entry.add_to_hass(hass)
    radar = RadarDataCoordinator(hass, entry)
    weather_location = {"latitude": 52.0, "longitude": 10.0, "forecast_hourly": [
        {"ts": time.time(), "temperature": 3}, {"ts": time.time() + 4 * 3600, "temperature": 4}]}
    entry.runtime_data = MagicMock(weather_coordinator=MagicMock(last_update_success=True, data={
        "locations": {phone: weather_location}}))
    radar._last_frame_error = "offline"
    aq = AsyncMock(side_effect=[{"aqi_european": 10}, {"aqi_european": 11}, None, None, {"aqi_european": 12}])
    with patch.object(radar, "_fetch_radar_frames", return_value={"past": [], "nowcast": []}), patch.object(
        radar, "_refresh_mosmix", return_value=False
    ), patch("custom_components.rainradar.radar_coordinator.fetch_openmeteo_air_quality", aq), patch(
        "custom_components.rainradar.radar_coordinator.fetch_dwd_warnings", side_effect=[[], None]
    ):
        await radar.async_refresh()
        assert not radar.health_state and radar.last_update_success
        initial = radar.data
        assert initial["locations"][phone]["temperature_forecast_4h"]
        freezer.tick(600)
        hass.states.async_set(tracker, "away", {"latitude": 51.0, "longitude": 10.0})
        await radar.async_refresh()
        assert radar.data["last_update"] == initial["last_update"]
        assert radar.data["locations"][home]["aqi_european"] == 10
        assert radar.data["locations"][phone]["warning_count"] == 0
        assert "temperature_forecast_4h" not in radar.data["locations"][phone]
        assert "aqi_european" not in radar.data["locations"][phone]
        freezer.tick(1201)
        await radar.async_refresh()
    assert radar.last_update_success and not radar.health_state
    assert radar.data["source_updates"]["warnings"] == initial["source_updates"]["warnings"]
    # A failed due-fetch reuses the last good set (zero warnings), so the
    # attributes stay present instead of disappearing for a tick.
    assert radar.data["locations"][phone]["warning_count"] == 0
    assert "aqi_european" not in radar.data["locations"][home]
    assert radar.data["locations"][phone]["aqi_european"] == 12

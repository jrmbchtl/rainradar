"""Tests for the Open-Meteo air-quality UV source (CAMS data, no account)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

from pytest_homeassistant.common import MockConfigEntry

from custom_components.rainradar.const import DOMAIN, UV_SCAN_INTERVAL, LocationSpec
from custom_components.rainradar.openmeteo import fetch_openmeteo_uv
from custom_components.rainradar.weather_coordinator import WeatherDataCoordinator


class _FakeResponse:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    async def json(self):
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False


class _FakeSession:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self._status = status
        self.url: str | None = None

    def get(self, url: str):
        self.url = url
        return _FakeResponse(self._payload, self._status)


def _hourly_payload(now: datetime, uv: list, clear: list) -> dict:
    times = [now + timedelta(hours=offset - 1) for offset in range(len(uv))]
    return {
        "timezone": "UTC",
        "hourly": {
            "time": [int(t.timestamp()) for t in times],
            "uv_index": uv,
            "uv_index_clear_sky": clear,
        }
    }


async def test_fetch_uv_parses_series_and_current_value() -> None:
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    uv = [1.04, 4.24, 5.0]
    clear = [1.5, 5.04, 6.0]
    times = [now + timedelta(hours=offset - 1) for offset in range(3)]
    session = _FakeSession(_hourly_payload(now, uv, clear))

    result = await fetch_openmeteo_uv(session, 52.47, 9.68)

    assert result is not None
    # The middle sample is exactly "now", so it wins the nearest-hour pick.
    assert result["uv_index"] == 4.2
    assert result["uv_index_clear_sky"] == 5.0
    assert len(result["uv_hourly"]) == 3
    assert result["uv_hourly"][1]["ts"] == now.timestamp()

    today0 = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    tomorrow0 = today0 + 86400
    today_uv = [v for t, v in zip(times, uv, strict=True) if today0 <= t.timestamp() < tomorrow0]
    today_clear = [v for t, v in zip(times, clear, strict=True) if today0 <= t.timestamp() < tomorrow0]
    assert result["uv_index_max"] == round(max(today_uv), 1)
    assert result["uv_index_clear_sky_max"] == round(max(today_clear), 1)


async def test_fetch_uv_requests_air_quality_endpoint() -> None:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    session = _FakeSession(_hourly_payload(now, [1.0], [1.5]))

    await fetch_openmeteo_uv(session, 52.47, 9.68)

    assert session.url is not None
    assert "air-quality-api.open-meteo.com" in session.url
    assert "uv_index,uv_index_clear_sky" in session.url
    assert "timezone=auto&timeformat=unixtime" in session.url


async def test_fetch_uv_returns_none_on_http_error() -> None:
    session = _FakeSession({}, status=500)
    assert await fetch_openmeteo_uv(session, 52.47, 9.68) is None


async def test_fetch_uv_returns_none_without_hourly_data() -> None:
    session = _FakeSession({"hourly": {"time": [], "uv_index": []}})
    assert await fetch_openmeteo_uv(session, 52.47, 9.68) is None


async def test_fetch_uv_keeps_clear_sky_when_uv_is_null() -> None:
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    session = _FakeSession(_hourly_payload(now, [None], [2.5]))

    result = await fetch_openmeteo_uv(session, 52.47, 9.68)

    assert result is not None
    assert result["uv_index_clear_sky"] == 2.5
    assert "uv_index" not in result
    assert result["uv_hourly"] == [
        {"ts": (now - timedelta(hours=1)).timestamp(), "uv_index_clear_sky": 2.5}
    ]


async def test_coordinator_merges_air_quality_uv(hass) -> None:
    """End-to-end: the AQ payload lands in location data and drives sensors."""
    from unittest.mock import AsyncMock, patch

    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.rainradar.const import DOMAIN
    from tests.test_init import _patch_network

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=7,
        data={},
        options={
            "locations": [],
            "zones": ["zone.home"],
            "device_trackers": [],
            "scan_interval": 600,
            "enable_forecast": True,
            "enable_uv": True,
            "enable_warnings": True,
            "enable_air_quality": False,
        },
    )
    entry.add_to_hass(hass)

    payload = {
        "uv_index": 4.2,
        "uv_index_max": 7.0,
        "uv_index_clear_sky": 5.1,
        "uv_index_clear_sky_max": 8.0,
        "uv_hourly": [{"ts": 3600.0, "uv_index": 4.2}],
    }
    patches = _patch_network()
    patches["fetch_uv"] = patch(
        "custom_components.rainradar.weather_coordinator.fetch_openmeteo_uv",
        new=AsyncMock(return_value=payload),
    )
    for p in patches.values():
        p.start()
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        for p in patches.values():
            p.stop()

    loc = entry.runtime_data.weather_coordinator.data["locations"]["zone::zone.home"]
    assert loc["uv_index"] == 4.2
    assert loc["uv_index_max"] == 7.0
    assert loc["uv_index_clear_sky"] == 5.1
    assert loc["uv_index_clear_sky_max"] == 8.0
    assert loc["uv_hourly"] == payload["uv_hourly"]

    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    uid = f"rainradar_{entry.entry_id}_zone_home_uv_index"
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, uid)
    assert entity_id
    assert hass.states.get(entity_id).state == "4.2"


async def test_failed_uv_check_keeps_series_and_respects_hourly_cadence(hass, freezer):
    freezer.move_to("2026-12-11T12:00:00Z")
    ts = datetime.now(UTC).timestamp()
    data = {"uv_index": 1, "timezone": "Europe/Berlin", "uv_hourly": [
        {"ts": ts, "uv_index": 1}, {"ts": ts + 3600, "uv_index": 2}]}
    fetch = AsyncMock(side_effect=[data, None, None])
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    weather = WeatherDataCoordinator(hass, entry, [])
    loc = LocationSpec("phone", "Phone", "device_tracker.phone", 52.0, 13.0, "phone")
    with patch("custom_components.rainradar.weather_coordinator.fetch_openmeteo_uv", fetch):
        assert (await weather._fetch_uv(loc))[1]["uv_index"] == 1
        freezer.tick(UV_SCAN_INTERVAL)
        assert (await weather._fetch_uv(loc))[1]["uv_index"] == 2
        freezer.tick(600)
        assert (await weather._fetch_uv(loc))[1]["uv_index"] == 2
        assert fetch.await_count == 2
        assert weather._uv_cache["phone"].updated_at == ts
        # The previous site's forecast cannot stand in for a moved tracker.
        assert (await weather._fetch_uv(loc._replace(latitude=51.0)))[1] is None

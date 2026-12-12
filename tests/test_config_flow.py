"""Tests for the rainradar config and options flows."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry

from custom_components.rainradar.const import (
    CONF_DEVICE_TRACKERS,
    CONF_ENABLE_UV,
    CONF_ENABLE_WARNINGS,
    CONF_SCAN_INTERVAL,
    CONF_ZONES,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)


async def test_user_flow_shows_form(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    hass.states.async_set("zone.home", "zoning", {"latitude": 52.4, "longitude": 9.7})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_ZONES: ["zone.home"],
            CONF_DEVICE_TRACKERS: [],
            CONF_SCAN_INTERVAL: 300,
            "enable_forecast": True,
            "enable_uv": True,
            CONF_ENABLE_WARNINGS: False,
            "enable_air_quality": True,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_SCAN_INTERVAL] == 300
    assert result["options"][CONF_ENABLE_WARNINGS] is False
    assert result["options"][CONF_DEVICE_TRACKERS] == []


async def test_options_flow_roundtrip(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=2,
        data={},
        options={
            CONF_ZONES: ["zone.home"],
            CONF_DEVICE_TRACKERS: [],
            CONF_SCAN_INTERVAL: 600,
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_ZONES: ["zone.home"],
            CONF_DEVICE_TRACKERS: ["device_tracker.phone"],
            CONF_SCAN_INTERVAL: 1200,
            "enable_forecast": True,
            "enable_uv": False,
            CONF_ENABLE_WARNINGS: True,
            "enable_air_quality": True,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SCAN_INTERVAL] == 1200
    assert entry.options["enable_uv"] is False
    assert entry.options[CONF_DEVICE_TRACKERS] == ["device_tracker.phone"]


async def test_scan_interval_bounds_enforced(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "homeassistant.config_entries.ConfigFlow.async_show_form",
        side_effect=lambda **kwargs: kwargs,
    ):
        pass  # schema validation is exercised via options below
    # Invalid value must raise a form error, not crash.
    from voluptuous import Invalid

    schema = result["data_schema"]
    try:
        schema({CONF_ZONES: [], CONF_DEVICE_TRACKERS: [], CONF_SCAN_INTERVAL: 10})
    except Invalid:
        pass
    else:
        raise AssertionError("scan_interval below minimum should be rejected")
    assert schema({CONF_ZONES: [], CONF_DEVICE_TRACKERS: [], CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL})


async def test_user_flow_has_no_cams_section(hass: HomeAssistant) -> None:
    """CAMS moved to Open-Meteo, so the account-only section is gone."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM
    schema_keys = [str(k) for k in result["data_schema"].schema.keys()]
    assert not any("advanced" in k for k in schema_keys)
    assert not any("cams" in k for k in schema_keys)


async def test_user_flow_basic_submit_creates_entry_with_defaults(
    hass: HomeAssistant,
) -> None:
    """Submitting the plain form must not leave removed option keys behind."""
    hass.states.async_set("zone.home", "zoning", {"latitude": 52.4, "longitude": 9.7})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_ZONES: ["zone.home"],
            CONF_DEVICE_TRACKERS: [],
            CONF_SCAN_INTERVAL: 600,
            "enable_forecast": True,
            "enable_uv": True,
            CONF_ENABLE_WARNINGS: True,
            "enable_air_quality": True,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert "enable_cams_uv" not in result["options"]
    assert "cams_api_token" not in result["options"]
    assert not any(key.startswith(("enable_wn_", "enable_pkg_")) for key in result["options"])
    assert "enable_weathernext" not in result["options"]


async def test_user_flow_schema_serializes_for_frontend(hass: HomeAssistant) -> None:
    """The plain form must serialize through HA's flow-manager serializer."""
    import homeassistant  # noqa: F401  (installs probatio as voluptuous first)
    from homeassistant.helpers.config_validation import (
        custom_serializer as cv_custom_serializer,
    )
    import probatio.codecs.fields as fields

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM
    serialized = fields.to_field_list(
        result["data_schema"], custom_serializer=cv_custom_serializer
    )
    names = [f["name"] for f in serialized]
    assert CONF_ZONES in names
    assert CONF_ENABLE_UV in names
    assert "advanced" not in names


async def test_options_flow_schema_serializes_for_frontend(hass: HomeAssistant) -> None:
    """Same check for the options flow form."""
    from homeassistant.helpers.config_validation import (
        custom_serializer as cv_custom_serializer,
    )
    import probatio.codecs.fields as fields

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=7,
        data={},
        options={CONF_ZONES: ["zone.home"], CONF_DEVICE_TRACKERS: []},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.FORM
    serialized = fields.to_field_list(
        result["data_schema"], custom_serializer=cv_custom_serializer
    )
    names = [f["name"] for f in serialized]
    assert CONF_SCAN_INTERVAL in names
    assert "advanced" not in names


async def test_second_entry_aborts(hass: HomeAssistant) -> None:
    """One entry already supports any number of zones/trackers."""
    existing = MockConfigEntry(
        domain=DOMAIN, title="Rainradar", version=8, data={}, options={}
    )
    existing.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_user_flow_requires_a_location(hass: HomeAssistant) -> None:
    """An entry with no zones, trackers or manual locations is useless."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_ZONES: [],
            CONF_DEVICE_TRACKERS: [],
            CONF_SCAN_INTERVAL: 600,
            "enable_forecast": True,
            "enable_uv": True,
            CONF_ENABLE_WARNINGS: True,
            "enable_air_quality": True,
        },
    )
    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"base": "no_locations"}


async def test_options_flow_requires_a_location(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=8,
        data={},
        options={
            CONF_ZONES: [],
            CONF_DEVICE_TRACKERS: [],
            "locations": [],
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_ZONES: [],
            CONF_DEVICE_TRACKERS: [],
            CONF_SCAN_INTERVAL: 600,
            "enable_forecast": True,
            "enable_uv": True,
            CONF_ENABLE_WARNINGS: True,
            "enable_air_quality": True,
        },
    )
    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"base": "no_locations"}


async def test_options_flow_allows_manual_locations(hass: HomeAssistant) -> None:
    """Clearing zones/trackers is fine when a manual location remains."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=8,
        data={},
        options={
            CONF_ZONES: [],
            CONF_DEVICE_TRACKERS: [],
            "locations": [
                {"name": "Cabin", "latitude": 52.0, "longitude": 9.0}
            ],
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_ZONES: [],
            CONF_DEVICE_TRACKERS: [],
            CONF_SCAN_INTERVAL: 600,
            "enable_forecast": True,
            "enable_uv": True,
            CONF_ENABLE_WARNINGS: True,
            "enable_air_quality": True,
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY

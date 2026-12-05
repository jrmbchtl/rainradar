"""Tests for the rainradar config and options flows."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rainradar.const import (
    CONF_DEVICE_TRACKERS,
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


async def test_user_flow_includes_advanced_section(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM
    schema_keys = [str(k) for k in result["data_schema"].schema.keys()]
    assert any("advanced" in k for k in schema_keys)


def _advanced_section_of(schema) -> object:
    """Return the Advanced section object from a built step schema."""
    from custom_components.rainradar.config_flow import ADVANCED_SECTION

    for key, value in schema.schema.items():
        if str(key) == ADVANCED_SECTION:
            return value
    raise AssertionError("no advanced section in schema")


async def test_advanced_section_is_expanded_when_it_carries_an_error(
    hass: HomeAssistant, caplog
) -> None:
    """Regression: a blocked submit must be visible, not a silent no-op.

    The CAMS token field lives inside the collapsed Advanced section, and HA
    renders a field error next to its field. With the section collapsed the user
    sees the exact same form they just submitted, with no message and no log
    line — which is what "the submit button spins and nothing happens" looked
    like. Two guarantees are asserted here: the section expands, and the
    failure is logged.
    """
    import logging

    hass.states.async_set("zone.home", "zoning", {"latitude": 52.4, "longitude": 9.7})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with caplog.at_level(logging.WARNING, logger="custom_components.rainradar"):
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
                "advanced": {"enable_cams_uv": True},
            },
        )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"cams_api_token": "cams_token_required"}

    section = _advanced_section_of(result["data_schema"])
    assert section.options["collapsed"] is False, (
        "an error inside a collapsed section is invisible to the user"
    )

    # And it must be greppable in the log.
    logged = [r.getMessage() for r in caplog.records]
    assert any("submission blocked" in m for m in logged), logged
    assert any("cams_api_token=cams_token_required" in m for m in logged), logged


async def test_advanced_section_stays_collapsed_without_errors(
    hass: HomeAssistant,
) -> None:
    """The initial form keeps the section collapsed — no need to shout."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    section = _advanced_section_of(result["data_schema"])
    assert section.options["collapsed"] is True


async def test_user_flow_cams_requires_token(hass: HomeAssistant) -> None:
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
            "advanced": {"enable_cams_uv": True},
        },
    )
    await hass.async_block_till_done()
    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"cams_api_token": "cams_token_required"}


async def test_user_flow_basic_submit_creates_entry_with_defaults(
    hass: HomeAssistant,
) -> None:
    """Submitting without touching the advanced section keeps CAMS off."""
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
            "advanced": {"enable_cams_uv": False},
        },
    )
    await hass.async_block_till_done()
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["options"]["enable_cams_uv"] is False
    assert not any(key.startswith(("enable_wn_", "enable_pkg_")) for key in result["options"])
    assert "enable_weathernext" not in result["options"]


async def test_user_flow_schema_serializes_for_frontend(hass: HomeAssistant) -> None:
    """Regression: the advanced section must serialize as an expandable group.

    A plain nested vol.Schema crashed HA's flow-manager response with
    ``ValueError: unable to serialize schema`` when the frontend requested
    the form (only reproducible through the serializer path, not through
    schema validation).
    """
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
    assert "advanced" in names
    advanced = next(f for f in serialized if f["name"] == "advanced")
    assert advanced["type"] == "expandable"
    assert advanced["expanded"] is False  # collapsed by design
    sub_names = [f["name"] for f in advanced["schema"]]
    assert "enable_cams_uv" in sub_names
    assert "cams_api_token" in sub_names


async def test_options_flow_schema_serializes_for_frontend(hass: HomeAssistant) -> None:
    """Same regression for the options flow form."""
    from homeassistant.helpers.config_validation import (
        custom_serializer as cv_custom_serializer,
    )
    import probatio.codecs.fields as fields

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Rainradar",
        version=3,
        data={},
        options={CONF_ZONES: ["zone.home"], CONF_DEVICE_TRACKERS: []},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.FORM
    serialized = fields.to_field_list(
        result["data_schema"], custom_serializer=cv_custom_serializer
    )
    advanced = next(f for f in serialized if f["name"] == "advanced")
    assert advanced["type"] == "expandable"

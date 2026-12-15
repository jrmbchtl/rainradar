from __future__ import annotations

import logging
from typing import Any

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
import voluptuous as vol

from .const import (
    CONF_DEVICE_TRACKER,
    CONF_DEVICE_TRACKERS,
    CONF_ENABLE_AIR_QUALITY,
    CONF_ENABLE_FIRE_DANGER,
    CONF_ENABLE_FORECAST,
    CONF_ENABLE_PARTICULATES,
    CONF_ENABLE_POLLEN,
    CONF_ENABLE_THERMAL_STRESS,
    CONF_ENABLE_UV,
    CONF_ENABLE_WARNINGS,
    CONF_LOCATIONS,
    CONF_SCAN_INTERVAL,
    CONF_ZONES,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    normalize_entity_list,
)

TOGGLE_DEFAULTS: dict[str, bool] = {
    CONF_ENABLE_FORECAST: True,
    CONF_ENABLE_UV: True,
    CONF_ENABLE_WARNINGS: True,
    CONF_ENABLE_AIR_QUALITY: True,
    CONF_ENABLE_POLLEN: False,
    CONF_ENABLE_PARTICULATES: False,
    CONF_ENABLE_THERMAL_STRESS: False,
    CONF_ENABLE_FIRE_DANGER: False,
}
ENABLE_TOGGLE_KEYS = tuple(TOGGLE_DEFAULTS)

_LOGGER = logging.getLogger(__name__)


def _build_schema(
    zones: list[str],
    device_trackers: list[str],
    scan_interval: int,
    toggles: dict[str, bool],
) -> vol.Schema:
    """Build the step's schema."""
    return vol.Schema(
        {
            vol.Optional(CONF_ZONES, default=zones): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="zone", multiple=True)
            ),
            vol.Optional(
                CONF_DEVICE_TRACKERS, default=device_trackers
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="device_tracker", multiple=True)
            ),
            vol.Optional(
                CONF_SCAN_INTERVAL, default=scan_interval
            ): vol.All(vol.Coerce(int), vol.Range(min=60, max=3600)),
            **{
                vol.Optional(
                    key, default=toggles.get(key, default_val)
                ): selector.BooleanSelector()
                for key, default_val in TOGGLE_DEFAULTS.items()
            },
        }
    )


def _result_options(
    user_input: dict[str, Any], current_locations: list
) -> dict[str, Any]:
    zone_entities = normalize_entity_list(user_input.get(CONF_ZONES))
    device_trackers = normalize_entity_list(user_input.get(CONF_DEVICE_TRACKERS))
    return {
        CONF_LOCATIONS: current_locations,
        CONF_ZONES: zone_entities,
        CONF_DEVICE_TRACKERS: device_trackers,
        # Legacy single-tracker mirror kept for older card versions.
        CONF_DEVICE_TRACKER: device_trackers[0] if device_trackers else None,
        CONF_SCAN_INTERVAL: user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        **{
            key: bool(user_input.get(key, default_val))
            for key, default_val in TOGGLE_DEFAULTS.items()
        },
    }


def _has_location_input(
    user_input: dict[str, Any], current_locations: list
) -> bool:
    """Return True when the flow would leave at least one location behind."""
    return bool(
        normalize_entity_list(user_input.get(CONF_ZONES))
        or normalize_entity_list(user_input.get(CONF_DEVICE_TRACKERS))
        or current_locations
    )


class RainradarConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the rainradar config flow."""

    VERSION = 8

    def _get_default_zones(self) -> list[str]:
        if self.hass.states.get("zone.home") is not None:
            return ["zone.home"]
        return []

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        if self._async_current_entries():
            # One entry already supports any number of zones/trackers.
            return self.async_abort(reason="single_instance_allowed")

        errors: dict[str, str] = {}
        if user_input is not None:
            if not _has_location_input(user_input, current_locations=[]):
                errors["base"] = "no_locations"
            else:
                return self.async_create_entry(
                    title="Rainradar",
                    data={},
                    options=_result_options(user_input, current_locations=[]),
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_build_schema(
                zones=self._get_default_zones(),
                device_trackers=[],
                scan_interval=DEFAULT_SCAN_INTERVAL,
                toggles={},
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return RainradarOptionsFlow()


class RainradarOptionsFlow(config_entries.OptionsFlow):
    """Handle the rainradar options flow.

    Uses the built-in ``self.config_entry`` property — do not store the
    entry on the instance (that pattern is phased out in HA).
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        entry = self.config_entry
        current_locations = entry.options.get(CONF_LOCATIONS, [])

        zones = normalize_entity_list(entry.options.get(CONF_ZONES))
        if CONF_ZONES not in entry.options and self.hass.states.get("zone.home") is not None:
            zones = ["zone.home"]

        device_trackers = normalize_entity_list(entry.options.get(CONF_DEVICE_TRACKERS))
        if not device_trackers:
            device_trackers = normalize_entity_list(entry.options.get(CONF_DEVICE_TRACKER))

        scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        toggles = {
            key: entry.options.get(key, default_val)
            for key, default_val in TOGGLE_DEFAULTS.items()
        }

        errors: dict[str, str] = {}
        if user_input is not None:
            if not _has_location_input(user_input, current_locations):
                errors["base"] = "no_locations"
            else:
                return self.async_create_entry(
                    title="",
                    data=_result_options(
                        user_input, current_locations=current_locations
                    ),
                )

        return self.async_show_form(
            step_id="init",
            data_schema=_build_schema(
                zones=zones,
                device_trackers=device_trackers,
                scan_interval=scan_interval,
                toggles=toggles,
            ),
            errors=errors,
        )

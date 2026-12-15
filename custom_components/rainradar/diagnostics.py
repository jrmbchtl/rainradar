from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    runtime = getattr(entry, "runtime_data", None)
    weather_coordinator = runtime.weather_coordinator if runtime else None
    radar_coordinator = runtime.radar_coordinator if runtime else None

    weather_data = (weather_coordinator.data if weather_coordinator else None) or {}
    radar_data = (radar_coordinator.data if radar_coordinator else None) or {}

    # Keep an allowlist: identifiers also occur in mapping keys, and a failed
    # upstream request can embed coordinates in a URL or an exception message.
    frames = radar_data.get("radar_frames", {})
    return {
        "config_entry": {"version": entry.version},
        "weather_data": {
            "locations_count": len(weather_data.get("locations", {})),
            "stations_count": weather_data.get("stations_count"),
            "last_update": weather_data.get("last_update"),
            "last_update_success": weather_coordinator.last_update_success if weather_coordinator else None,
        },
        "radar_data": {
            "past": len(frames.get("past", [])),
            "nowcast": len(frames.get("nowcast", [])),
            "forecast_locations": len(radar_data.get("mosmix_by_location", {})),
            "last_update": radar_data.get("last_update"),
            "last_update_success": radar_coordinator.last_update_success if radar_coordinator else None,
            "source_updates": {
                key: radar_data.get("source_updates", {}).get(key)
                for key in (
                    "radar",
                    "mosmix",
                    "warnings",
                    "air_quality",
                    "pollen",
                    "thermal_stress",
                    "fire_danger",
                )
            },
        },
    }

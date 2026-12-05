from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
import os
import shutil
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_CREDENTIALS_KEY,
    CONF_DEVICE_TRACKER,
    CONF_DEVICE_TRACKERS,
    CONF_ENABLE_AIR_QUALITY,
    CONF_ENABLE_CAMS_UV,
    CONF_ENABLE_FORECAST,
    CONF_ENABLE_UV,
    CONF_ENABLE_WARNINGS,
    CONF_LOCATIONS,
    CONF_ZONES,
    DOMAIN,
    INTEGRATION_VERSION,
    WEATHERNEXT_CREDENTIAL_KEYS,
    WEATHERNEXT_OPTION_KEYS,
    LocationSpec,
    frames_cache_dir,
    frames_url_prefix,
    resolve_location_specs,
)
from .credentials import async_remove_credential_keys
from .station_mapping import DWDStation

if TYPE_CHECKING:
    from .cams_coordinator import CamsCoordinator
    from .radar_coordinator import RadarDataCoordinator
    from .weather_coordinator import WeatherDataCoordinator

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR, Platform.WEATHER]

_CARD_REGISTERED_KEY = f"{DOMAIN}_card_registered"
_FRAMES_PATH_REGISTERED_KEY = f"{DOMAIN}_frames_paths"

# Option keys that no longer drive anything and are removed on migration.
OBSOLETE_OPTION_KEYS = (
    # ICON-EU precipitation was removed in 0.7.0: the upstream DWD NWP tree
    # moved and the experimental GRIB parser never produced a value.
    "enable_icon_eu",
)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class RainradarEntryData:
    """Runtime data for a rainradar config entry."""

    weather_coordinator: WeatherDataCoordinator
    radar_coordinator: RadarDataCoordinator
    stations: list[DWDStation] = field(default_factory=list)
    locations: list[LocationSpec] = field(default_factory=list)
    cams_coordinator: CamsCoordinator | None = None


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    await _register_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    from .credentials import (
        async_adopt_flow_credentials,
        async_adopt_orphan_credentials,
        async_get_credentials,
    )
    from .radar_coordinator import RadarDataCoordinator
    from .weather_coordinator import WeatherDataCoordinator

    # Credentials saved during the user flow are keyed by flow id. The flow
    # records that id in entry.data (HA 2026.x has no ConfigEntry.flow_id), so
    # move the secret onto the entry id here. Entries created by the previous
    # release carry no handle — recover the single leftover bucket if there is
    # exactly one, otherwise the token would stay unreachable forever.
    flow_key = entry.data.get(CONF_CREDENTIALS_KEY)
    if flow_key:
        await async_adopt_flow_credentials(hass, flow_key, entry.entry_id)
        hass.config_entries.async_update_entry(
            entry,
            data={k: v for k, v in entry.data.items() if k != CONF_CREDENTIALS_KEY},
        )
    else:
        known_entry_ids = {
            e.entry_id for e in hass.config_entries.async_entries(DOMAIN)
        }
        await async_adopt_orphan_credentials(hass, entry.entry_id, known_entry_ids)

    # A legacy flow bucket can carry credentials for features removed since
    # (e.g. the WeatherNext service account). Migration only saw the entry-id
    # bucket, so strip the dead keys again now that the secret has moved.
    await async_remove_credential_keys(
        hass, entry.entry_id, WEATHERNEXT_CREDENTIAL_KEYS
    )
    creds = await async_get_credentials(hass, entry.entry_id)

    stations: list[DWDStation] = []
    weather_coordinator = WeatherDataCoordinator(hass, entry, stations)
    radar_coordinator = RadarDataCoordinator(hass, entry, stations)
    # Resolve once here; platforms consume runtime_data.locations instead of
    # re-resolving zones/trackers again for every platform.
    location_specs = resolve_location_specs(hass, entry)

    cams_coordinator = None
    if entry.options.get(CONF_ENABLE_CAMS_UV) and creds.get("cams_api_token"):
        from .cams_coordinator import CamsCoordinator

        cams_coordinator = CamsCoordinator(hass, entry, creds)

    entry.runtime_data = RainradarEntryData(
        weather_coordinator=weather_coordinator,
        radar_coordinator=radar_coordinator,
        stations=stations,
        locations=location_specs,
        cams_coordinator=cams_coordinator,
    )

    await _register_frames_path(hass, entry.entry_id)

    radar_coordinator.data = {
        "locations": {
            loc.loc_key: {
                "rain_2h_total": 0,
                "rain_slots": [],
                "warning_level": 0,
                "warning_count": 0,
            }
            for loc in location_specs
        }
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    try:
        await weather_coordinator.async_config_entry_first_refresh()
    except Exception as exc:
        _LOGGER.warning(
            "Initial weather refresh failed for %s; will retry on next interval: %s",
            entry.entry_id,
            exc,
        )

    entry.async_create_background_task(
        hass,
        _initial_radar_refresh(radar_coordinator),
        f"{DOMAIN}_initial_radar_refresh_{entry.entry_id}",
    )

    if cams_coordinator is not None:
        entry.async_create_background_task(
            hass,
            _initial_cams_refresh(cams_coordinator),
            f"{DOMAIN}_initial_cams_refresh_{entry.entry_id}",
        )

    try:
        from .openmap_bridge import (
            async_register_overlay,
            async_setup_delayed_openmap_listener,
        )

        await async_register_overlay(hass, entry)
        async_setup_delayed_openmap_listener(hass, entry)
    except Exception as exc:
        _LOGGER.debug("OpenMap bridge setup failed: %s", exc)

    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old config entries to the current version.

    NOTE: HA resolves this hook on the integration component (__init__.py),
    NOT on the config flow class.
    """
    if entry.version > 6:
        # Downgrade from a future version: not supported.
        return False

    if entry.version < 3:
        if entry.version == 1:
            data = {**entry.data}
            options = {**entry.options}
            options.setdefault(CONF_ZONES, options.pop(CONF_LOCATIONS, []))
            options.setdefault(CONF_DEVICE_TRACKERS, [])
            legacy_tracker = options.get(CONF_DEVICE_TRACKER)
            if legacy_tracker and not options[CONF_DEVICE_TRACKERS]:
                options[CONF_DEVICE_TRACKERS] = [legacy_tracker]
            hass.config_entries.async_update_entry(
                entry, data=data, options=options, version=2
            )

        # v2 -> v3: the optional-source toggles did not exist; defaults
        # (all disabled) are applied so the flow only shows them when opened.
        # v1 entries that skipped the v2 toggle defaults get them here too.
        options = {**entry.options}
        for toggle in (
            CONF_ENABLE_FORECAST,
            CONF_ENABLE_UV,
            CONF_ENABLE_WARNINGS,
            CONF_ENABLE_AIR_QUALITY,
        ):
            options.setdefault(toggle, True)
        options.setdefault(CONF_ENABLE_CAMS_UV, False)
        hass.config_entries.async_update_entry(entry, options=options, version=3)

    if entry.version < 5:
        # v3/v4 -> v5: WeatherNext 3 support was removed entirely. Drop its
        # option keys (the coordinator, sensors and overlay no longer exist,
        # so leaving them behind only confuses diagnostics) and its stored
        # credentials, while keeping credentials for features that remain
        # (the CAMS token).
        options = {**entry.options}
        for key in WEATHERNEXT_OPTION_KEYS:
            options.pop(key, None)
        hass.config_entries.async_update_entry(entry, options=options, version=5)
        await async_remove_credential_keys(
            hass, entry.entry_id, WEATHERNEXT_CREDENTIAL_KEYS
        )

    if entry.version < 6:
        # v5 -> v6: ICON-EU precipitation was removed. The option drove a
        # fetcher whose upstream DWD path 404s and whose experimental GRIB
        # parser never returned a value, so it is dropped rather than left to
        # rot in diagnostics.
        options = {**entry.options}
        for key in OBSOLETE_OPTION_KEYS:
            options.pop(key, None)
        hass.config_entries.async_update_entry(entry, options=options, version=6)

    _LOGGER.info("Config entry %s migrated to version %s", entry.entry_id, entry.version)
    return True


async def _initial_radar_refresh(coordinator):
    """Run first radar refresh in background so sensors appear immediately."""
    try:
        await coordinator.async_refresh()
    except Exception as exc:
        _LOGGER.warning(
            "Initial radar refresh failed; will retry on next interval: %s", exc
        )


async def _initial_cams_refresh(coordinator):
    """First CAMS UV refresh in background (ADS queue can be slow)."""
    try:
        await coordinator.async_refresh()
    except Exception as exc:
        _LOGGER.warning(
            "Initial CAMS UV refresh failed; will retry on next interval: %s", exc
        )


async def _register_card(hass: HomeAssistant) -> None:
    """Register the Lovelace card resource once per HA instance."""
    registered = hass.data.get(_CARD_REGISTERED_KEY)
    if registered is hass:
        return

    card_path = os.path.join(
        os.path.dirname(__file__), "frontend/dist/rainradar-card.js"
    )
    if not os.path.isfile(card_path):
        _LOGGER.warning("Rainradar card JS not found at %s", card_path)
        return
    url = f"/{DOMAIN}/v{INTEGRATION_VERSION}/rainradar-card.js"

    if hass.http is not None:
        try:
            if hasattr(hass.http, "async_register_static_paths"):
                from homeassistant.components.http import StaticPathConfig

                await hass.http.async_register_static_paths(
                    [StaticPathConfig(url, card_path, cache_headers=False)]
                )
            else:
                hass.http.register_static_path(url, card_path, cache_headers=False)
        except Exception as exc:
            _LOGGER.warning("Failed to register static path %s: %s", url, exc)
    else:
        _LOGGER.debug("Rainradar: http component not available for card URL %s", url)

    try:
        resources = hass.data.get("lovelace", {}).get("resources")
        if resources is not None and hasattr(resources, "async_create_item"):
            items = await resources.async_items()
            for item in items:
                item_url = item.get("url", "")
                if (
                    f"/{DOMAIN}/" in item_url
                    and "rainradar-card" in item_url
                    and item_url != url
                ):
                    try:
                        await resources.async_delete_item(item["id"])
                        _LOGGER.info(
                            "Removed stale rainradar card resource: %s", item_url
                        )
                    except Exception as exc:
                        _LOGGER.debug(
                            "Failed to remove stale resource %s: %s", item_url, exc
                        )
            if not any(r.get("url") == url for r in items):
                await resources.async_create_item(
                    {"res_type": "js", "url": url}
                )
            _LOGGER.info("Rainradar card registered via Lovelace resources")
            hass.data[_CARD_REGISTERED_KEY] = hass
            return
    except Exception as exc:
        _LOGGER.debug("Lovelace resource registration failed: %s", exc)

    try:
        from homeassistant.components import frontend

        frontend.add_extra_js_url(hass, url)
        _LOGGER.info("Rainradar card registered via add_extra_js_url")
        hass.data[_CARD_REGISTERED_KEY] = hass
        return
    except Exception as exc:
        _LOGGER.debug("add_extra_js_url failed: %s", exc)

    _LOGGER.warning(
        "Could not auto-register Rainradar card at %s. "
        "Add it as a Lovelace resource manually.",
        url,
    )


async def _register_frames_path(hass: HomeAssistant, entry_id: str) -> None:
    """Register a per-entry static path for prefetched radar frame PNGs."""
    registered = hass.data.setdefault(_FRAMES_PATH_REGISTERED_KEY, set())
    if entry_id in registered:
        return

    if hass.http is None:
        _LOGGER.warning(
            "Rainradar: http component not available; radar frame URLs for %s "
            "will not be served (card overlays will be empty)",
            entry_id,
        )
        return
    registered.add(entry_id)

    cache_dir = frames_cache_dir(hass.config.path(""), entry_id)
    await asyncio.to_thread(cache_dir.mkdir, parents=True, exist_ok=True)
    url = frames_url_prefix(entry_id)

    from homeassistant.components.http import StaticPathConfig

    await hass.http.async_register_static_paths(
        [StaticPathConfig(url, str(cache_dir), cache_headers=False)]
    )
    _LOGGER.debug("Rainradar: frames static path registered for %s", entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        entry.runtime_data = None
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clean up everything this entry owns when the user deletes it.

    Unload deliberately keeps the frame cache (a reload re-uses it), so the
    persistent bits are released here instead: credentials, the OpenMap
    overlay, the frames static route and the frame directory.
    """
    from .cams_coordinator import async_remove_cache
    from .credentials import async_remove_credentials
    from .openmap_bridge import async_unregister_overlay
    from .radar_coordinator import async_remove_mosmix_store

    try:
        await async_unregister_overlay(hass)
    except Exception as exc:  # cleanup must never block removal
        _LOGGER.debug("OpenMap overlay unregister failed: %s", exc)

    await async_remove_credentials(hass, entry.entry_id)
    await async_remove_cache(hass, entry.entry_id)
    await async_remove_mosmix_store(hass, entry.entry_id)
    await _unregister_frames_path(hass, entry.entry_id)


async def _unregister_frames_path(hass: HomeAssistant, entry_id: str) -> None:
    """Drop the frames static route and delete its cache directory."""
    registered = hass.data.get(_FRAMES_PATH_REGISTERED_KEY)
    if registered is not None:
        registered.discard(entry_id)

    if hass.http is not None:
        try:
            router = hass.http.app.router
            url = frames_url_prefix(entry_id)
            # HA registers TWO resources per static path: a StaticResource for
            # file serving plus a PlainResource route. Both carry the same
            # canonical, so remove every match instead of stopping at the
            # first one (a leftover route kept answering after removal).
            for resource in list(router.resources()):
                if getattr(resource, "canonical", None) != url:
                    continue
                # aiohttp's UrlDispatcher has no public unregister; removing
                # from both the index and the resource list is the documented
                # inverse of register_resource().
                try:
                    router.unindex_resource(resource)
                except (KeyError, ValueError):
                    pass
                try:
                    router._resources.remove(resource)
                except ValueError:
                    pass
        except Exception as exc:  # cleanup is best-effort
            _LOGGER.debug("Frames route unregister failed for %s: %s", entry_id, exc)

    cache_dir = frames_cache_dir(hass.config.path(""), entry_id)
    await asyncio.to_thread(shutil.rmtree, cache_dir, True)


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)

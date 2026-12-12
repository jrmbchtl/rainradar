from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
from pathlib import Path
import re
import shutil
from typing import TYPE_CHECKING

from awesomeversion import AwesomeVersion
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform, __version__ as HA_VERSION
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.setup import async_when_setup

from .const import (
    CONF_DEVICE_TRACKER,
    CONF_DEVICE_TRACKERS,
    CONF_ENABLE_AIR_QUALITY,
    CONF_ENABLE_FORECAST,
    CONF_ENABLE_UV,
    CONF_ENABLE_WARNINGS,
    CONF_LOCATIONS,
    CONF_ZONES,
    DOMAIN,
    INTEGRATION_VERSION,
    WEATHERNEXT_OPTION_KEYS,
    LocationSpec,
    frames_cache_dir,
    frames_url_prefix,
    normalize_entity_list,
    resolve_location_specs,
)
from .station_mapping import DWDStation

if TYPE_CHECKING:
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
# CAMS via the Copernicus ADS was replaced in 0.8.0 by the same CAMS data
# served by Open-Meteo's air-quality endpoint (no account, no cdsapi).
REMOVED_CAMS_OPTION_KEYS = ("enable_cams_uv", "cams_api_token")

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class RainradarEntryData:
    """Runtime data for a rainradar config entry."""

    weather_coordinator: WeatherDataCoordinator
    radar_coordinator: RadarDataCoordinator
    stations: list[DWDStation] = field(default_factory=list)
    locations: list[LocationSpec] = field(default_factory=list)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    if AwesomeVersion(HA_VERSION) < AwesomeVersion("2026.12.2"):
        _LOGGER.error("Rainradar requires Home Assistant Core 2026.12.2 or newer")
        return False
    async_when_setup(hass, "frontend", _register_card)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    from .radar_coordinator import RadarDataCoordinator
    from .weather_coordinator import WeatherDataCoordinator

    stations: list[DWDStation] = []
    weather_coordinator = WeatherDataCoordinator(hass, entry, stations)
    radar_coordinator = RadarDataCoordinator(hass, entry)
    # Resolve once here; platforms consume runtime_data.locations instead of
    # re-resolving zones/trackers again for every platform.
    location_specs = resolve_location_specs(hass, entry, include_unavailable=True)

    entry.runtime_data = RainradarEntryData(
        weather_coordinator=weather_coordinator,
        radar_coordinator=radar_coordinator,
        stations=stations,
        locations=location_specs,
    )

    await _register_frames_path(hass, entry.entry_id)

    await weather_coordinator.async_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_create_background_task(
        hass,
        radar_coordinator.async_refresh(),
        f"{DOMAIN}_initial_radar_refresh_{entry.entry_id}",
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
    if entry.version > 8:
        # Downgrade from a future version: not supported.
        return False

    if entry.version < 3:
        if entry.version == 1:
            data = {**entry.data}
            options = {**entry.options}
            if CONF_ZONES not in options:
                options[CONF_ZONES] = options.pop(CONF_LOCATIONS, [])
            options.setdefault(CONF_DEVICE_TRACKERS, [])
            legacy_tracker = options.get(CONF_DEVICE_TRACKER)
            if legacy_tracker and not options[CONF_DEVICE_TRACKERS]:
                options[CONF_DEVICE_TRACKERS] = [legacy_tracker]
            hass.config_entries.async_update_entry(
                entry, data=data, options=options, version=2
            )

        # v2 -> v3: the optional-source toggles did not exist; defaults
        # (all enabled) are applied so the flow only shows them when opened.
        # v1 entries that skipped the v2 toggle defaults get them here too.
        options = {**entry.options}
        for toggle in (
            CONF_ENABLE_FORECAST,
            CONF_ENABLE_UV,
            CONF_ENABLE_WARNINGS,
            CONF_ENABLE_AIR_QUALITY,
        ):
            options.setdefault(toggle, True)
        hass.config_entries.async_update_entry(entry, options=options, version=3)

    if entry.version < 5:
        # v3/v4 -> v5: WeatherNext 3 support was removed entirely. Drop its
        # option keys — the coordinator, sensors and overlay no longer exist,
        # so leaving them behind only confuses diagnostics. Its Google
        # credentials are removed with the whole credential store in v7.
        options = {**entry.options}
        for key in WEATHERNEXT_OPTION_KEYS:
            options.pop(key, None)
        hass.config_entries.async_update_entry(entry, options=options, version=5)

    if entry.version < 6:
        # v5 -> v6: ICON-EU precipitation was removed. The option drove a
        # fetcher whose upstream DWD path 404s and whose experimental GRIB
        # parser never returned a value, so it is dropped rather than left to
        # rot in diagnostics.
        options = {**entry.options}
        for key in OBSOLETE_OPTION_KEYS:
            options.pop(key, None)
        hass.config_entries.async_update_entry(entry, options=options, version=6)

    if entry.version < 7:
        # v6 -> v7: CAMS is now served by Open-Meteo's air-quality endpoint
        # (same CAMS uvbed data, no account). The ADS token, the credential
        # store and the CAMS cache are dead weight, and the non-secret
        # credential handle is meaningless.
        from homeassistant.helpers.storage import Store

        options = {**entry.options}
        # CAMS used to be a separate toggle; fold it into the Open-Meteo UV
        # toggle so users who relied on CAMS keep their UV entities.
        if options.get("enable_cams_uv"):
            options[CONF_ENABLE_UV] = True
        for key in REMOVED_CAMS_OPTION_KEYS:
            options.pop(key, None)
        data = {
            k: v for k, v in entry.data.items() if k != "credentials_key"
        }
        hass.config_entries.async_update_entry(
            entry, options=options, data=data, version=7
        )
        # The store only ever held CAMS/WeatherNext secrets, so deleting it
        # wholesale is safe (and removes WN leftovers from v3/v4 entries).
        await Store(hass, 1, f"{DOMAIN}_credentials", private=True).async_remove()
        await Store(
            hass, 1, f"{DOMAIN}_cams_{entry.entry_id}", private=True
        ).async_remove()

    if entry.version < 8:
        from homeassistant.helpers import entity_registry as er

        prefix = f"{DOMAIN}_"
        scoped = f"{prefix}{entry.entry_id}_"

        @callback
        def scope_unique_id(entity: er.RegistryEntry) -> dict[str, str] | None:
            uid = entity.unique_id
            if entity.platform != DOMAIN or not uid.startswith(prefix) or uid.startswith(scoped):
                return None
            return {"new_unique_id": scoped + uid.removeprefix(prefix)}

        await er.async_migrate_entries(hass, entry.entry_id, scope_unique_id)
        options = dict(entry.options)
        # Early migrations moved the whole locations list into the zone
        # selector, including named coordinates with no zone entity.
        zones = options.get(CONF_ZONES)
        if isinstance(zones, list) and (manual := [item for item in zones if isinstance(item, dict)]):
            locations = list(options.get(CONF_LOCATIONS, []))
            for location in manual:
                if location not in locations:
                    locations.append(location)
            options[CONF_LOCATIONS] = locations
            options[CONF_ZONES] = normalize_entity_list(zones)
        hass.config_entries.async_update_entry(entry, options=options, version=8)

    _LOGGER.info("Config entry %s migrated to version %s", entry.entry_id, entry.version)
    return True


async def _register_card(hass: HomeAssistant, _component: str = "frontend") -> None:
    """Serve the versioned bundle; register it in storage or as a frontend module."""
    if hass.data.get(_CARD_REGISTERED_KEY) or hass.http is None:
        return
    from homeassistant.components import frontend
    from homeassistant.components.http import StaticPathConfig
    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.lovelace.resources import ResourceStorageCollection

    card_path = Path(__file__).parent / "frontend" / "dist" / "rainradar-card.js"
    url = f"/{DOMAIN}/v{INTEGRATION_VERSION}/rainradar-card.js"
    await hass.http.async_register_static_paths([StaticPathConfig(url, str(card_path), cache_headers=False)])
    lovelace = hass.data.get(LOVELACE_DATA)
    resources = lovelace.resources if lovelace else None
    if isinstance(resources, ResourceStorageCollection):
        # This public method also loads a not-yet-initialized storage collection.
        await resources.async_get_info()
        items = resources.async_items()
        current = next((item for item in items if item["url"] == url), None)
        if current is None:
            await resources.async_create_item({"res_type": "js", "url": url})
        elif current["type"] != "js":
            await resources.async_update_item(current["id"], {"res_type": "js"})
        for item in items:
            if (not current or item["id"] != current["id"]) and re.fullmatch(
                r"/rainradar/(?:v[\d.]+/)?rainradar-card\.js(?:\?.*)?", item["url"]
            ):
                await resources.async_delete_item(item["id"])
    elif not resources or not any(item["url"] == url for item in resources.async_items()):
        # YAML resources belong to the user. The frontend helper adds a module.
        frontend.add_extra_js_url(hass, url)
    hass.data[_CARD_REGISTERED_KEY] = True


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
    cache_dir = frames_cache_dir(hass.config.path(""), entry_id)
    await asyncio.to_thread(cache_dir.mkdir, parents=True, exist_ok=True)
    url = frames_url_prefix(entry_id)

    from homeassistant.components.http import StaticPathConfig

    await hass.http.async_register_static_paths(
        [StaticPathConfig(url, str(cache_dir), cache_headers=False)]
    )
    registered.add(entry_id)
    _LOGGER.debug("Rainradar: frames static path registered for %s", entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        from .openmap_bridge import async_unregister_overlay

        await async_unregister_overlay(hass, entry)
        entry.runtime_data = None
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clean up everything this entry owns when the user deletes it.

    Unload deliberately keeps the frame cache (a reload re-uses it), so the
    persisted MOSMIX result, frames route and frame directory are released here.
    """
    from .radar_coordinator import async_remove_mosmix_store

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

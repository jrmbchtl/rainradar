"""Credential storage for rainradar's optional data sources.

The ADS API token (CAMS) lives in a dedicated HA Store
(``.storage/rainradar_credentials``) instead of config entry options so it never
shows up in entry dumps or diagnostics.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_KEY = f"{DOMAIN}_credentials"
STORAGE_VERSION = 1


def _store(hass: HomeAssistant) -> Store:
    return Store(hass, STORAGE_VERSION, STORAGE_KEY, private=True)


async def async_get_credentials(hass: HomeAssistant, entry_id: str) -> dict[str, Any]:
    """Return the credential dict for one config entry (may be empty)."""
    data = await _store(hass).async_load() or {}
    return data.get(entry_id, {})


async def async_save_credentials(
    hass: HomeAssistant, entry_id: str, credentials: dict[str, Any]
) -> None:
    """Persist credentials for one entry, preserving other entries."""
    store = _store(hass)
    data = await store.async_load() or {}
    data = {**data, entry_id: credentials}
    await store.async_save(data)


async def async_remove_credentials(hass: HomeAssistant, entry_id: str) -> None:
    """Drop credentials for one entry."""
    store = _store(hass)
    data = await store.async_load() or {}
    if entry_id in data:
        data = {k: v for k, v in data.items() if k != entry_id}
        await store.async_save(data)


async def async_remove_credential_keys(
    hass: HomeAssistant, entry_id: str, keys: tuple[str, ...]
) -> None:
    """Drop individual credential keys for one entry, keeping the rest.

    Used by migration to remove credentials for a feature that no longer
    exists without discarding credentials that are still in use (e.g. CAMS).
    """
    store = _store(hass)
    data = await store.async_load() or {}
    creds = data.get(entry_id)
    if not isinstance(creds, dict):
        return
    remaining = {k: v for k, v in creds.items() if k not in keys}
    if remaining == creds:
        return
    data[entry_id] = remaining
    await store.async_save(data)


async def async_copy_flow_credentials(
    hass: HomeAssistant, flow_id: str, entry_id: str
) -> None:
    """Re-key credentials saved during the user flow to the new entry id."""
    store = _store(hass)
    data = await store.async_load() or {}
    if flow_id in data:
        data[entry_id] = data.pop(flow_id)
        await store.async_save(data)


async def async_adopt_flow_credentials(
    hass: HomeAssistant, flow_key: str | None, entry_id: str
) -> None:
    """Move credentials from a flow-keyed bucket onto the entry id.

    HA 2026.x has no ``ConfigEntry.flow_id``, so the config flow records its
    flow id in the entry ``data`` (as a non-secret handle) and setup calls this
    to adopt the secret. Without it the CAMS token stayed in the flow bucket
    forever and the coordinator was never created.
    """
    if not flow_key or flow_key == entry_id:
        return
    await async_copy_flow_credentials(hass, flow_key, entry_id)


async def async_adopt_orphan_credentials(
    hass: HomeAssistant, entry_id: str, known_entry_ids: set[str]
) -> bool:
    """Recover credentials stranded under a flow id by an older release.

    Entries created before the flow-id handle existed have no way to name
    their flow bucket. If — and only if — exactly one credential bucket in the
    store does not belong to a live entry, it is unambiguous and can be moved
    onto this entry. Returns True when something was adopted.
    """
    store = _store(hass)
    data = await store.async_load() or {}
    if data.get(entry_id):
        return False
    orphans = {
        key: value
        for key, value in data.items()
        if key not in known_entry_ids and isinstance(value, dict) and value
    }
    if len(orphans) != 1:
        return False
    orphan_key, credentials = next(iter(orphans.items()))
    data[entry_id] = credentials
    data.pop(orphan_key, None)
    await store.async_save(data)
    _LOGGER.info("Adopted orphaned rainradar credentials onto %s", entry_id)
    return True

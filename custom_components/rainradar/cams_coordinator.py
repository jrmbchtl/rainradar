"""CAMS UV background coordinator.

Checks every 2h whether a new CAMS run (00/12 UTC, available by 10:00/22:00)
has landed and fetches it once. The last good series is persisted, so a restart
inside the same run window re-uses it instead of queueing another ADS request
(the ADS queue can take many minutes).
"""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from . import cams
from .const import (
    CAMS_UPDATE_INTERVAL,
    DOMAIN,
    resolve_location_specs,
)

_LOGGER = logging.getLogger(__name__)
_CACHE_VERSION = 1


def _cache_store(hass: HomeAssistant, entry_id: str) -> Store:
    return Store(hass, _CACHE_VERSION, f"{DOMAIN}_cams_{entry_id}", private=True)


def _point_key(lat: float, lon: float) -> str:
    return f"{round(lat, 4)},{round(lon, 4)}"


async def async_remove_cache(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the persisted CAMS series for a removed entry."""
    await _cache_store(hass, entry_id).async_remove()


class CamsCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Twice-daily CAMS UV index fetch for all configured locations."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        credentials: dict[str, Any],
    ) -> None:
        self.entry = entry
        self._credentials = credentials
        self._store = _cache_store(hass, entry.entry_id)
        self._persisted: dict[str, Any] | None = None
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_cams",
            update_interval=timedelta(seconds=CAMS_UPDATE_INTERVAL),
        )

    @property
    def _session(self):
        return aiohttp_client.async_get_clientsession(self.hass)

    async def _load_persisted(self) -> dict[str, Any]:
        if self._persisted is None:
            stored = await self._store.async_load()
            self._persisted = stored if isinstance(stored, dict) else {}
        return self._persisted

    async def _async_update_data(self) -> dict[str, Any]:
        runtime = getattr(self.entry, "runtime_data", None)
        spec_list = getattr(runtime, "locations", None) or resolve_location_specs(
            self.hass, self.entry
        )
        if not spec_list:
            return {"locations": {}, "run_time": None}

        run_time = cams.current_run().isoformat()
        persisted = await self._load_persisted()

        # A restart inside the same run window must not queue a new request.
        if (
            persisted.get("run_time") == run_time
            and isinstance(persisted.get("points"), dict)
            and persisted["points"]
        ):
            return {
                "locations": {
                    spec.loc_key: persisted["points"].get(
                        _point_key(spec.latitude, spec.longitude), []
                    )
                    for spec in spec_list
                },
                "run_time": run_time,
            }

        locations = [(spec.latitude, spec.longitude) for spec in spec_list]
        result = await cams.fetch_cams_uv(
            self._session,
            self._credentials["cams_api_token"],
            locations,
        )
        if result is None:
            # Keep the last good series (memory, then disk) on fetch failure.
            if persisted.get("points"):
                _LOGGER.debug("CAMS UV fetch failed; using persisted series")
                return {
                    "locations": {
                        spec.loc_key: persisted["points"].get(
                            _point_key(spec.latitude, spec.longitude), []
                        )
                        for spec in spec_list
                    },
                    "run_time": persisted.get("run_time"),
                }
            if self.data and self.data.get("locations"):
                _LOGGER.debug("CAMS UV fetch failed; retaining previous series")
                return self.data
            return {"locations": {}, "run_time": None}

        # Re-key by the rounded point key so grid-snapped values cannot be
        # lost to float equality on the raw coordinate tuple.
        fetched = {
            _point_key(lat, lon): series for (lat, lon), series in result.items()
        }
        points = {
            _point_key(spec.latitude, spec.longitude): fetched.get(
                _point_key(spec.latitude, spec.longitude), []
            )
            for spec in spec_list
        }
        self._persisted = {"run_time": run_time, "points": points}
        await self._store.async_save(self._persisted)

        return {
            "locations": {
                spec.loc_key: points[_point_key(spec.latitude, spec.longitude)]
                for spec in spec_list
            },
            "run_time": run_time,
        }

---
name: gortex-tests-2-dirs-values
description: "Work in the tests +2 dirs · values area — 76 symbols across 11 files (87% cohesion)"
---

# tests +2 dirs · values

76 symbols | 11 files | 87% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/__init__.py`
- `custom_components/rainradar/sensor.py`
- `external-call::dep:homeassistant.helpers.storage.Store`
- `external-call::dep:pytest_homeassistant_custom_component.common.MockConfigEntry`
- `tests/conftest.py`
- `tests/test_config_flow.py`
- `tests/test_fixes.py`
- `tests/test_init.py`
- `tests/test_sensor.py`
- `tests/test_uv.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | unittest.mock.patch, values, patch, _patch |
| `custom_components/rainradar/__init__.py` | async_setup, hass, config |
| `custom_components/rainradar/sensor.py` | _enabled_sensor_keys, entry |
| `external-call::dep:homeassistant.helpers.storage.Store` | homeassistant.helpers.storage.Store |
| `external-call::dep:pytest_homeassistant_custom_component.common.MockConfigEntry` | pytest_homeassistant_custom_component.common.MockConfigEntry |
| `tests/conftest.py` | disable_external_http, v1_config_entry, mock_config_entry |
| `tests/test_config_flow.py` | test_scan_interval_bounds_enforced, hass, test_options_flow_roundtrip, hass |
| `tests/test_fixes.py` | hass_client_no_auth, test_sample_frames_decodes_each_frame_once, test_user_flow_creates_v7_entry_without_secrets, hass, test_enabled_sensor_keys_follows_toggles, ... |
| `tests/test_init.py` | session, session, _patch_network, test_v1_entry_migrates_to_v3, test_setup_and_unload_v2_entry, ... |
| `tests/test_sensor.py` | hass, station_id, test_weather_entity_available_at_zero_degrees, _fetch_obs |
| `tests/test_uv.py` | hass, test_coordinator_merges_air_quality_uv |

## Entry Points

- `tests/test_fixes.py::test_remove_entry_releases_persistent_state`
- `tests/test_fixes.py::test_mosmix_result_survives_restart`
- `tests/test_sensor.py::test_weather_entity_available_at_zero_degrees`
- `tests/test_uv.py::test_coordinator_merges_air_quality_uv`
- `tests/test_init.py::test_setup_creates_sensors_and_weather_entities`

## Connected Communities

- **tests +2 dirs · _get_zip_text** (4 cross-edges)
- **. +2 dirs · fetch_mosmix_forecasts** (2 cross-edges)
- **. +2 dirs · frames_cache_dir** (2 cross-edges)
- **. +2 dirs · _setup** (1 cross-edges)
- **rainradar +1 dirs · async_remove_entry** (1 cross-edges)
- **rainradar +2 dirs · _async_update_data** (1 cross-edges)
- **rainradar +2 dirs · fetch_openmeteo_uv** (1 cross-edges)
- **. +1 dirs · _register_card** (1 cross-edges)
- **rainradar +2 dirs · __init__** (1 cross-edges)
- **. +2 dirs · test_get_mosmix_station_ids_fre…** (1 cross-edges)
- **. +1 dirs · _neutralize_png_inplace** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-61")
explore(operation:"context", task:"understand tests +2 dirs · values", format:"gcx")
relations(operation:"usages", target:{symbol:"tests/test_fixes.py::test_remove_entry_releases_persistent_state"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

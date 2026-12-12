---
name: gortex-tests-2-dirs-get-zip-text
description: "Work in the tests +2 dirs · _get_zip_text area — 37 symbols across 6 files (72% cohesion)"
---

# tests +2 dirs · _get_zip_text

37 symbols | 6 files | 72% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/weather_coordinator.py`
- `tests/mosmix_fixtures.py`
- `tests/test_config_flow.py`
- `tests/test_fixes.py`
- `tests/test_mosmix.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | ZipFile, startswith, zipfile, io.BytesIO, io, ... |
| `custom_components/rainradar/weather_coordinator.py` | station_id, _fetch_obs, health_state, _fetch_product, product, ... |
| `tests/mosmix_fixtures.py` | build_kmz, kml_bytes |
| `tests/test_config_flow.py` | test_user_flow_basic_submit_creates_entry_with_defaults, hass |
| `tests/test_fixes.py` | test_cdc_10min_is_never_cached, hass, name, _zip_with_text, text, ... |
| `tests/test_mosmix.py` | test_stream_parse_indexes_all_stations |

## Entry Points

- `tests/test_fixes.py::test_cdc_cache_skips_refetch_and_handles_304`
- `tests/test_fixes.py::test_cdc_10min_is_never_cached`
- `tests/test_mosmix.py::test_stream_parse_indexes_all_stations`
- `tests/test_config_flow.py::test_user_flow_basic_submit_creates_entry_with_defaults`

## Connected Communities

- **rainradar +2 dirs · _async_update_data** (6 cross-edges)
- **. +2 dirs · test_get_mosmix_station_ids_fre…** (5 cross-edges)
- **tests +2 dirs · values** (4 cross-edges)
- **rainradar +1 dirs · _parse_last_row** (4 cross-edges)
- **rainradar +2 dirs · pop** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-17")
explore(operation:"context", task:"understand tests +2 dirs · _get_zip_text", format:"gcx")
relations(operation:"usages", target:{symbol:"tests/test_fixes.py::test_cdc_cache_skips_refetch_and_handles_304"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

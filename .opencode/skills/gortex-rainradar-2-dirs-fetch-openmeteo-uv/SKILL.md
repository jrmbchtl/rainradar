---
name: gortex-rainradar-2-dirs-fetch-openmeteo-uv
description: "Work in the rainradar +2 dirs · fetch_openmeteo_uv area — 29 symbols across 8 files (72% cohesion)"
---

# rainradar +2 dirs · fetch_openmeteo_uv

29 symbols | 8 files | 72% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/const.py`
- `custom_components/rainradar/openmeteo.py`
- `custom_components/rainradar/radar_coordinator.py`
- `custom_components/rainradar/weather_coordinator.py`
- `tests/test_card.py`
- `tests/test_fixes.py`
- `tests/test_uv.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | timestamp, replace |
| `custom_components/rainradar/const.py` | r, g, pixel_intensity, b |
| `custom_components/rainradar/openmeteo.py` | fetch_openmeteo_uv, lon, session, lat |
| `custom_components/rainradar/radar_coordinator.py` | _close_slot, _frame_timestamp, end, pixels, ts, ... |
| `custom_components/rainradar/weather_coordinator.py` | loc, _fetch_uv |
| `tests/test_card.py` | test_pixel_intensity_known_colors |
| `tests/test_fixes.py` | test_slots_from_pixels_closes_gap_and_totals |
| `tests/test_uv.py` | now, test_fetch_uv_returns_none_without_hourly_data, test_fetch_uv_returns_none_on_http_error, test_fetch_uv_keeps_clear_sky_when_uv_is_null, test_fetch_uv_parses_series_and_current_value, ... |

## Entry Points

- `tests/test_uv.py::test_fetch_uv_parses_series_and_current_value`
- `tests/test_uv.py::test_fetch_uv_requests_air_quality_endpoint`
- `tests/test_uv.py::test_fetch_uv_keeps_clear_sky_when_uv_is_null`

## Connected Communities

- **rainradar +2 dirs · _async_update_data** (10 cross-edges)
- **rainradar +2 dirs · append** (5 cross-edges)
- **. +2 dirs · fetch_mosmix_forecasts** (1 cross-edges)
- **. +2 dirs · test_get_mosmix_station_ids_fre…** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-72")
explore(operation:"context", task:"understand rainradar +2 dirs · fetch_openmeteo_uv", format:"gcx")
relations(operation:"usages", target:{symbol:"tests/test_uv.py::test_fetch_uv_parses_series_and_current_value"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

---
name: gortex-rainradar-2-dirs-async-update-data
description: "Work in the rainradar +2 dirs · _async_update_data area — 62 symbols across 11 files (69% cohesion)"
---

# rainradar +2 dirs · _async_update_data

62 symbols | 11 files | 69% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/const.py`
- `custom_components/rainradar/openmeteo.py`
- `custom_components/rainradar/radar_coordinator.py`
- `custom_components/rainradar/sensor.py`
- `custom_components/rainradar/warnings.py`
- `custom_components/rainradar/weather_coordinator.py`
- `external-call::dep:homeassistant.helpers.aiohttp_client`
- `external-call::dep:homeassistant.helpers.update_coordinator.UpdateFailed`
- `tests/test_fixes.py`
- `tests/test_uv.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | isoformat, items, create_task, asyncio, datetime.timedelta, ... |
| `custom_components/rainradar/const.py` | temp_c, apparent_temperature, humidity_pct, wind_kmh |
| `custom_components/rainradar/openmeteo.py` | session, lat, lon, session, lon, ... |
| `custom_components/rainradar/radar_coordinator.py` | _fetch_due, _generate_radar_timestamps, _try_warnings, _try_air_quality, _evict_old_frames_sync, ... |
| `custom_components/rainradar/sensor.py` | extra_state_attributes |
| `custom_components/rainradar/warnings.py` | session, fetch_dwd_warnings |
| `custom_components/rainradar/weather_coordinator.py` | _async_update_data, lat, loc_key, lon, _fetch_om |
| `external-call::dep:homeassistant.helpers.aiohttp_client` | homeassistant.helpers.aiohttp_client |
| `external-call::dep:homeassistant.helpers.update_coordinator.UpdateFailed` | homeassistant.helpers.update_coordinator.UpdateFailed |
| `tests/test_fixes.py` | test_interpolate_4h_returns_points_only_between_samples |
| `tests/test_uv.py` | json |

## Entry Points

- `custom_components/rainradar/weather_coordinator.py::WeatherDataCoordinator._async_update_data`
- `custom_components/rainradar/radar_coordinator.py::RadarDataCoordinator._async_update_data`
- `custom_components/rainradar/openmeteo.py::fetch_openmeteo_weather`
- `custom_components/rainradar/radar_coordinator.py::RadarDataCoordinator._evict_old_frames_sync`
- `custom_components/rainradar/sensor.py::RainradarLocationSensor.extra_state_attributes`

## Connected Communities

- **rainradar +2 dirs · append** (10 cross-edges)
- **rainradar +2 dirs · fetch_openmeteo_uv** (7 cross-edges)
- **. +2 dirs · test_get_mosmix_station_ids_fre…** (3 cross-edges)
- **tests +2 dirs · _get_zip_text** (3 cross-edges)
- **. +2 dirs · _warning** (3 cross-edges)
- **rainradar +2 dirs · make_station** (2 cross-edges)
- **rainradar +2 dirs · pop** (2 cross-edges)
- **. +1 dirs · _download_frame** (2 cross-edges)
- **. +2 dirs · fetch_mosmix_forecasts** (2 cross-edges)
- **. +1 dirs · _neutralize_png_inplace** (1 cross-edges)
- **rainradar · resolve_condition** (1 cross-edges)
- **. +2 dirs · mercator_bbox** (1 cross-edges)
- **. +2 dirs · fetch_stations** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-15")
explore(operation:"context", task:"understand rainradar +2 dirs · _async_update_data", format:"gcx")
relations(operation:"usages", target:{symbol:"custom_components/rainradar/weather_coordinator.py::WeatherDataCoordinator._async_update_data"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

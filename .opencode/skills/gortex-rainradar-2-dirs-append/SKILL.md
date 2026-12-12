---
name: gortex-rainradar-2-dirs-append
description: "Work in the rainradar +2 dirs · append area — 51 symbols across 8 files (73% cohesion)"
---

# rainradar +2 dirs · append

51 symbols | 8 files | 73% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/const.py`
- `custom_components/rainradar/radar_coordinator.py`
- `custom_components/rainradar/sensor.py`
- `custom_components/rainradar/weather.py`
- `external-call::dep:homeassistant.components.sensor.SensorEntityDescription`
- `external-call::dep:homeassistant.components.weather.WeatherEntityFeature`
- `tests/test_fixes.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | bisect.bisect_left, fromtimestamp, append, lower, bisect_left, ... |
| `custom_components/rainradar/const.py` | location_slug, name, entry, hass, resolve_location_specs, ... |
| `custom_components/rainradar/radar_coordinator.py` | entries, _interpolate_hourly_to_4h, now_ts |
| `custom_components/rainradar/sensor.py` | entry, async_setup_entry, hass, async_add_entities |
| `custom_components/rainradar/weather.py` | entries, async_add_entities, _derive_condition, hourly, _attach_uv, ... |
| `external-call::dep:homeassistant.components.sensor.SensorEntityDescription` | homeassistant.components.sensor.SensorEntityDescription |
| `external-call::dep:homeassistant.components.weather.WeatherEntityFeature` | homeassistant.components.weather.WeatherEntityFeature |
| `tests/test_fixes.py` | path, session, ids, _fetch, _open |

## Entry Points

- `custom_components/rainradar/sensor.py::async_setup_entry`
- `custom_components/rainradar/weather.py::RainradarWeatherEntity.async_forecast_daily`

## Connected Communities

- **rainradar +1 dirs · RainradarWeatherEntity** (6 cross-edges)
- **rainradar +2 dirs · _async_update_data** (4 cross-edges)
- **. +1 dirs · _build_schema** (3 cross-edges)
- **rainradar +2 dirs · fetch_openmeteo_uv** (3 cross-edges)
- **rainradar · resolve_condition** (1 cross-edges)
- **. +2 dirs · _setup** (1 cross-edges)
- **tests +2 dirs · values** (1 cross-edges)
- **rainradar +2 dirs · pop** (1 cross-edges)
- **. +2 dirs · fetch_mosmix_forecasts** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-13")
explore(operation:"context", task:"understand rainradar +2 dirs · append", format:"gcx")
relations(operation:"usages", target:{symbol:"custom_components/rainradar/sensor.py::async_setup_entry"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

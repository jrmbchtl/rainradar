---
name: gortex-rainradar-1-dirs-rainradarweatherentity
description: "Work in the rainradar +1 dirs · RainradarWeatherEntity area — 35 symbols across 2 files (84% cohesion)"
---

# rainradar +1 dirs · RainradarWeatherEntity

35 symbols | 2 files | 84% cohesion

## When to Use

Use this skill when working on files in:
- `custom_components/rainradar/weather.py`
- `tests/test_fixes.py`

## Key Files

| File | Symbols |
|------|---------|
| `custom_components/rainradar/weather.py` | wind_bearing, available, native_wind_speed, cloud_coverage, coordinator, ... |
| `tests/test_fixes.py` | test_attach_uv_is_copy_on_write, hass |

## Entry Points

- `custom_components/rainradar/weather.py::RainradarWeatherEntity.condition`
- `custom_components/rainradar/weather.py::RainradarWeatherEntity.extra_state_attributes`

## Connected Communities

- **rainradar +2 dirs · append** (2 cross-edges)
- **tests +2 dirs · values** (1 cross-edges)
- **rainradar · resolve_condition** (1 cross-edges)
- **rainradar +2 dirs · _async_update_data** (1 cross-edges)
- **. +2 dirs · fetch_mosmix_forecasts** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-14")
explore(operation:"context", task:"understand rainradar +1 dirs · RainradarWeatherEntity", format:"gcx")
relations(operation:"usages", target:{symbol:"custom_components/rainradar/weather.py::RainradarWeatherEntity.condition"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

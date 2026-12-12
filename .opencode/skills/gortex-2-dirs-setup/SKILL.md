---
name: gortex-2-dirs-setup
description: "Work in the . +2 dirs · _setup area — 27 symbols across 3 files (83% cohesion)"
---

# . +2 dirs · _setup

27 symbols | 3 files | 83% cohesion

## When to Use

Use this skill when working on files in:
- `custom_components/rainradar/sensor.py`
- `external-call::dep:homeassistant.helpers.entity_registry`
- `tests/test_sensor.py`

## Key Files

| File | Symbols |
|------|---------|
| `custom_components/rainradar/sensor.py` | _cleanup_deprecated_entities, slugs, hass |
| `external-call::dep:homeassistant.helpers.entity_registry` | homeassistant.helpers.entity_registry |
| `tests/test_sensor.py` | _setup, stations, hass, test_orphaned_weathernext_entities_are_removed_on_setup, test_uv_sensors_report_open_meteo_air_quality_data, ... |

## Entry Points

- `tests/test_sensor.py::test_uv_sensors_report_open_meteo_air_quality_data`
- `tests/test_sensor.py::test_orphaned_weathernext_entities_are_removed_on_setup`
- `tests/test_sensor.py::test_unique_ids_are_unique`

## Connected Communities

- **tests +2 dirs · values** (6 cross-edges)
- **rainradar +2 dirs · _async_update_data** (2 cross-edges)
- **tests +2 dirs · _get_zip_text** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-69")
explore(operation:"context", task:"understand . +2 dirs · _setup", format:"gcx")
relations(operation:"usages", target:{symbol:"tests/test_sensor.py::test_uv_sensors_report_open_meteo_air_quality_data"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

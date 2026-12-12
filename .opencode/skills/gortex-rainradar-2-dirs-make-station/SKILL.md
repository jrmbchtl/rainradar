---
name: gortex-rainradar-2-dirs-make-station
description: "Work in the rainradar +2 dirs · make_station area — 34 symbols across 6 files (80% cohesion)"
---

# rainradar +2 dirs · make_station

34 symbols | 6 files | 80% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/radar_coordinator.py`
- `custom_components/rainradar/station_mapping.py`
- `custom_components/rainradar/weather_coordinator.py`
- `tests/conftest.py`
- `tests/test_station_mapping.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | Lock, sort |
| `custom_components/rainradar/radar_coordinator.py` | _try_mosmix, by_location, _persist_mosmix |
| `custom_components/rainradar/station_mapping.py` | __init__, lat, products, find_nearest_station, stations, ... |
| `custom_components/rainradar/weather_coordinator.py` | entry, hass, stations, __init__ |
| `tests/conftest.py` | station_id, stations, name, lat, make_station, ... |
| `tests/test_station_mapping.py` | test_find_nearest_stations_returns_sorted_top_n, test_find_nearest_station_single, test_find_nearest_stations_empty_catalog |

## Entry Points

- `tests/test_station_mapping.py::test_find_nearest_stations_returns_sorted_top_n`
- `tests/conftest.py::stations`

## Connected Communities

- **. +2 dirs · test_get_mosmix_station_ids_fre…** (3 cross-edges)
- **rainradar +2 dirs · _async_update_data** (3 cross-edges)
- **. +2 dirs · _haversine** (3 cross-edges)
- **. +2 dirs · fetch_mosmix_forecasts** (2 cross-edges)
- **tests +2 dirs · values** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-47")
explore(operation:"context", task:"understand rainradar +2 dirs · make_station", format:"gcx")
relations(operation:"usages", target:{symbol:"tests/test_station_mapping.py::test_find_nearest_stations_returns_sorted_top_n"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

---
name: gortex-2-dirs-fetch-stations
description: "Work in the . +2 dirs · fetch_stations area — 16 symbols across 6 files (63% cohesion)"
---

# . +2 dirs · fetch_stations

16 symbols | 6 files | 63% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/station_mapping.py`
- `custom_components/rainradar/weather_coordinator.py`
- `external-call::stdlib:aiohttp`
- `tests/test_fixes.py`
- `tests/test_station_mapping.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | extend, rsplit, datetime |
| `custom_components/rainradar/station_mapping.py` | _parse_station_line, session, _is_active, bis_datum, products, ... |
| `custom_components/rainradar/weather_coordinator.py` | _ensure_stations |
| `external-call::stdlib:aiohttp` | aiohttp |
| `tests/test_fixes.py` | read |
| `tests/test_station_mapping.py` | test_parse_station_line_outside_bbox_skipped, test_parse_station_line_closed_station_skipped, test_is_active_formats |

## Connected Communities

- **rainradar +1 dirs · _parse_last_row** (3 cross-edges)
- **rainradar +2 dirs · append** (2 cross-edges)
- **rainradar +2 dirs · _async_update_data** (1 cross-edges)
- **tests +2 dirs · values** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-16")
explore(operation:"context", task:"understand . +2 dirs · fetch_stations", format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

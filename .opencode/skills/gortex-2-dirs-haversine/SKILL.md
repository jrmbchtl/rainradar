---
name: gortex-2-dirs-haversine
description: "Work in the . +2 dirs · _haversine area — 14 symbols across 3 files (89% cohesion)"
---

# . +2 dirs · _haversine

14 symbols | 3 files | 89% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/station_mapping.py`
- `tests/test_station_mapping.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | cos, radians, isclose, sqrt, atan2, ... |
| `custom_components/rainradar/station_mapping.py` | lat2, lat1, lon2, lon1, _haversine |
| `tests/test_station_mapping.py` | test_haversine_known_distance, test_haversine_symmetric |

## How to Explore

```
analyze(operation:"communities", id:"community-40")
explore(operation:"context", task:"understand . +2 dirs · _haversine", format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

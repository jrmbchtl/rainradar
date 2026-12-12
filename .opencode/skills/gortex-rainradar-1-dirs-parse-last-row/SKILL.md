---
name: gortex-rainradar-1-dirs-parse-last-row
description: "Work in the rainradar +1 dirs · _parse_last_row area — 19 symbols across 3 files (75% cohesion)"
---

# rainradar +1 dirs · _parse_last_row

19 symbols | 3 files | 75% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/mosmix.py`
- `custom_components/rainradar/weather_coordinator.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | iterparse, split, strip, xml.etree.ElementTree, index, ... |
| `custom_components/rainradar/mosmix.py` | _parse_mosmix_kml_stream, kmz, _stream, wanted, kml_name, ... |
| `custom_components/rainradar/weather_coordinator.py` | text, keys, _parse_last_row, transforms, cols |

## Connected Communities

- **. +2 dirs · test_get_mosmix_station_ids_fre…** (1 cross-edges)
- **rainradar +2 dirs · append** (1 cross-edges)
- **. +2 dirs · _warning** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-18")
explore(operation:"context", task:"understand rainradar +1 dirs · _parse_last_row", format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

---
name: gortex-rainradar-init-sensor-51
description: "Work in the rainradar · __init__ · sensor (51) area — 51 symbols across 1 files (94% cohesion)"
---

# rainradar · __init__ · sensor (51)

51 symbols | 1 files | 94% cohesion

## When to Use

Use this skill when working on files in:
- `custom_components/rainradar/sensor.py`

## Key Files

| File | Symbols |
|------|---------|
| `custom_components/rainradar/sensor.py` | RainradarStationsSensor, slug, entry, radar_coordinator, slug, ... |

## Entry Points

- `custom_components/rainradar/sensor.py::RainradarLocationSensor.native_value`

## How to Explore

```
analyze(operation:"communities", id:"community-12")
explore(operation:"context", task:"understand rainradar · __init__ · sensor (51)", format:"gcx")
relations(operation:"usages", target:{symbol:"custom_components/rainradar/sensor.py::RainradarLocationSensor.native_value"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

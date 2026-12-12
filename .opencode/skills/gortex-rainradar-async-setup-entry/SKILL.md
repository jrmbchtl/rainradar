---
name: gortex-rainradar-async-setup-entry
description: "Work in the rainradar · async_setup_entry area — 20 symbols across 2 files (80% cohesion)"
---

# rainradar · async_setup_entry

20 symbols | 2 files | 80% cohesion

## When to Use

Use this skill when working on files in:
- `custom_components/rainradar/__init__.py`
- `custom_components/rainradar/openmap_bridge.py`

## Key Files

| File | Symbols |
|------|---------|
| `custom_components/rainradar/__init__.py` | hass, _initial_radar_refresh, entry_id, hass, entry, ... |
| `custom_components/rainradar/openmap_bridge.py` | entry, event, async_register_overlay, hass, hass, ... |

## Entry Points

- `custom_components/rainradar/__init__.py::async_setup_entry`

## Connected Communities

- **rainradar +2 dirs · pop** (1 cross-edges)
- **. +2 dirs · _warning** (1 cross-edges)
- **. +2 dirs · frames_cache_dir** (1 cross-edges)
- **rainradar +2 dirs · __init__** (1 cross-edges)
- **. +1 dirs · _register_card** (1 cross-edges)
- **rainradar +2 dirs · _async_update_data** (1 cross-edges)
- **rainradar +2 dirs · append** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-1")
explore(operation:"context", task:"understand rainradar · async_setup_entry", format:"gcx")
relations(operation:"usages", target:{symbol:"custom_components/rainradar/__init__.py::async_setup_entry"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

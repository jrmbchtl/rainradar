---
name: gortex-rainradar-1-dirs-async-remove-entry
description: "Work in the rainradar +1 dirs · async_remove_entry area — 13 symbols across 4 files (84% cohesion)"
---

# rainradar +1 dirs · async_remove_entry

13 symbols | 4 files | 84% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/__init__.py`
- `custom_components/rainradar/openmap_bridge.py`
- `custom_components/rainradar/radar_coordinator.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | remove, discard |
| `custom_components/rainradar/__init__.py` | hass, async_remove_entry, entry_id, hass, _unregister_frames_path, ... |
| `custom_components/rainradar/openmap_bridge.py` | hass, async_unregister_overlay |
| `custom_components/rainradar/radar_coordinator.py` | hass, async_remove_mosmix_store, entry_id |

## Connected Communities

- **. +2 dirs · frames_cache_dir** (1 cross-edges)
- **rainradar +2 dirs · __init__** (1 cross-edges)
- **rainradar +2 dirs · _async_update_data** (1 cross-edges)
- **tests +2 dirs · values** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-8")
explore(operation:"context", task:"understand rainradar +1 dirs · async_remove_entry", format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

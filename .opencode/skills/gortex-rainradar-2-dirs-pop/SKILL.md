---
name: gortex-rainradar-2-dirs-pop
description: "Work in the rainradar +2 dirs · pop area — 16 symbols across 5 files (76% cohesion)"
---

# rainradar +2 dirs · pop

16 symbols | 5 files | 76% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/__init__.py`
- `custom_components/rainradar/mosmix.py`
- `tests/test_fixes.py`
- `tests/test_init.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | setdefault, pop |
| `custom_components/rainradar/__init__.py` | async_migrate_entry, hass, entry |
| `custom_components/rainradar/mosmix.py` | _finalize_forecast, raw_fc, run_dt |
| `tests/test_fixes.py` | headers, url, responses, _FakeSession, __init__, ... |
| `tests/test_init.py` | hass, test_migrate_rejects_future_version |

## Entry Points

- `custom_components/rainradar/__init__.py::async_migrate_entry`

## Connected Communities

- **tests +2 dirs · values** (3 cross-edges)
- **rainradar +2 dirs · append** (2 cross-edges)
- **tests +2 dirs · _get_zip_text** (1 cross-edges)
- **rainradar +2 dirs · _async_update_data** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-7")
explore(operation:"context", task:"understand rainradar +2 dirs · pop", format:"gcx")
relations(operation:"usages", target:{symbol:"custom_components/rainradar/__init__.py::async_migrate_entry"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

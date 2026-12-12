---
name: gortex-1-dirs-build-schema
description: "Work in the . +1 dirs · _build_schema area — 21 symbols across 4 files (96% cohesion)"
---

# . +1 dirs · _build_schema

21 symbols | 4 files | 96% cohesion

## When to Use

Use this skill when working on files in:
- `custom_components/rainradar/config_flow.py`
- `custom_components/rainradar/const.py`
- `external-call::dep:homeassistant.helpers.selector`
- `external-call::stdlib:voluptuous`

## Key Files

| File | Symbols |
|------|---------|
| `custom_components/rainradar/config_flow.py` | user_input, RainradarConfigFlow, config_entry, device_trackers, RainradarOptionsFlow, ... |
| `custom_components/rainradar/const.py` | value, normalize_entity_list |
| `external-call::dep:homeassistant.helpers.selector` | homeassistant.helpers.selector |
| `external-call::stdlib:voluptuous` | voluptuous |

## Entry Points

- `custom_components/rainradar/config_flow.py::RainradarOptionsFlow.async_step_init`

## How to Explore

```
analyze(operation:"communities", id:"community-3")
explore(operation:"context", task:"understand . +1 dirs · _build_schema", format:"gcx")
relations(operation:"usages", target:{symbol:"custom_components/rainradar/config_flow.py::RainradarOptionsFlow.async_step_init"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

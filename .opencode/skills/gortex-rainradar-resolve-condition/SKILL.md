---
name: gortex-rainradar-resolve-condition
description: "Work in the rainradar · resolve_condition area — 13 symbols across 1 files (86% cohesion)"
---

# rainradar · resolve_condition

13 symbols | 1 files | 86% cohesion

## When to Use

Use this skill when working on files in:
- `custom_components/rainradar/const.py`

## Key Files

| File | Symbols |
|------|---------|
| `custom_components/rainradar/const.py` | dwd_ww, code, precipitation, cloud_cover, condition_from_dwd_ww, ... |

## How to Explore

```
analyze(operation:"communities", id:"community-4")
explore(operation:"context", task:"understand rainradar · resolve_condition", format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

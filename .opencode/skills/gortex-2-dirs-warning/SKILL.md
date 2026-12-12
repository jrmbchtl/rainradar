---
name: gortex-2-dirs-warning
description: "Work in the . +2 dirs · _warning area — 26 symbols across 3 files (92% cohesion)"
---

# . +2 dirs · _warning

26 symbols | 3 files | 92% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/warnings.py`
- `tests/test_warnings.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | add |
| `custom_components/rainradar/warnings.py` | _point_in_polygon, warning_level_from_warnings, warnings_list, warnings_list, lon, ... |
| `tests/test_warnings.py` | _warning, test_point_in_polygon_degenerate, test_resolve_warnings_none_or_empty, test_warning_level_highest_wins, test_point_in_polygon_outside, ... |

## Connected Communities

- **rainradar +2 dirs · append** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-73")
explore(operation:"context", task:"understand . +2 dirs · _warning", format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

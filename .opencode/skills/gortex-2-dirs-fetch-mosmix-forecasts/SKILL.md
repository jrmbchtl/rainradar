---
name: gortex-2-dirs-fetch-mosmix-forecasts
description: "Work in the . +2 dirs · fetch_mosmix_forecasts area — 30 symbols across 3 files (75% cohesion)"
---

# . +2 dirs · fetch_mosmix_forecasts

30 symbols | 3 files | 75% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/mosmix.py`
- `tests/test_mosmix.py`

## Key Files

| File | Symbols |
|------|---------|
| `` | strptime, MagicMock, AsyncMock, unittest.mock.MagicMock, unittest.mock.AsyncMock |
| `custom_components/rainradar/mosmix.py` | station_id, session, _candidate_urls, fetch_mosmix_forecast, session, ... |
| `tests/test_mosmix.py` | test_all_urls_fail_returns_none_with_warning, _get, _session_with_kmz, url, kmz_bytes, ... |

## Entry Points

- `tests/test_mosmix.py::test_latest_fallback_on_missing_run`

## Connected Communities

- **rainradar +2 dirs · _async_update_data** (4 cross-edges)
- **rainradar +2 dirs · pop** (3 cross-edges)
- **. +2 dirs · test_get_mosmix_station_ids_fre…** (2 cross-edges)
- **rainradar +2 dirs · fetch_openmeteo_uv** (2 cross-edges)
- **tests +2 dirs · _get_zip_text** (2 cross-edges)
- **rainradar +1 dirs · _parse_last_row** (1 cross-edges)
- **. +2 dirs · keys** (1 cross-edges)
- **. +2 dirs · fetch_stations** (1 cross-edges)

## How to Explore

```
analyze(operation:"communities", id:"community-64")
explore(operation:"context", task:"understand . +2 dirs · fetch_mosmix_forecasts", format:"gcx")
relations(operation:"usages", target:{symbol:"tests/test_mosmix.py::test_latest_fallback_on_missing_run"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

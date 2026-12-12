---
name: gortex-1-dirs-rainradarcard
description: "Work in the . +1 dirs · RainradarCard area — 63 symbols across 2 files (99% cohesion)"
---

# . +1 dirs · RainradarCard

63 symbols | 2 files | 99% cohesion

## When to Use

Use this skill when working on files in:
- ``
- `custom_components/rainradar/frontend/src/rainradar-card.js`

## Key Files

| File | Symbols |
|------|---------|
| `` | forEach, isArray, map, toLowerCase, push, ... |
| `custom_components/rainradar/frontend/src/rainradar-card.js` | _buildFrames, constructor, getCardSize, _framesSignature, _sanitizeColor, ... |

## Entry Points

- `custom_components/rainradar/frontend/src/rainradar-card.js::RainradarCard.connectedCallback`
- `custom_components/rainradar/frontend/src/rainradar-card.js::RainradarCard.render`
- `custom_components/rainradar/frontend/src/rainradar-card.js::RainradarCard.updated`

## How to Explore

```
analyze(operation:"communities", id:"community-6")
explore(operation:"context", task:"understand . +1 dirs · RainradarCard", format:"gcx")
relations(operation:"usages", target:{symbol:"custom_components/rainradar/frontend/src/rainradar-card.js::RainradarCard.connectedCallback"}, format:"gcx")
```

_`format: "gcx"` returns the [GCX1 compact wire format](../../docs/wire-format.md) — round-trippable, ~27% fewer tokens than JSON. Drop it for JSON output; agents using `@gortex/wire` or the Go `github.com/gortexhq/gcx-go` package decode either._

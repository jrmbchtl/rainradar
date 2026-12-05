# Rainradar

Rainradar is a [Home Assistant](https://www.home-assistant.io/) integration that brings the **Deutscher Wetterdienst (DWD)** rain radar and station data directly into your dashboard. It combines a Python backend with an embedded LitElement + Leaflet frontend card.

No API keys required for the core feature set — all radar and station data comes
from free DWD sources. The optional CAMS UV source needs its own free account;
see [CAMS all-sky UV](#cams-all-sky-uv-optional).

## Features

- **Server-prefetched radar frames** — the integration downloads the full 1200×900 composite PNG for each timestamp server-side, caches it under `<config>/rainradar/frames/<entry_id>/`, and serves it through a static path. The card plays back by swapping a single `L.imageOverlay` URL, so no parallel tile requests hit the browser and the radar aligns to the OSM base by construction. PNGs are post-processed (R==G==B pixels → alpha=0) so the OSM basemap shows through outside the radar coverage and on "no rain" areas.
- **5-min radar loop** — 2h past + 2h nowcast (RADVOR), 48 frames at 5-min cadence. The ICON-D2 hourly forecast is **not** included — its 1h cadence couldn't replace the 5-min nowcast without losing resolution, and forecast precision degrades past ~2h.
- **Companion legend card** — `rainradar-legend-card` shows the full 15-band DWD Niederschlagsradar color ramp (trace / light / moderate / heavy / extreme / violent) with mm/h ranges. Add it via the Lovelace card picker.
- **Station sensors** — temperature, humidity, wind speed/direction, precipitation per configured location, sourced from the nearest DWD station via haversine matching
- **Device tracker support** — optionally follow one or more tracked devices for dynamic per-location data
- **Smart location matching** — nearest DWD station automatically picked from the merged TU + FF + RR + KL catalogs
- **Multiple locations** — configure any number of zones and/or device_trackers in the options flow
- **Animation controls** — play/pause, timeline scrubber, ½× / 1× / 2× speed, recentre, zoom

## Data sources

| Source | Data |
|--------|------|
| DWD GeoServer WMS (`maps.dwd.de`) | `Niederschlagsradar` composite precipitation PNGs (2h past + 2h nowcast), full-extent 1200×900, EPSG:3857, 5-min cadence |
| DWD CDC OpenData (`opendata.dwd.de`) | Hourly station observations: temperature, humidity, wind, precipitation |
| DWD station catalog | TU + FF + RR + KL station coordinates for nearest-station matching |

The radar composite is Germany-only, but the integration asks the WMS for a bbox that extends well beyond the German border (longitudes -2…22, latitudes 42…60) so storms rolling in from France / the Atlantic don't hit a hard "cut-off" edge. Outside the German composite coverage the WMS returns transparent pixels and the OSM basemap shows through.

## Installation

### HACS (recommended)

1. Ensure [HACS](https://hacs.xyz/) is installed in your Home Assistant
2. Add this repository as a custom repository in HACS:
   - URL: `https://github.com/jorim/rainradar`
   - Category: Integration
3. Search for "Rainradar" in HACS and install
4. Restart Home Assistant

### Manual

1. Copy the `custom_components/rainradar/` directory to your Home Assistant `config/custom_components/` directory
2. Restart Home Assistant

## Configuration

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for "Rainradar"
3. Pick one or more **zones** to track (defaults to `zone.home` if it exists)
4. Optionally pick one or more **device trackers** for dynamic per-location data
5. Adjust the scan interval (default: 600 seconds, range 60–3600)

## CAMS all-sky UV (optional)

CAMS (Copernicus Atmosphere Monitoring Service) provides a biologically
effective UV dose that is more accurate than the Open-Meteo UV index, because it
accounts for the actual atmosphere rather than clear-sky conditions. It is off
by default.

1. Create a free [ADS](https://ads.atmosphere.copernicus.eu/) account.
2. Copy your API token from your ADS profile page (format
   `user@example.com:secretkey`).
3. Open the Rainradar **Configure** dialog, expand **Advanced / Experimental**,
   tick **CAMS all-sky UV index** and paste the token, then submit.

When CAMS UV is enabled it replaces the Open-Meteo `uv_index` sensor (both would
otherwise use the same unique ID).

## Troubleshooting

**The integration shows no radar frames.** DWD occasionally has WMS outages.
Frames are fetched in the background and retried on the next scan interval; the
`Radar Health` diagnostic sensor reports `off` while fetches fail.

**CAMS UV stays `unknown`.** New ADS runs are published twice a day (00 and 12
UTC, guaranteed by 10:00 / 22:00 UTC). A fresh token can also take a few minutes
to activate. The `CAMS credentials status` field in the options dialog shows
whether a token is stored.

## Dashboard card

After adding the integration, add the Rainradar card to any dashboard:

1. **Edit dashboard → Add card → Rainradar**
2. The card shows the DWD radar map with animation controls

### Card configuration

| Field | Description |
|-------|-------------|
| **Center map on entity** | A `zone.*` or `device_tracker.*` entity to recentre the map on |
| **Center marker color** | Hex / rgb color for the centre marker (default `#d32f2f`) |
| **Secondary markers** | List of additional `zone.*` / `device_tracker.*` entities to render as markers on the map (without recentring). Each has its own color. The map's size is set via the dashboard layout, not this card's config. |

The card's size is set via the dashboard layout (Sections grid or Panel) — there is no per-card height option any more, because a hard pixel height interacts badly with cards below in the grid.

### Card controls

| Control | Description |
|---------|-------------|
| **Play / Pause** | Start/stop radar animation |
| **Timeline slider** | Scrub through individual frames |
| **Zoom +/−** | Zoom controls (also available via scroll wheel on the map) |
| **Re-centre** | Jump back to the configured centre entity |

The three map controls (recentre, zoom in, zoom out) share a single control surface in the top-right corner with internal hairline dividers.

## Sensors

Each configured location creates the following sensors. The `frames` and `stations` sensors are integration-level (not per-location).

### Per-location sensors

| Sensor | Unit | Icon |
|--------|------|------|
| Temperature | °C | `mdi:thermometer` |
| Humidity | % | `mdi:water-percent` |
| Wind speed | km/h | `mdi:weather-windy` |
| Wind direction | ° | `mdi:compass` |
| Precipitation | mm/h | `mdi:weather-rainy` |
| Condition | — | `mdi:weather-cloudy` |

### Integration-level sensors

| Sensor | Purpose |
|--------|---------|
| `sensor.rainradar_radar_frames` | Exposes `attributes.frames = {past, nowcast}`, each a list of `{ts, url}` objects served from the per-entry static path. State = total frame count (48 when all caches populated). |
| `sensor.rainradar_stations` | State = number of DWD stations loaded into memory. Attributes are empty (the full ~1000-entry catalog was dropped in 0.3.6 because it exceeded the recorder's 16 KiB attribute cap and the card no longer renders station dots). |
| `sensor.rainradar_<location_name>` | One per configured location with the station snapshot and metadata. |

## Weather entity

A `weather.rainradar_<location_name>` entity is exposed per location. Hourly forecast entries merge MOSMIX-S over Open-Meteo, and daily/twice-daily forecasts come from Open-Meteo; entries without a DWD weather code get a condition derived from precipitation, cloud cover and temperature. When CAMS UV is enabled its all-sky UV index feeds the forecast's UV values. The current condition is derived from the latest observation.

## Development

```sh
# Install dev dependencies (the prebuild hook does this for you)
npm install

# Build frontend card (outputs custom_components/rainradar/frontend/dist/rainradar-card.js)
npm run build

# Watch mode for iterative development
npm run watch

# Copy to HA config for local testing
cp -r custom_components/rainradar /path/to/ha/config/custom_components/
# restart HA, then hard-reload browser (Lovelace caches card JS aggressively)
```

## License

MIT

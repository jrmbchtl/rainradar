# Rainradar

Rainradar is a [Home Assistant](https://www.home-assistant.io/) integration that brings the **Deutscher Wetterdienst (DWD)** rain radar and station data directly into your dashboard. It combines a Python backend with an embedded LitElement + Leaflet frontend card.

[![Version](https://img.shields.io/github/v/release/jrmbchtl/rainradar)](https://github.com/jrmbchtl/rainradar/releases)
![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.12.2%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

No API keys and no accounts required — radar and station data come from free
DWD sources, and the UV index comes from Open-Meteo's free air-quality endpoint
(which serves the CAMS global UV fields).

## Features

- **Server-prefetched radar frames** — the integration downloads the full 1200×900 composite PNG for each timestamp server-side, caches it under `<config>/rainradar/frames/<entry_id>/`, and serves it through a static path. The card plays back by swapping a single `L.imageOverlay` URL, so no parallel tile requests hit the browser and the radar aligns to the OSM base by construction. PNGs are post-processed (R==G==B pixels → alpha=0) so the OSM basemap shows through outside the radar coverage and on "no rain" areas.
- **5-min radar loop** — 2h past + 2h nowcast (RADVOR), 48 frames at 5-min cadence. The ICON-D2 hourly forecast is **not** included — its 1h cadence couldn't replace the 5-min nowcast without losing resolution, and forecast precision degrades past ~2h.
- **Companion legend card** — `rainradar-legend-card` shows the full 15-band DWD Niederschlagsradar color ramp (trace / light / moderate / heavy / extreme / violent) with mm/h ranges. Add it via the Lovelace card picker.
- **Station sensors** — temperature, humidity, wind speed/direction, precipitation per configured location, sourced from the nearest DWD station via haversine matching
- **Device tracker support** — optionally follow one or more tracked devices for dynamic per-location data
- **Station matching** — observations use the three nearest CDC stations, with the closest available reading taking priority. Forecasts use the separate MOSMIX station catalog.
- **Multiple locations** — configure any number of zones and/or device_trackers in the options flow
- **Animation controls** — play/pause, timeline scrubber, recentre, zoom

## Data sources

| Source | Data |
|--------|------|
| DWD GeoServer WMS (`maps.dwd.de`) | `Niederschlagsradar` composite precipitation PNGs (2h past + 2h nowcast), full-extent 1200×900, EPSG:3857, 5-min cadence |
| DWD CDC OpenData (`opendata.dwd.de`) | 10-minute, hourly and daily station observations, including precipitation rate, dew point, cloud cover, visibility and soil temperature |
| DWD MOSMIX-S | Hourly forecasts matched geographically using the separate MOSMIX station catalog and the valid times in each published KML |
| Open-Meteo forecast API | Current conditions and hourly/daily forecasts, including when the CDC catalog is unavailable |
| DWD WarnWetter | Severe weather warnings matched to each location |
| Open-Meteo Air Quality API (`air-quality-api.open-meteo.com`) | Hourly UV index (`uv_index`) and clear-sky UV index (`uv_index_clear_sky`) from the CAMS global model, 5-day horizon |

The radar composite is Germany-only, but the integration asks the WMS for a bbox that extends well beyond the German border (longitudes -2…22, latitudes 42…60) so storms rolling in from France / the Atlantic don't hit a hard "cut-off" edge. Outside the German composite coverage the WMS returns transparent pixels and the OSM basemap shows through.

## Installation

Requires **Home Assistant Core 2026.12.2 or newer**, including for manual installs.

### Marketplace (recommended)

The Marketplace is built into Home Assistant 2026.11 and newer, where it replaces
HACS. There is nothing to install first.

1. Go to **Settings → Marketplace** and accept the community-content warning on
   first use.
2. Search for "Rainradar". If it is not in the catalog yet, select
   **Add from link** in the top-right corner, enter
   `https://github.com/jrmbchtl/rainradar`, and add it as an **Integration**.
3. Open the Rainradar page and select **Install**.
4. Integrations with a config flow usually load immediately. If Home Assistant
   asks for a restart, restart it and then add the integration under
   **Settings → Devices & services**.

### Manual

1. Copy the `custom_components/rainradar/` directory to your Home Assistant `config/custom_components/` directory
2. Restart Home Assistant

## Configuration

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for "Rainradar"
3. Pick one or more **zones** to track (defaults to `zone.home` if it exists)
4. Optionally pick one or more **device trackers** for dynamic per-location data
5. Adjust the scan interval (default: 600 seconds, range 60–3600)

## UV index

The UV index uses the **CAMS global** UV fields (`uvbed` / `uvbedcs`) served by
Open-Meteo's free [air-quality API](https://open-meteo.com/en/docs/air-quality-api).
That is the same data the Copernicus ADS delivered, but without an account, an
API token, `cdsapi`, or a multi-minute queue. The endpoint is polled at most
once an hour; the last good series is kept if a request fails.

The toggle **Enable UV index** (on by default) controls all UV sensors and the
weather entity's `uv_index`. Available values:

- `uv_index` — current all-sky UV index (nearest hourly step within 3 h)
- `uv_index_max` — today's maximum all-sky UV index
- `uv_index_clear_sky` — current clear-sky UV index
- `uv_index_clear_sky_max` — today's maximum clear-sky UV index

The hourly series is also attached to the weather entity's hourly and daily
forecasts for the first five days.

## Troubleshooting

**The integration shows no radar frames.** DWD occasionally has WMS outages.
Frames are fetched in the background and retried on the next scan interval; the
`Radar Health` diagnostic sensor reports `off` while fetches fail.

**UV sensors stay `unknown`.** The Open-Meteo air-quality endpoint occasionally
lags or rate-limits. The integration keeps the last good series and retries on
the next hourly fetch; check the Home Assistant log for
`Open-Meteo UV fetch failed` if values stay empty.

## Dashboard card

After adding the integration, add the Rainradar card to any dashboard:

1. **Edit dashboard → Add card → Rainradar**
2. The card shows the DWD radar map with animation controls

### Card configuration

| Field | Description |
|-------|-------------|
| `frames_entity` (optional YAML field) | Frames sensor to use when several Rainradar entries are installed or the sensor has been renamed |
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
| UV index | — | `mdi:weather-sunny-alert` |
| UV index max (today) | — | `mdi:weather-sunny-alert` |
| UV index clear sky | — | `mdi:weather-sunny-alert` |
| UV index clear sky max (today) | — | `mdi:weather-sunny-alert` |
| Condition | — | `mdi:weather-cloudy` |

### Integration-level sensors

| Sensor | Purpose |
|--------|---------|
| `sensor.rainradar_radar_frames` | Exposes `attributes.frames = {past, nowcast}`, each a list of `{ts, url}` objects served from the per-entry static path. State = total frame count (48 when all caches populated). |
| `sensor.rainradar_stations` | State = number of DWD stations loaded into memory. Attributes are empty (the full ~1000-entry catalog was dropped in 0.3.6 because it exceeded the recorder's 16 KiB attribute cap and the card no longer renders station dots). |

## Weather entity

A `weather.rainradar_<location_name>` entity is exposed per location. Hourly forecasts combine MOSMIX-S with Open-Meteo. Daily forecasts use Open-Meteo daily values when available; the fallback daily forecast and the twice-daily forecast group hours in the location’s time zone. Weather codes are interpreted using the issuing provider’s definitions. The CAMS all-sky UV series from Open-Meteo feeds `uv_index` and the forecast's UV values. The current condition is derived from the latest observation.

## Development

```sh
# Install locked dev dependencies
npm ci

# Build frontend card (outputs custom_components/rainradar/frontend/dist/rainradar-card.js)
npm run build

npx playwright install chromium
npm run test:card

# Backend checks (Python 3.14, matching Home Assistant Core and pytest fixtures)
python -m pip install -r requirements_test.txt
pytest tests/
ruff check custom_components/rainradar tests/

# Watch mode for iterative development
npm run watch

# Copy to HA config for local testing
cp -r custom_components/rainradar /path/to/ha/config/custom_components/
# restart HA, then hard-reload browser (Lovelace caches card JS aggressively)
```

## Releasing

Home Assistant, HACS and the Marketplace read the version from the **latest
published GitHub release tag**, and the release body is what users see as the
changelog. A bare commit or tag is not enough — the release must be published.

For every release:

1. Bump the version in all of these places (they must stay identical):
   - `custom_components/rainradar/manifest.json`
   - `custom_components/rainradar/const.py` (`INTEGRATION_VERSION`)
   - `custom_components/rainradar/frontend/src/rainradar-card.js` (`CARD_VERSION`)
   - `package.json` and `package-lock.json` (root `version` in both)
2. Rebuild the card and commit the bundle: `npm ci && npm run build`.
3. Add a `## [X.Y.Z] - YYYY-MM-DD` section to `CHANGELOG.md`.
4. Run the verification suite (see Development above).
5. Commit, then tag and push:

   ```sh
   git tag -a vX.Y.Z -m "X.Y.Z"
   git push origin main --follow-tags
   ```

6. Publish the GitHub release with the changelog as the body:

   ```sh
   gh release create vX.Y.Z --title "X.Y.Z" --notes-file /tmp/release-notes.md
   ```

   The tag-triggered `Release` workflow can do this automatically: it extracts
   the matching `CHANGELOG.md` section and creates the release. Publishing from
   the GitHub web UI with the same body works too.

The release body is the changelog shown in Home Assistant, so write it for
users: what changed, what was fixed, and anything that requires action.

## License

MIT

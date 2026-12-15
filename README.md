# Rainradar

Rainradar is a [Home Assistant](https://www.home-assistant.io/) integration that brings **Deutscher Wetterdienst (DWD)** rain radar, station observations, MOSMIX forecasts, severe weather warnings, and optional environmental & health indices directly into your dashboard. It combines a Python backend with an embedded LitElement + Leaflet frontend card.

[![Version](https://img.shields.io/github/v/release/jrmbchtl/rainradar)](https://github.com/jrmbchtl/rainradar/releases)
![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.12.2%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

No API keys and no accounts required — all data comes from free DWD OpenData / GeoServer endpoints and keyless Open-Meteo endpoints.

## Features

- **Server-prefetched radar frames** — downloads full 1200×900 composite PNGs server-side, strips opaque grey/white background pixels (`R == G == B` → `alpha = 0`), caches them under `<config>/rainradar/frames/<entry_id>/`, and serves them over a static path so the Leaflet card swaps a single `L.imageOverlay` URL aligned with the OSM basemap by construction.
- **5-min radar loop** — 2 h past + 2 h nowcast (RADVOR), 48 frames at 5-min cadence, plus per-location 2 h rain total and upcoming rain-slot sensors sampled directly from the composite pixels.
- **Companion legend card** — `rainradar-legend-card` renders the 15-band DWD `Niederschlagsradar` color ramp (`mm/h`).
- **Multi-station observations & MOSMIX forecasts** — merges the three nearest DWD CDC stations (10-min, hourly, and daily products) by distance priority, overlays MOSMIX-S + single-station MOSMIX-L 1 h probabilities and DWD ICON-D2 15-min solar/convective metrics, and fills remaining gaps with Open-Meteo.
- **Dynamic location tracking** — supports multiple `zone.*` and `device_tracker.*` entities.
- **Optional environmental & health feeds** — toggleable UV index (CAMS global), severe weather & lake warnings, air quality, detailed particulates & trace gases, DWD + CAMS pollen, thermal stress & biowetter, and forest/grassland fire danger indices.

## Data sources

| Source | Data |
|--------|------|
| DWD GeoServer WMS & WFS (`maps.dwd.de`) | `Niederschlagsradar` composite PNGs (2 h past + 2 h nowcast, 1200×900, EPSG:3857, 5-min cadence), plus `Pollenfluggebiete` and `Biowettergebiete` region polygons |
| DWD CDC OpenData (`opendata.dwd.de`) | 10-min (`TU`, `FF`, `RR`, `SO`), hourly (`TU`, `FF`, `RR`, `TD`, `N`, `VV`), and daily (`KL`, `EB`) observations, plus daily forest (`WBI`) and grassland (`GLFI`) fire danger station series |
| DWD MOSMIX-S & MOSMIX-L | Hourly station-calibrated forecasts (`MOSMIX-S` streaming KML + per-station `MOSMIX-L` 1 h precipitation, thunderstorm, freezing-rain, and fog probabilities) |
| DWD WarnWetter & Health Alerts | Severe weather & lake (`binnenSee`) warnings with full metadata, 8-species pollen load forecast (`s31fg.json`), thermal stress (`gt.json`), and biowetter (`biowetter.json`) |
| Open-Meteo Forecast & DWD ICON (`api.open-meteo.com`) | Current/hourly/daily gap-fill and 2 km DWD ICON-D2 15-min solar irradiance (`GHI`, `DNI`, `diffuse`), `CAPE`, lightning potential, and freezing-level height |
| Open-Meteo Air Quality (`air-quality-api.open-meteo.com`) | CAMS global 5-day hourly UV index (`uv_index`, `uv_index_clear_sky`), European/US AQI, particulates (`PM2.5`, `PM10`, dust, AOD), trace gases (`O3`, `NO2`, `SO2`, `CO`, `NH3`), and 6-species pollen concentrations (`grains/m³`) |

The radar composite covers Germany, while the requested WMS bounding box extends beyond the border (`lon -2…22`, `lat 42…60`) so approaching weather fronts do not clip against a hard frame edge.

## Installation

Requires **Home Assistant Core 2026.12.2 or newer**, including for manual installs.

### Marketplace (recommended)

The Marketplace is built into Home Assistant 2026.11 and newer (replacing HACS).

1. Go to **Settings → Marketplace** and accept the community-content warning on first use.
2. Search for **Rainradar**. If it is not listed yet, select **Add from link** in the top-right corner, enter `https://github.com/jrmbchtl/rainradar`, and add it as an **Integration**.
3. Open the Rainradar page and select **Install**.
4. Restart Home Assistant if prompted, then add the integration under **Settings → Devices & services**.

### Manual

1. Copy `custom_components/rainradar/` into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & Services → Add Integration** and search for **Rainradar**.
2. Select one or more **Zones** (defaults to `zone.home` when present) and/or **Device trackers**.
3. Set the **Update interval** (default `600` s, range `60–3600` s).
4. Choose which data modules to enable (changeable anytime via **Configure**):
   - **Enable DWD MOSMIX & ICON forecast** *(default: on)* — weather entity forecasts, 4 h temperature forecast, 1 h precipitation/thunderstorm/freezing-rain/fog probabilities, 5 cm surface temperature, DNI, CAPE, and freezing level.
   - **Enable UV index (Open-Meteo CAMS)** *(default: on)* — all-sky and clear-sky current & daily maximum UV sensors plus forecast UV series.
   - **Enable DWD severe weather warnings** *(default: on)* — warning level, headline, count, and detailed event/instruction attributes (including inland lake warnings and heat advisories).
   - **Enable air quality index & ozone** *(default: on)* — European AQI (with US AQI, PM2.5, PM10, NO2 attributes) and ozone.
   - **Enable pollen forecast & CAMS pollen concentrations** *(default: off)* — DWD 8-species pollen risk enum (`none`…`high`) plus 6 CAMS pollen concentration sensors (`grains/m³`).
   - **Enable particulate matter & trace gases** *(default: off)* — dedicated sensors for `PM2.5`, `PM10`, `NO2`, `SO2`, `CO`, `NH3`, Saharan `dust`, and `aerosol_optical_depth`.
   - **Enable DWD thermal stress & biowetter** *(default: off)* — DWD heat/thermal stress enum (`none`…`extreme`) with biowetter health effect attributes.
   - **Enable DWD forest & grassland fire danger indices** *(default: off)* — nearest-station `WBI` forest and `GLFI` grassland fire danger levels (`1–5`).

## Dashboard card

Add the card via **Edit dashboard → Add card → Rainradar** (and optionally **Rainradar Legend** alongside it). Card size follows your dashboard's Sections grid or Panel layout.

| Field | Description |
|-------|-------------|
| `frames_entity` *(optional YAML)* | Explicit frames sensor entity ID when customized |
| **Center map on entity** | `zone.*` or `device_tracker.*` entity to center on |
| **Center marker color** | CSS hex/rgb color for the center marker (default `#d32f2f`) |
| **Secondary markers** | Additional `zone.*` / `device_tracker.*` markers with individual colors |

Map controls provide **Play / Pause**, a **frame timeline slider**, **Re-centre**, and **Zoom +/−**.

## Entities

All entity names and enum states are localized in English and German via Home Assistant's entity translation system.

- **Weather entity (`weather.rainradar_<location>`)** — current observations (`clear-night`-aware), merged MOSMIX + Open-Meteo hourly/twice-daily/daily forecasts, and 5-day CAMS UV values.
- **Core & observation sensors (per location)** — temperature, apparent temperature, humidity, pressure, dew point, cloud cover, wind speed, wind direction, wind gust, precipitation, rain/snow rate, rain/snow 24 h, fresh snow, snow depth, solar radiation, sunshine duration, visibility, weather code & description, condition (enum), soil temperatures (2/5/10 cm), 2 h radar rain total, and upcoming rain slots.
- **Toggle-gated sensors (per location)** — forecast hazard/convective sensors (`precip_probability`, `direct_normal_irradiance`, `surface_temp_5cm`, `thunderstorm_probability`, `freezing_rain_probability`, `fog_probability`, `cape`, `freezing_level_height`, `temperature_forecast_4h`), CAMS UV (`uv_index`, `uv_index_max`, `uv_index_clear_sky`, `uv_index_clear_sky_max`), warnings (`warning_level`, `warning_headline`, `warning_count`), air quality (`air_quality`, `ozone`), particulates (`pm2_5`, `pm10`, `nitrogen_dioxide`, `sulphur_dioxide`, `carbon_monoxide`, `ammonia`, `dust`, `aerosol_optical_depth`), pollen (`pollen_risk` + 6 species), `thermal_stress`, and fire danger (`forest_fire_danger`, `grassland_fire_danger`).
- **Integration & diagnostic sensors** — `Radar frames` (unrecorded `frames` payload), `Stations`, per-location nearest DWD station ID/name/distance, and `Weather health` / `Radar health` (`on`/`off` enum).

## Troubleshooting

- **No radar frames shown:** DWD occasionally has GeoServer WMS outages. Frames retry automatically on the next scan interval; check the `Radar health` diagnostic sensor.
- **UV or air-quality sensors stay `unknown`:** Open-Meteo's air-quality API occasionally lags or rate-limits; the last valid payload is retained until the next scheduled refresh.

## License

MIT

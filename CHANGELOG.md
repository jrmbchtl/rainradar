# Changelog

All notable changes to Rainradar are documented in this file. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Home Assistant and HACS show the body of the latest published GitHub release as
the changelog, so keep the section for a release user-facing and up to date.

## [0.9.2] - 2026-12-15

### Added

- Four opt-in data modules (off by default in the setup and options flow):
  - **Pollen** (`enable_pollen`): DWD 8-species regional pollen risk index
    (`pollen_risk` with 3-day species breakdown) plus CAMS 6-species
    concentrations (`alder_pollen`, `birch_pollen`, `grass_pollen`,
    `mugwort_pollen`, `olive_pollen`, `ragweed_pollen` in `grains/m³`).
  - **Particulates & trace gases** (`enable_particulates`): `pm2_5`, `pm10`,
    `nitrogen_dioxide`, `sulphur_dioxide`, `carbon_monoxide`, `ammonia`,
    `dust` and `aerosol_optical_depth`.
  - **Thermal stress & biowetter** (`enable_thermal_stress`): DWD perceived
    temperature stress level (`thermal_stress`) enriched with regional
    biowetter health advisories.
  - **Fire danger** (`enable_fire_danger`): DWD nearest-station 1–5 forest
    (`forest_fire_danger`, WBI) and grassland (`grassland_fire_danger`, GLFI)
    fire danger indices with 5-day forecast attributes.
- Single-station **DWD MOSMIX-L** enrichment merged over MOSMIX-S for true 1 h
  precipitation probability (`R101`/`wwP`), thunderstorm/freezing-rain/snow/fog
  probabilities (`wwT`, `wwF`, `wwS`, `wwM`), 5 cm surface temperature
  (`T5cm`/`TG`), low-visibility probability (`VV10`), precipitation duration
  (`DRR1`), and 6 h precipitation & wind-gust probabilities.
- **Open-Meteo 2 km DWD ICON** 15-minute feed for shortwave, direct normal
  (`direct_normal_irradiance`) and diffuse irradiance, 15-min precipitation and
  snowfall rates, `cape`, `lightning_potential` and `freezing_level_height`.
- Rich DWD WarnWetter V16 attributes (`warning_top` and `warnings` with event,
  description, instruction, start/end, altitude bounds, `vorabInformation` and
  inland-lake `binnenSee` alerts).
- Additional DWD CDC daily `KL` (`RSK`, `SHK_TAG`, `FX`) and 10-minute `RR`
  (`RWS_DAU_10`, `RWS_IND_10`) observation fields.
- Full Home Assistant `strings.json` and English/German entity and `ENUM` state
  translations (`weather_health`, `radar_health`, `pollen_risk`,
  `thermal_stress`).

### Changed

- Unified Open-Meteo `air-quality` requests so UV, AQI, particulates and CAMS
  pollen share one hourly fetch when UV is enabled.
- CDC station catalog tracks per-product station coverage so unmeasured product
  archives are skipped instead of polled.
- 4-hour temperature forecast now overlays station MOSMIX temperatures onto the
  Open-Meteo curve.
- Minimum Home Assistant version bumped to `2026.12.2`; frontend card cleaned
  up with improved button accessibility and Lit styles.

### Fixed

- Nighttime clear-sky conditions now resolve to `clear-night` instead of
  `sunny` using solar elevation at the location and forecast timestamp.
- Hourly forecasts no longer leak MOSMIX 12-hour `TN` values into
  `native_templow`, and daily/twice-daily summaries pick the most significant
  weather condition across the period instead of the first hour.
- Removed the partial custom weather entity icon map so Home Assistant's full
  condition icon set applies.
- Open-Meteo hourly snowfall is now converted from `cm/h` to `mm/h` to match
  `snow_rate` units, and DWD heat warning levels `50`/`51` normalize to `2`/`4`.
- Radar-backed location sensors now track the radar coordinator's availability.

## [0.9.1] - 2026-12-12

### Fixed

- Entity friendly names no longer repeat the location. Sensors now read
  `Rainradar Home Temperature` instead of `Rainradar Home Home Temperature`,
  and the weather entity takes the device name (`Rainradar Home`). Existing
  entity IDs and manually renamed entities are unchanged.
- The rain-slots sensor and the 4-hour temperature forecast sensor now have
  distinct names instead of silently inheriting the device name.
- DWD severe weather warnings are kept when a scheduled refresh fails
  transiently, instead of being cleared for a tick.
- Station observation and daily-data fetches are gathered so an unexpected
  parser error can no longer leave sibling tasks unawaited.
- The configuration flow rejects a setup with no zones, device trackers or
  manual locations, and only one Rainradar entry can be created.

### Changed

- The weather entity's forecast-listener refresh is now tracked by the config
  entry, so it is cancelled cleanly on unload.
- `next_rain` is excluded from the recorder to reduce state attributes.
- `@rollup/plugin-json` updated to 6.2.0.

### Added

- `CHANGELOG.md` and a tag-triggered release workflow that verifies the tag
  matches `manifest.json` and publishes a GitHub release from this file.
- Dependabot configuration for GitHub Actions and npm.
- A test that keeps `package.json` / `package-lock.json` versions in lockstep
  with the integration version.

### Repository

- Agent/tooling state (`.opencode/`, `opencode.json`, `.gortex/`) and local
  environments/caches are no longer tracked and are gitignored.

## [0.9.0] - 2026-12-12

### Changed

- Rebuilt the coordination layer around a fast weather coordinator and a
  background radar coordinator, sharing one DWD station catalog.
- Streaming MOSMIX-S parsing keeps memory bounded for the ~630 MB KML source.
- Radar PNG post-processing is vectorized and each frame is decoded once for
  all locations.
- CAMS UV data now comes from Open-Meteo's keyless air-quality endpoint; the
  ADS token store, `cdsapi` dependency and credential storage were removed.
- Config-entry migration to version 8; WeatherNext and legacy CAMS options are
  stripped automatically.

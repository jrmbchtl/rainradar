# Changelog

All notable changes to Rainradar are documented in this file. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Home Assistant and HACS show the body of the latest published GitHub release as
the changelog, so keep the section for a release user-facing and up to date.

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

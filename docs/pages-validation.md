# Public map validation

Both the normal local-app build and the GitHub Pages build passed. The server suite passed 50 tests.

The real browser decoder passed 24 checks against independent native raster values: both territory profiles, five raster datasets, valid water zeros, missing historical pixels and outside-boundary locations. See `pages-browser-qa.json`.

All 88 administrative comparison URLs and representative JSON/CSV/GeoJSON/area exports were checked over HTTP. All seven prepared research inputs were present. Export checks also verified every native tile checksum and retained source fingerprints, including a WorldCover boundary pixel whose centre falls outside the province while the inspected point is inside.

The publishing check found no credential patterns or personal filesystem paths. Individual historical point records and raw administrative attributes are excluded from the public snapshot. Public AI and custom-area calculations require the separate research service.

Reports: `pages-export-qa.json`, `pages-native-http-qa.json`, `pages-area-http-qa.json`, `pages-browser-qa.json`, `publication-check.json`.

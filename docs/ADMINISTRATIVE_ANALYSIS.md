# Administrative area comparisons

Choose **Select district** in Pre-2025 mode or **Select commune** in Post-2025 mode, then click anywhere inside a unit. The right Info panel compares the selected area with the province. The selection stays fixed when the map is panned or display overlays are toggled.

**Open analysis** lets you choose research layers and save the comparison. **AI insights** opens a question about that completed snapshot; generation happens only when requested. **Inspect feature** still reads individual map records. Drawing a new area clears the administrative selection and returns to the existing drawn-area analysis. Changing territory or clearing the selection invalidates pending results.

## Data and denominators

- NPA bombing records and historical crater detections: canonical source point centres included by each polygon. A record count is not a count of individual bombs or current UXO.
- Crater imagery coverage: selected polygon intersected with the verified study footprint. A location outside that coverage is unavailable, rather than a measured zero. Bombing-record completeness remains unknown.
- Historical land use and WorldCover: native categorical pixel centres, weighted by ellipsoidal cell area. Each class percentage uses valid labelled area within its own column. Source nodata and undocumented codes are excluded.
- Water frequency: area-weighted mean, minimum and maximum of valid native percentages. Valid zero-water observations are included; nodata is excluded. This is a long-term observation frequency, not the current percentage of land covered by water. No ratio of selected/province means is shown.
- Water change and tropical moist forest history: original categorical native pixels and source legends, using the same area method as the other categorical rasters. Water transitions compare the first representative year with 2024. Forest classes describe the 1990–2025 moist-forest monitoring period, not every type of forest.
- Province share: selected source-record count divided by province source-record count, or selected valid-labelled area divided by province valid-labelled area. This is distinct from the class composition percentages.
- Both comparison columns use identical input files and methods. Pre-2025 WorldCover summaries use the full original tile, not the old study-area analytical crop. Historical and modern legends remain separate; no land-use change is inferred from their difference.

The server resolves the administrative feature ID against the canonical dataset for the selected era and intersects it with that era's province. Client geometry cannot replace this selection. Boundaries use the simplified GIS.vn public reference described in `BOUNDARY_SOURCES.md`.

## API and saved evidence

`POST /api/administrative/analysis` accepts `territory`, `unitId`, and optional research `layerIds`. It returns a standard completed analysis with a `comparison` containing the unit, province and per-layer summaries. The seven supported research sources are NPA bombing records, historical crater predictions, historical land use, ESA WorldCover, JRC water frequency, JRC water change and JRC tropical moist forest history. These new layers support administrative-area comparisons; the older viewport/drawn-area analysis remains limited to its original compatible sources.

Snapshots and province baselines are cached using source fingerprints, canonical geometry and method version. JSON, CSV and GeoJSON exports use the normal analysis routes. Separate canonical unit and province AOI routes preserve the measurement areas.

AI receives aggregate comparison values, source metadata and metric citations from the saved snapshot. It does not receive raw unit attributes, office addresses or map coordinates. Its observations must resolve to metric and source IDs from that snapshot.

Validation: `python -m pytest -q --disable-warnings server/tests`. Real-data checks include Hướng Hóa district, Phong Nha commune and Cồn Cỏ special zone, including unavailable historical coverage.

# Research map layers

The existing wartime historical land-use layer is joined by three ready JRC research layers. They appear under Land and Water. Click a group title to fold its list; use its eye button to show or hide the group on the map. Historical land use and ESA WorldCover still switch off one another and retain their shared broad display legend.

| Layer | Period | How to read it |
| --- | --- | --- |
| Historical land use | 1965–1972, depending on map sheet | Digitised historical map classes, on the author’s 30 m native GIS grid. Gaps remain unknown. |
| Water frequency | 1984–2024 | Monthly-weighted percentage of satellite observations detecting open water. Valid zero is retained; it is transparent on the map only. This is not current water extent. |
| Water change | 1984–2024 | Original JRC classes compare each pixel’s first representative year with 2024. This does not show every change during the period. |
| Tropical moist forest history | 1990–2025 | Original JRC classes distinguish undisturbed forest, degradation, regrowth, conversion, ongoing disturbance, water and other land. This monitors tropical moist forest, rather than every kind of tree cover. |

All new layers use native 30 m nominal pixels for inspection and administrative-area analysis. Display images use nearest-neighbour sampling and the selected pre-2025 or post-2025 province mask. No rectangular data display extends beyond the active outline. A district/commune comparison includes these sources independently of map visibility and can be used in AI insights. The generic drawn-area/viewport analysis keeps its existing source compatibility.

## Sources and provenance

- Historical data: [Zenodo original GIS](https://zenodo.org/records/15357898), with the existing local acquisition manifest.
- Water: [JRC/Google data access](https://global-surface-water.appspot.com/download), v1.5 aggregate products ending in 2024. Native regional windows, official symbology, HTTP receipts and independent pixel checks are recorded in `data/manifests/jrc-surface-water.json`.
- Forest: [JRC TMF data](https://forobs.jrc.ec.europa.eu/TMF/data), 2025 main transition classes. Acquisition and verification details are recorded in `data/manifests/jrc-tmf.json`.

The official forest download server is slow and does not support byte ranges. The prepared native window is read from the published [Epoch / Source Cooperative COG mirror](https://source.coop/epoch/jrc-tmf/README.md). The native grid and sampled full native blocks are independently compared with retained official JRC bytes. This is a third-party delivery mirror; a full-tile equality check has not been claimed. Both source URLs, scoped checksums and the verification receipt remain in provenance.

## Rebuild

From the project directory with its Python GIS dependencies:

```sh
python scripts/acquire_surface_water.py --prepare-only
python scripts/acquire_tmf.py --prepare-only --use-verified-mirror
python scripts/register_research_layers.py
python -m pytest -q --disable-warnings server/tests
npm run build
```

Preparation-only commands use verified local native archives and make no new downloads. To acquire water data afresh, omit `--prepare-only`. Forest acquisition supports a complete official tile; the mirror option requires an independently verified receipt and fails if it cannot validate it. Registration verifies native raster, image and boundary hashes before updating the map catalogue. See `BOUNDARY_SOURCES.md` if boundaries change, and `ADMINISTRATIVE_ANALYSIS.md` for denominators.

Validation records: `research-water-qa.json` and `research-forest-qa.json` retain independent native-pixel, display and live API checks. The server suite passed 50 tests, and the frontend production build passed.

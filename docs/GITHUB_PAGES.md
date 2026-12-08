# Publish the research map on GitHub Pages

The public project is `giangnguyenday/renewgis`. Its Pages address is:

**https://giangnguyenday.github.io/renewgis/**

GitHub Pages serves the built frontend and the checked-in research snapshot. The Python service and AI provider do not run on Pages.

## What the public version includes

- The 43-source catalogue and eight prepared map layers, with both province-boundary eras.
- Layer controls, source notes, original class legends and the shared historical/WorldCover display colours.
- Raster readings from the published native-value inspection tiles. Valid zero water observations remain distinct from missing data.
- Aggregated bombing/crater count grids at 1 km resolution. These are display summaries, not a public copy of individual source records.
- Saved seven-source comparisons for all 10 pre-2025 district-level units and 78 post-2025 commune-level units. Each is compared with its own selected-era province.

New viewport/drawn-area calculations and AI insights require a running backend. A static site cannot create new canonical analysis snapshots or make server-authenticated AI calls.

## Build and preview

From the repository root with Node.js 22 installed:

```sh
npm ci
npm run build:pages
npm run preview -- --port 4173
```

Open **http://127.0.0.1:4173/renewgis/**. Check both territory modes, turn on a research layer, inspect a raster value and select a district or commune before publishing.

The Pages build uses Vite's `pages` mode and defaults to the `/renewgis/` base path. `npm run build` remains the normal local-service build.

To use another repository path, set the base explicitly when building:

```sh
VITE_BASE_PATH=/another-repository/ npm run build:pages
```

For a domain served from its root, use `VITE_BASE_PATH=/`. These values describe the URL path; they are not filesystem paths.

## Enable Pages

1. Push the source code, lockfiles and `public/research/` export to the public `renewgis` repository.
2. In the repository's **Settings → Pages**, choose **GitHub Actions** as the build source.
3. Run the repository's Pages deployment workflow, or push a change that triggers it.
4. Wait for the build and deployment jobs to finish successfully, then open the Pages URL shown by GitHub.

The workflow builds from the committed public export. It does not download or reprocess the original GIS archives during deployment. Normal site updates require a frontend build; data updates also require a refreshed research export.

## Refresh the research snapshot

This step runs in the full working research project, with Python GIS dependencies and validated local data available:

```sh
.venv/bin/python scripts/export_github_pages.py
npm run build:pages
```

Review the export and commit `public/research/` together with the relevant source or documentation changes. Preserve source periods, legends, boundary identities and coverage notes. Keep the output under the public export directory; do not replace it with raw downloads or saved local analysis folders.

The static export contains prepared public map assets and saved summaries. It cannot be used as a substitute for the original source-resolution analytical rasters or individual historical record files when rebuilding the full backend.

## Use a separate backend

A Pages build can point at a separately hosted API using `VITE_API_BASE_URL`:

```sh
VITE_API_BASE_URL=https://your-api.example npm run build:pages
```

The backend must implement the app's routes and allow requests from the published frontend origin. An HTTPS public page needs an HTTPS API. `VITE_API_BASE_URL` is visible to everyone who loads the site; it must contain only the API's public address.

AI credentials belong on that backend. Do not add `OPENAI_API_KEY`, any other secret, or a usable token to a `VITE_` variable, workflow artifact, published JSON or browser bundle. Without a configured backend, the Pages interface uses its static research snapshot and explains which actions need the local service.

For a private local service instead, follow [Run the full local service](../README.md#run-the-full-local-service). A viewer's `127.0.0.1` refers to their own computer, so it is not a shared public backend URL.

## Restore the full analytical data

The repository excludes about 1.81 GB of raw downloads, native analytical derivatives and saved outputs from the original working copy. Restore its prepared `data/manifest.json`, `data/manifests/`, `data/raw/`, `data/processed/` and `data/derived/` paths for full local calculations. Saved `data/results/` are optional and can be regenerated.

The GIS.vn boundary rebuild specifically needs these original files in `data/raw/gis-vn/`, with the matching `*.receipt.json` beside each one:

| Source file | Size in bytes |
| --- | ---: |
| `pre2025-provinces.geojson` | 4,921,759 |
| `pre2025-districts.geojson` | 11,506,027 |
| `post2025-provinces.geojson` | 10,049,667 |
| `post2025-communes.geojson` | 88,608,194 |

The preparation script checks the archived files against their recorded hashes and feature counts. HTTP header receipts and `quang-tri-selection-review.json` provide additional provenance. The old 2020 boundary entry points reproduce an archived reference and should not replace the active 63-/34-province datasets.

See [Boundary sources](BOUNDARY_SOURCES.md), [Research layers](RESEARCH_LAYERS.md) and the source-specific acquisition scripts for other inputs. There is no automatic importer for all 43 catalogue entries.

## Troubleshooting

| Problem | Check |
| --- | --- |
| The page opens but scripts or map files return 404 | Build with `build:pages` and the correct base path. Use the trailing `/renewgis/` URL. |
| A layer is absent or a saved comparison cannot load | Confirm the complete `public/research/` export was committed and included in the deployment. Re-export from the validated working data if needed. |
| AI or custom-area analysis is unavailable | These actions need a backend; a static Pages deployment cannot run them alone. |
| Original historical records are not selectable | The public export includes 1 km aggregates. Use the full local service and canonical files for individual-record inspection. |
| A preparation-only command fails on a new clone | Restore the original source files and receipts first. Preparation-only commands do not download missing inputs. |
| The background map is unavailable | Basemap tiles are an external display service. They do not supply the research measurements or replace missing data. |

Historical observations, later land cover and administrative boundaries have different dates and purposes. Their association does not establish causation, current explosive contamination, clearance or land safety.

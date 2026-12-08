# RENEW · Postwar land research

Explore historical bombing records, crater detections and later landscapes in Quảng Trị, Việt Nam.

**[Open the research map](https://giangnguyenday.github.io/renewgis/)** · [GitHub Pages setup](docs/GITHUB_PAGES.md) · [Research methods](docs/RESEARCH_METHOD.md)

The published map has **43 catalogue sources, 8 prepared map layers and 7 research datasets**. Catalogue entries include source leads and reference documents; they are not all downloaded layers.

**Historical evidence and research overlays — not a current UXO or safe-land map.**

## What is on the map

| Research layer | Period shown | What it describes |
| --- | --- | --- |
| U.S. bombing records · NPA | 1965–1973 | Recorded historical bombing locations. A record is not a count of individual bombs or current UXO. |
| Historical crater detections | 20 March 1973 imagery | Computer-model detections within the published historical imagery coverage. |
| Historical land use | 1965–1972, depending on map sheet | Digitised historical map classes, including rice, woody cover, water and wetlands. |
| ESA WorldCover | 2021 | Later land-cover classes. |
| Water frequency | 1984–2024 | Monthly-weighted frequency of observed open water. Zero is a valid observation; it is not missing data. |
| Water change | 1984–2024 | Water classes comparing the first representative year with 2024. |
| Moist forest change | 1990–2025 | Undisturbed moist forest, degradation, regrowth, conversion and other source classes. |

The eighth map layer is the administrative overlay. **Pre-2025** uses the GIS.vn 63-province reference and 10 district-level units. **Post-2025** uses the 34-province reference and 78 commune-level units. The province outline and each research overlay follow the selected boundary. [Boundary sources and limitations](docs/BOUNDARY_SOURCES.md)

Click a section title such as **History**, **Land** or **Water** to fold its layer list. Use the eye icon to show or hide that group. Historical land use and WorldCover share broad display colours and switch off one another. Their original classes remain separate in inspection and calculations; matching colours do not make them a measured land-use change series.

## Published map and local analysis

| Feature | GitHub Pages | Python service |
| --- | --- | --- |
| Layer toggles, opacity, sources and both boundary eras | Included | Included |
| Raster inspection | Published native-value tiles | Canonical source raster |
| Historical bombing/crater inspection | Aggregated 1 km grid cells | Original acquired records when available |
| District/commune compared with province | Saved summaries for all 88 units | Recalculated from canonical local data |
| New viewport or drawn-area calculations | Requires a backend | Available for compatible analytical layers |
| AI insights | Requires a configured backend | Optional, requested explicitly |

The public site serves a prepared research snapshot. It does not run Python or hold an AI key. Its saved area summaries retain native source classes and coverage notes. The map display is separate from the measurements behind those summaries.

## Install

Use **Node.js 22** to build the public map. Python is needed only for the local service, preparing source data or refreshing the published research snapshot.

```sh
git clone https://github.com/giangnguyenday/renewgis.git
cd renewgis
npm ci
npm run build:pages
npm run preview -- --port 4173
```

Open [http://127.0.0.1:4173/renewgis/](http://127.0.0.1:4173/renewgis/). The `/renewgis/` path is part of the Pages build. See [GitHub Pages setup](docs/GITHUB_PAGES.md) for deployment and changing the base path.

`package-lock.json` pins the JavaScript dependencies. The frontend uses the supplied RENEW logo, local fonts and design tokens. Source-data attribution and third-party asset terms remain with their respective providers.

## Run the full local service

Install **Python 3.12** and the pinned GIS dependencies, then start the API and development interface:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock.txt
npm start
```

Open [http://127.0.0.1:5173/](http://127.0.0.1:5173/). The development interface forwards API requests to port 8000. Stop both processes with **Control+C**.

The full service also needs its canonical research files. They are separate from the public display export. Restore the prepared `data/manifest.json`, `data/manifests/`, `data/raw/`, `data/processed/` and `data/derived/` directories from the working research archive, preserving their paths. Saved `data/results/` are optional caches and can be regenerated. A fresh code clone alone does not supply the native datasets for local calculations.

For new source acquisition or preparation, use the dataset-specific scripts and the [research-layer guide](docs/RESEARCH_LAYERS.md), [boundary guide](docs/BOUNDARY_SOURCES.md) and [data-access report](DATA_ACCESS_REPORT.md). The original `scripts/acquire.py` prepares the crater/WorldCover pair; it is not an importer for every catalogue source. Preparation-only commands require their original local input files and receipts.

To serve a production build and the Python API together:

```sh
npm run build
.venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). Keep the process running while using the app. A plain build targets the local service; `build:pages` targets static hosting.

## Optional AI

Create a local settings file without replacing an existing one:

```sh
if [ ! -f .env ]; then cp .env.example .env; fi
```

Set `OPENAI_API_KEY` and `OPENAI_MODEL` in `.env`, then restart the Python service. Use a model available to your account that supports the Responses API and Structured Outputs. The browser never needs the key.

Run a supported analysis, open **Insights**, and select **Generate insights**. That explicit action sends the research question, aggregate evidence and source notes to the configured provider. Loading a map or running the normal deterministic calculations does not trigger an AI request. AI observations must link to the saved results; they cannot establish current land safety or explain causation by themselves.

[Detailed local AI and source setup](docs/SETUP_GUIDE.md)

## Data included in this repository

`public/research/` contains the bounded static export used by GitHub Pages: source catalogues, prepared map images and boundaries, native-value raster inspection tiles, aggregated historical count grids and saved administrative comparisons. Individual bombing/crater records are not part of that public export.

The original local data tree was about **1.81 GB**, including raw downloads, analytical derivatives and saved analysis outputs. Those large working directories remain excluded from Git. Unused original UI kits, prototype files and duplicated font collections stay in the local working archive; the repository contains the assets used by the application. Credentials, `.env`, Python environments, `node_modules`, build outputs and caches are also excluded. The small example settings file contains no usable key.

The public forest raster was delivered through the documented Epoch / Source Cooperative mirror. Its native grid and sampled native blocks were independently checked against retained official JRC bytes. A full-tile equality check is not claimed. [Forest and water provenance](docs/RESEARCH_LAYERS.md)

## Check the project

```sh
npm run build:pages
.venv/bin/python -m pytest -q --disable-warnings server/tests
```

Independent full-data checks require the original local research files:

```sh
.venv/bin/python tests/verify_boundary_display.py
.venv/bin/python tests/verify_raw_slice.py
.venv/bin/python scripts/verify_data.py
```

The implementation was previously verified with a production frontend build, 50 server tests and independent native-pixel/API checks for the new water and forest layers. These are recorded checks of the prepared research snapshot, not a claim that every catalogue source has been validated. [Water QA](docs/research-water-qa.json) · [Forest QA](docs/research-forest-qa.json)

## Project files

| Path | Purpose |
| --- | --- |
| `web/` | React/TypeScript and MapLibre interface |
| `server/` | FastAPI, canonical analysis, inspection, exports and optional AI |
| `public/research/` | Published map and saved research snapshot |
| `scripts/` | Acquisition, preparation, verification and Pages export |
| `handoff/source_catalog.seed.json` | Source leads and catalogue structure |
| `docs/` | Methods, provenance, setup and verification notes |
| `design.md`, `tokens/`, `assets/fonts/`, `components/brand/` | Visual specification and assets used by the app |

Keep observation dates, class definitions, coverage and missing values visible when comparing layers. Water frequency is not current water area. Forest history covers tropical moist forest rather than all trees or farming. Differences between historical land-use and WorldCover classes are not, by themselves, evidence of a measured change.

# Validation of the first real-data slice

`verification-small-aoi.json` records an independent check against the original provider assets. It does not import `server.analysis`, use the processed analytical crop, or inspect rendered map features.

For WGS84 rectangle `[106.995, 16.795, 107.005, 16.805]`, the original Quảng Trị centroid member contains **237 detections**. Source class counts are Pattern 102, Rim 85, Group 4, Crescent 15 and Bowl 31. Sampling the original full WorldCover tile gives tree cover 83, grassland 26, cropland 105, built-up 10, bare/sparse vegetation 7 and permanent water 6. All 237 samples are valid; none is nodata.

These are centroid counts within one chosen rectangle, not land-area damage estimates or measurements of current UXO. The result's original row identifiers are retained in the JSON for exact set comparison.

Reproduce from the repository root after acquiring the originals:

```sh
.venv/bin/python - <<'PY'
import collections, json, zipfile
import numpy as np
import rasterio
from pyproj import Transformer

with zipfile.ZipFile('data/raw/zenodo/predictions.zip') as archive:
    features = json.loads(archive.read(
        'predictions/quang_tri/crater_centroids.geojson'))['features']
xy = np.asarray([feature['geometry']['coordinates'] for feature in features])
project = Transformer.from_crs('EPSG:32648', 'EPSG:4326', always_xy=True)
lng, lat = project.transform(xy[:, 0], xy[:, 1])
selected = ((lng >= 106.995) & (lng <= 107.005)
            & (lat >= 16.795) & (lat <= 16.805))
rows = np.flatnonzero(selected)
classes = collections.Counter(int(features[i]['properties']['value']) for i in rows)
with rasterio.open('data/raw/ESA_WorldCover_10m_2021_v200_N15E105_Map.tif') as raster:
    pixels = list(raster.sample(list(zip(lng[selected], lat[selected])), masked=True))
labels = [None if np.ma.is_masked(pixel[0]) else int(pixel[0]) for pixel in pixels]
landcover = collections.Counter(value for value in labels if value is not None)
assert len(rows) == 237
assert classes == {1: 102, 2: 85, 3: 4, 4: 15, 5: 31}
assert landcover == {10: 83, 30: 26, 40: 105, 50: 10, 60: 7, 80: 6}
assert all(value is not None for value in labels)
print('Raw-source overlap reproduced:', len(rows), dict(landcover))
PY
```

The normal verification commands are:

```sh
npm run build
.venv/bin/python -m pytest server/tests -q
.venv/bin/python tests/verify_raw_slice.py
.venv/bin/python scripts/verify_data.py
```

The Python suite isolates artificial edge-case geometry exclusively in pytest temporary directories. Those fixtures never enter application data paths. The cases distinguish valid values, nodata, out-of-coverage samples, partial coverage, zero detections, invalid CRS, duplicate stable IDs, unavailable inputs, unsupported years, missing AI credentials, and invalid evidence references.

A live paid AI response is not validated without server credentials. The missing-key state and evidence-reference rejection can be verified locally without a key.

The independent API integration check passed with 237 matching original row identifiers and matching raw-source class and land-cover counts. The JSON, CSV and GeoJSON export routes also returned successfully. The backend edge-case suite passed 14 tests. A separate original-asset full-footprint check is recorded in `data/manifests/independent-overlap-check.json`; the backend full study run matched all 442,157 detections and all land-cover class counts.

Final browser QA verified the built production app at `http://127.0.0.1:8000/`, including explicit whole-study analysis, supporting grid display, honest missing-AI state, area drawing and scope changes. The supplied 1280×800 desktop breakpoint and a 390×844 narrow viewport were checked. Both side panels collapse and reopen; all four evidence tabs remain available. The narrow document width matched the viewport (390 px), with no horizontal page overflow. Attribution starts collapsed so it does not obscure the mobile analysis scope. The final TypeScript/Vite production build passed and the backend suite passed all 14 tests.

The verified desktop screenshot is `docs/screenshots/research-workspace.png`. The original root `index.html`, design assets and UI-kit files are preserved; the application entry point is `web/index.html` during development and `dist/index.html` after building.

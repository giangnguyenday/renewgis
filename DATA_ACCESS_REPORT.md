# Data access report

Generated from acquisition and validation: 2026-11-05T07:48:18.487084+00:00.

The source catalogue contains 37 entries. Only the datasets explicitly marked ready below are acquired and validated. No agency was contacted, no account was created, and no synthetic data are used.

## zenodo-crater-predictions

Status: **ready**.

Source: https://zenodo.org/records/10629987.
Verified asset route: https://zenodo.org/api/records/10629987/files/predictions.zip/content.
Observation: 1973-03-20; license: CC BY 4.0.
SHA-256: `6eede709bc0e08fd6f0e0663a632c6e29758339e0f289f298c67aad7283a6d73`.

Original retrieval date: 2026-11-05. Original HTTP retrieval timestamp was not recorded. Date is inferred from the local original-file modification time, not a fresh network check.
Prepared/validated artifact time: 2026-11-05T07:44:30.380507+00:00. Local validated/prepared artifact modification time; separate from original HTTP retrieval.

Provider checksum verified: `md5:c79cd869f7d5bb7bfc0e976c0ff7c783`.

- Verified provider MD5 and ZIP paths
- Selected predictions/quang_tri/crater_centroids.geojson only
- Validated EPSG:32648 coordinates and class labels 1–5
- Assigned stable original row-index IDs
- Transformed centroids EPSG:32648 to EPSG:4326; preserved original coordinates in NPZ
- Preserved full-resolution canonical data separately from map display

## esa-worldcover

Status: **ready**.

Source: https://esa-worldcover.org/en/data-access.
Verified asset route: https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N15E105_Map.tif.
Observation: 2021; license: CC BY 4.0.
SHA-256: `fd9a016c57e45f96d2abbcc98ab00cc11942e61ea1aee512232f26f38bcfb700`.

Original retrieval date: 2026-11-05. Original HTTP retrieval timestamp was not recorded. Date is inferred from the local original-file modification time, not a fresh network check.
Prepared/validated artifact time: 2026-11-05T07:44:35.212720+00:00. Local validated/prepared artifact modification time; separate from original HTTP retrieval.

- Read official access terms; CC BY 4.0
- Discovered intersecting N15E105 tile from official v200/2021/map S3 index
- Validated GeoTIFF CRS, band, dtype, nodata and class values
- Cropped analytical pixels without resampling to crater data bounds plus 0.01°
- Generated separately colorized PNG with nearest-neighbor display resampling

## edinburgh-kh-9-imagery

Status: **not_attempted**.

Source: https://doi.org/10.7488/ds/7682.
Verified asset route: https://datashare.ed.ac.uk/bitstreams/8804f2f6-2326-425b-ae22-ddb4ca21b12a/download.
Observation: 1973-03-20; license: Not verified.
SHA-256: `Not acquired`.

Metadata check date/time: 2026-11-05. Original HTTP retrieval timestamp was not recorded. Date is inferred from the local original-file modification time, not a fresh network check.


## barthelme-analysis-code

Status: **not_attempted**.

Source: https://github.com/pbarthelme/detecting-vietnam-war-bomb-craters.
Verified asset route: Not acquired.
Observation: Unknown; license: MIT (code).
SHA-256: `Not acquired`.

Metadata check date/time: 2026-11-05. Original HTTP retrieval timestamp was not recorded. Date is inferred from the local original-file modification time, not a fresh network check.


## Verified study scope

The provider's Quảng Trị valid KH-9 imagery footprint was extracted from `data/0_data_processing/quang_tri/footprint.geojson` in the published `data.zip` using its central directory and HTTP byte ranges. The archive is 1.85 GB; only its index and the approximately 614 KB compressed footprint member were retrieved. The member size and CRC32 were verified. The whole-archive MD5 was **not** verified, since the full archive was not fetched. Exact byte ranges and member CRC are retained in `data/raw/metadata/footprint-range-provenance.json`.

The full-resolution footprint remains canonical. A separate 30 m topology-preserving simplification is for display only. It is labelled valid imagery coverage, never a province boundary.

## Historical image pixels

Edinburgh's authoritative DOI resolves and metadata confirms 20 March 1973. Its 16.53 GB Quảng Trị mosaic and 428–438 MB per-scene 8 m overviews were discovered but not downloaded. This is optional display work, not a blocker for the centroid/WorldCover analysis. Metadata is preserved in `data/raw/metadata/edinburgh-imagery.html`.

## Workflow reference

Research README and configuration were inspected at commit `f19046d6a396c357caca41ff5f6ab702dfcdf387`. No repository code was executed.

## Environment access

Initial sandbox urllib attempts for the Zenodo record API, landing page and GitHub README failed with `URLError: [Errno 8] nodename nor servname provided, or not known`. Approved network execution subsequently retrieved all three. This was an execution-environment restriction, not provider denial.

## Other catalogue sources

The initial slice had 33 unattempted catalogue entries. The geoBoundaries reference has since been acquired; 32 remain unattempted, in addition to the two earlier reference inspections and two analytical datasets. Their prior catalogue access labels are not fresh API tests. Request/account/viewer/document sources remain unavailable as analytical layers. No clearance data, THOR records, population, surface-water history or forest time series is claimed loaded.

## Reproduce

```sh
.venv/bin/python scripts/acquire.py
# Revalidate and prepare previously acquired originals without network:
.venv/bin/python scripts/acquire.py --prepare-only
```

## Acquired province reference (inactive)

The original geoBoundaries Vietnam ADM1 collection was downloaded from its provider-linked, revision-pinned GeoJSON URL. The single Quảng Trị feature was selected by its source name, and its polygon geometry, feature count and bounds were validated.

- Provider API: https://www.geoboundaries.org/api/current/gbOpen/VNM/ADM1/
- Original asset: https://github.com/wmgeolab/geoBoundaries/raw/9469f09/releaseData/gbOpen/VNM/ADM1/geoBoundaries-VNM-ADM1.geojson
- Boundary represented: **2008**; provider build: Dec 12, 2023.
- License recorded by provider: **Public Domain**; source: geoBoundaries, Wikipedia.
- Original collection SHA-256: `25dbc2fec9862016710118fc98042d3e803830c72361c91c4e864ae668fa9541`.
- Retrieval completed: 2026-11-05T10:39:24.573657+00:00.
- Selected geometry SHA-256: `a55f70dff6dc754a3ab4b233014a8375753a3f3d1ca05be213bd6d7699f8c767`.
- Display PNG SHA-256: `da56edb1fcf4443e0cd4e77fc41eb821c70612c9a80b10201692a1c8a3f826f0`.

The archived province-cropped display used original full-tile values, nearest-neighbor reprojection to Web Mercator (EPSG:3857), and a pixel-centre mask of the provider polygon. Pixels outside the province and nodata are transparent. The 2008 outline is a generalized historical reference, not a certification of current or legal province boundaries. The canonical study raster, canonical crater data and valid historical-imagery footprint are unchanged. The complete display mask parameters are in `data/manifests/province-display-clip.json`.

The additional boundary source has now been acquired as a reference. **32** other catalogue entries remain unattempted, in addition to two earlier metadata/reference inspections and the two analytical datasets. The boundary is not enabled as an analytical layer.

## Historical study display (inactive)

The archived study-area display was clipped to the **historical-imagery study footprint**: `data/derived/coverage.geojson`. This is the existing 30 m topology-preserving display simplification of the full published imagery footprint, not a province boundary. Pixels outside it are transparent. This display remains an explicit optional mode; the active map now uses the derived 2020 province outline below.

Display SHA-256: `a2f64d9ec4e6d41642b22261b85b1959c66b700cde4963c784bf73930fb22f56`. Mask geometry SHA-256: `2dabba9eebfab6e2e509db49530fdc31618627a19978ac3517f310d3a972bc39`. Full-resolution canonical study geometry SHA-256: `0b669a5e190c5c3ceacfd1743f8662675c4ec29db7149a8ba8a45fc428d8b211`. Processing details: `data/manifests/study-display-clip.json`.

Original WorldCover pixels are sampled with nearest-neighbor reprojection to EPSG:3857. Canonical analysis raster, crater data and full study footprint are unchanged. No new network retrieval was made for this display change.

## Active pre-2025 province display boundary

The active land-cover mask now uses a derived **2020** outline of the old Quảng Trị province. Ten exact unique government/OCHA district records are joined after their province membership is checked against official NSO tables. Mainland and Cồn Cỏ are preserved. No original source geometry is edited or smoothed. This is a better-documented, more detailed research reference, not a survey-certified legal boundary.

Source archive: https://media.githubusercontent.com/media/wmgeolab/geoBoundaries/9469f09/sourceData/gbOpen/VNM_ADM2.zip

Provider SHA-256 verified: `063de5623c512650f87c24376a3f66ec74c224042bece2cc72774e96f4b18c8a`. License: Creative Commons Attribution 3.0 Intergovernmental Organisations (CC BY 3.0 IGO). HTTP retrieval completed: 2026-11-05T11:16:29.341850+00:00. Detailed membership, individual source rows, official codes and source/member checksums: `data/manifests/quang-tri-pre2025-boundary.json`. Display mask parameters and output checksums: `data/manifests/pre2025-province-display-clip.json`.

The 2008 province reference and historical study-area display are retained as inactive artifacts. The current single province outline is also the exact display clipping geometry. Original crater data, analytical WorldCover raster and full historical-imagery study footprint are unchanged.
